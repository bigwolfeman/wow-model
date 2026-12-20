# Arena (2v2, 3v3): design and status

Goal (user request, 2026-10-08): rogue + mage vs rogue + mage in a real arena. The teams start on
opposite sides, fight as teams, and the match ends when one team is dead. The 1v1 duel stays the default
and must not change: same observation layout, same results, same checkpoints.

**ABI 9 (2026-10-09, Phase 1 of `docs/plan_priest_arena.md`):** 3v3, target slots of friends and foes, friendly
spells, and the arena's healing rules. See [ABI 9](#abi-9-3v3-target-slots-of-friends-and-foes-healing-rules) at
the end; the sections in between describe ABI 6-8, where they still hold.

**ABI 10 (2026-10-09, Phase 2a):** the healing framework and the Discipline Priest, see
[ABI 10](#abi-10-the-healing-framework-and-the-discipline-priest).

Status (2026-10-09): **implemented and training** (`runs/arena1`).
- The engine runs both modes.
- The duel is byte-identical: `tools/fingerprint.py --check` passes after every refactor step.
- Both replay viewers (2D and 3D) play 2v2 matches.

## What differs from the duel

| Topic | Duel (`mode` 0) | 2v2 arena (`mode` 1, `MODE_ARENA`) |
|---|---|---|
| Units | 2: slot 0 v slot 1 | 4: team 0 = slots 0, 1; team 1 = slots 2, 3 |
| End | first hit to 1 HP; leaving the flag area loses | real deaths: a dead unit drops its auras and stops; a team loses when both members are dead; both teams down in one tick = draw (winner 3) |
| Start | 3–40 yd apart around a duel flag, 3 s countdown | two gates `arena_start_dist` (40 yd) apart across the centre of a circle (radius 30 yd), members side by side; `countdown_ms` of preparation (the trainer uses 5 s): buffs and stealth only |
| Orbs | on both sides of the flag | on the cross axis of the arena (like the buff spots), 90 s after the gates |
| Targeting | implicit | each unit has a current target (one of the two enemies), chosen every decision; a cast keeps the target it started on; auto attack, facing and single-target spells use the current target |
| Area spells | the one enemy | every enemy in reach, each with its own hit roll and damage |
| Combo points | on the opponent | on one target; points on a new target replace the old ones |
| Reward | ±1 win/loss, −1.25 timeout, HP-difference shaping | the team's result for both members, team-HP shaping; potential 0 at the end in both modes |

## Engine (src/)

- `Env.u[4]`, `n_units` and `arena`, plus `Unit.team`, `target`, `cast_target`, `combo_target`,
  `charge_target`, and a last-seen position per other unit.
- Every former `1 - ui` is now an explicit target:
  - `try_cast` and masks: the current target;
  - cast completion: the cast's target;
  - projectiles: their `dst`;
  - triggered spells: the proc's target or the owner's target (pets attack the owner's target);
  - fear: away from the unit that cast it.
- `area_targets()` applies the `ENEMY_AOE` effects of a spell to the other enemies in reach, after the
  primary target. A duel has no other enemy, so the duel's RNG stream is unchanged.
- Unit update order is random every tick: a single bit for two units (the duel's draw), a shuffle for four.
- Vanish (`EFF_SANCTUARY`) clears every enemy that targets the rogue: their casts at it and their
  projectiles at it.

## ABI 6-7 (duelcore.h)

- `DuelConfig.mode` and `arena_start_dist` replace two padding fields.
- Snapshot and episode statistics hold `DUEL_MAX_UNITS = 4` units plus `n_units`. A duel fills the first two.
- `duel_units()`, `duel_act_width()` and `duel_mask_rows()` describe the buffers. In the arena:
  - **actions:** `[ability, move, face, target]`, where target 0/1 is the first/second enemy by slot;
  - **masks:** `[N, 4, 2, MASK_DIM]`, one ability mask per possible target, because the target is chosen
    in the same decision as the ability.

## Observation (arena, 1,620 features with the current kits and 4 pillars)

- **Self:** as in the duel, plus `self.alive`, which enemy I target (`self.target[t]`) and which enemy holds my
  combo points (`self.combo_on[t]`).
- **Ally:** always known. Class, HP, power, state flags, cast bar, auras, DR, and its target.
- **enemy0 and enemy1:** in slot order, like the duel's enemy block. A block is filled when either teammate
  sees that enemy (arena frames, voice) and zeroed while neither does. It also shows `visible` (I see it
  myself, so I can target it) and whether it targets me or my ally.
- **Geometry:** to the ally and to each enemy (hidden like the enemy blocks), the two orbs, and spells in
  flight at me, at my ally and from me.

## Trainer (python/train_arena.py)

- **Setup:** 4 agents per env, one shared policy (`ArenaPolicy`). The actions are sampled in order: target, then
  ability (masked by that target's mask row), then move and face, conditioned on target and ability.
- **Opponents:** half of the envs are self-play. The rest pit team 0 against the scripted bots (15%) or a
  league opponent (35%, `--league`; without it a recent snapshot, 20%).
- **League** (`python/duelgym/league.py`, since iter 3500 of arena1):
  - Why: the 2v2 policy cycled. At iter 3200 it beat its recent snapshots (55-67%) but lost 30:70 to its
    own iter-2000 checkpoint.
  - Opponents: the recent snapshots plus every kept milestone (`--league-from`). One is picked with
    weight (1 - p)^2 + 0.05, where p is the learner's recent win rate against it (prioritized fictitious
    self-play, as in AlphaStar).
  - Slots: four opponents play at once (`--league-slots`). Every pool env keeps its slot, one slot
    changes opponent every `--opp-every` iterations, and a match counts for p only if its slot kept one
    opponent throughout.
  - Check: `tools/ladder.py` plays a checkpoint against its milestones.
- **Dead agents** keep the team reward in their value targets but are left out of the policy loss.
- **Bots:** in the arena, a bot first picks the weakest enemy it can see (otherwise the nearest), then plays
  its class script against it.
- **Logs:** `progress.csv` (win rate, timeouts, draws, eval vs bots per comp, CC per minute per class),
  `play.jsonl`, and replays in `runs/<run>/replays` (policy vs policy and policy vs bots).

## Pillars (line of sight)

`arena_pillars` (the trainer's `--pillars`, default 4):
- **Layout:** round pillars of `pillar_radius` (2.5 yd) at `pillar_dist` (10 yd) from the centre, on the
  diagonals between the gates' axis and the orbs.
- **Casts:** a targeted cast needs line of sight at the start and at the completion (`FAIL_LOS`, also in the
  ability masks), as in `Spell::CheckCast`. Area spells need it to each target. Pets need it.
  Spells already in flight still land.
- **Movement:** units cannot walk through a pillar; they slide around it. Blink and Shadowstep never end
  inside one.
- **Observation:** each pillar's distance, bearing and radius, and a line-of-sight flag to the ally and to
  each enemy.
- **Bots:** a scripted bot whose target is behind a pillar walks around it.

## Not done yet
- Friendly spells, which none of the three kits has besides self buffs (the engine supports them since ABI 9).
- A long training run with all comps.
- Pets with a body (Water Elemental): they need targetable units beyond the four players.
- Polymorph on the second enemy (the classic 2v2 play) is almost never used by the policy, although it
  is strong here. Scripted teams that sheep the enemy mage while killing the rogue win 75% against 21%
  (`docs/experiments_sheep.md`). The policy has to pick the second target, stand still for 1.5 s, and
  keep its partner's damage off the sheep; self-play exploration has not found that chain.

## ABI 9: 3v3, target slots of friends and foes, healing rules

Phase 1 of `docs/plan_priest_arena.md` (2026-10-09), built and tested with the three existing classes. The duel is
bit-identical to ABI 8 (fingerprint `e6fafcb1…`, unchanged).

### Units, spawn, end
- `team_size` 2 or 3 (all envs of a sim share it): team 0 = slots [0, ts), team 1 = [ts, 2 ts).
- The live arena: radius 40, gates 66 yd apart, 4 pillars (now the trainer's defaults).
- Each gate holds a line of up to three units, 3 yd apart (±0.5 yd lateral and ±1 yd forward jitter), facing the
  other gate. Who stands where is drawn per team and match. AzerothCore teleports every member onto the team's one
  start position (`BattlegroundMgr.cpp:650-660`; one position per team in `battleground_template`, `:453-454`),
  and players spread out during the preparation; the line stands for that.
- The gate rule is unchanged: each unit stays within 4 yd of its spawn until the gates open, then ResetAllPowers
  and the ≤ 30 s positive auras go.
- A team loses when all its members are dead. The 180 s limit stays, and both teams get the timeout result, as
  with AzerothCore's arena limit (both teams lose rating: `Battleground.cpp:304-308`, `Arena.cpp:316-323`).

### Target slots
- Every unit sees the others in its own frame of 6 slots: `[enemy 0, enemy 1, enemy 2, self, ally 0, ally 1]`.
- Enemies and allies are each ordered by class (the ruleset's class order), and units of one class by their place in
  the gate formation. That place is random per match, like the join order behind WoW's arena frames.
- So neither the env slot nor the team shows in the order. Permuting the slots or swapping the teams gives every
  unit the same observation and masks (`test_arena3v3.py`). The frame is fixed for the match; dead units keep their
  slot.
- The target action is a slot index. A slot that cannot be selected keeps the current target. Selectable (entry 0 of
  the slot's mask row):
  - the unit itself;
  - a living ally (group members always see each other, also in stealth);
  - a living enemy it sees. If it sees no living enemy at all, every living enemy can be selected, but only to turn
    toward where it was last seen: every targeted spell at it fails `FAIL_NOT_VISIBLE`.
  - Not dead units, and not the empty slots of a 2v2 (enemy 2, ally 1).
- One ability mask per slot (`[N, U, 6, MASK_DIM]`), from the same dry-run cast check, by side:
  - hostile targeted spells on enemy slots only (`FAIL_BAD_TARGET` otherwise);
  - friendly ones (`"target": "friendly"` in the data, `SF2_FRIENDLY`: heals, Power Word: Shield) on itself and its
    allies;
  - `"target": "any"` (`SF2_ANY_TARGET`: Penance, Dispel Magic) on every slot;
  - spells without a target (`SF_NO_TARGET`) on every selectable slot, as before.
- Effects: `TGT_ENEMY` effects never land on a friend, and the new `TGT_FRIEND` effects only on the caster or an
  ally. An area spell cast with a friend selected still hits the enemies around. Range and line of sight work the
  same for friends.
- The auto attack and the pets go for the **victim**: the last enemy the unit targeted, not a friend it selects.
  AzerothCore keeps the melee victim apart from the selection: `CMSG_SET_SELECTION` leaves it
  (`MiscHandler.cpp:534-558`), only `CMSG_ATTACKSWING` / `ATTACKSTOP` change it (`CombatHandler.cpp:28-71`). Pets
  follow their owner's attacks (`PetAI::OwnerAttacked`). The selection still steers facing and moving.

### Observation (2526 features with the three classes, one layout for 2v2 and 3v3)
- `time_left`, `arena.started`, `arena.countdown`, `arena.heal_done` (the 3.3.5a arena %, −0.1), `arena.dampening`
  (the growing dampening, %/100).
- `self.*` as before, plus `self.target[0-5]` (its target slot) and `self.combo_on[0-2]`.
- `ally0`, `ally1`, `enemy0`, `enemy1`, `enemy2` in frame order. Each has:
  - `present`, the class one-hot, `max_hp`, `alive`, `known`;
  - while known: health, power, state flags, cast bar, auras and DR;
  - `X.target[0-5]`: whom it has selected, in this unit's frame (`[3]` = me).
  - Enemies also have `visible` (I see it myself). An enemy block is filled while any living teammate sees it.
- Geometry: the orbs (left to right), the pillars (nearest first), each ally and enemy; spells in flight at me, at
  each ally, and from me.
- Memory `mem.*` in the same order: `mem.allyK.hp_d1/d3` and `mem.enemyK.*` (the team's last sighting, the
  cooldown tracker, health changes).
- An empty slot is all zeros. Nothing in the observation is ordered by env slot or team (the rule the orbs and
  pillars already had).

### Healing in an arena: three layers
Each is exactly 1 while off, and a duel never has any of them.
1. **The 3.3.5a rule, "Arena - Dampening" (74410, since patch 3.3.2):** −10% healing done on every unit in an arena
   (`arena_heal_done_pct`: −10 in the Python binding, 0 in a zero-filled C config). It is applied as AzerothCore does:
   - in the healer's done-modifier product for spell heals (`Unit.cpp:9239-9324`);
   - in the health regeneration auras, through the target's strongest negative healing-done modifier: Enraged
     Regeneration, Second Wind, Glyph of Evocation (`SpellAuraEffects.cpp:6603-6638`);
   - on the heal-like shields only, by aura flag `AF_HEAL_ABSORB` (Power Word: Shield in Phase 2;
     `spell_priest.cpp:687-696`). Ice Barrier, Mana Shield and the wards stay full: "it will not affect defensive
     shields or auras" (blue post, 2 Feb 2010).
2. **The growing dampening (a design choice; not a 3.3.5a rule)**, off by default:
   - Config: `dampening` (on/off), `damp_start_pct` (0), `damp_rate_pct` (1), `damp_step_s` (10), `damp_max_pct`
     (100).
   - From the gate opening it is start + rate × whole steps, capped. The preparation has 0.
   - It multiplies healing taken (on top of Mortal Strike-type reductions and layer 1).
   - It also shrinks every absorb shield at the moment it is applied (Ice Barrier, Mana Shield, the wards, later
     PW:S). A shield keeps that size afterwards.
3. **The healer buff (ABI 15, a balance knob; not a 3.3.5a rule)**, off by default: `healer_heal_done_pct` changes a
   healer class's (`DuelClassDef.healer`) healing done by that % in an arena, on top of layer 1. It sits in the done
   product of its direct heals and HoT ticks, and in its heal-like shields after the arena's step, in the same integer
   way. The regeneration auras of the other classes keep layer 1 only.
- Cheat Death is no shield (its absorb is unlimited and chosen per hit: `spell_rogue.cpp:184-208`), and the sheep's
  regeneration is natural regeneration; no layer touches them.
- Percent heals (`EFF_HEAL_PCT`) truncate like AzerothCore: the % of health, then done, then taken. The regeneration
  auras keep the duel's single truncation, at most 1 health per tick away from AzerothCore.
- Both values are in the observation, in the snapshot (`dampening`), in the episode statistics (`damp_pct` at the
  end, `heal_done` per unit) and in replays (header `healing`, per frame `dp`).
- Trainer flags: `--arena-heal-done` (−10), `--damp`, `--damp-start`, `--damp-rate`, `--damp-step`, `--damp-max`.

### Trainer (`python/train_arena.py`)
- Matchups:
  - `--comps a+b[+c]:d+e[+f],...`: explicit matchups.
  - `--teams a+b,c+d,...`: a pool; each episode draws both teams independently and uniformly, mirrors included. The
    engine reads the next episode's classes at its reset; the trainer mirrors them per env and step and resets the
    bot ids of the bot envs.
- Policy: the target head covers the 6 slots, masked by `masks[:, :, 0]`. The ability head gets the slot's embedding
  plus the class of the unit in that slot, since mixed comps put different classes in "enemy 0".
- Logs:
  - eval against the bots per ordered comp pair and per team;
  - `rollout/pair/A_vs_B` (self-play: the share of A-vs-B matches A won);
  - `rollout/damp_end`, and healing per class.
- "Lazy partner" statistics, from per-unit times in the episode statistics (arena only, after the gates). They
  spot a unit that leaves the fighting to its teammate.
  - The metrics:
    - `dmg_share` and `heal_share`: its share of its team's damage and healing, the mean over episodes;
    - `engaged_pct`: the share of its time alive in combat or within 30 yd of a living enemy;
    - `stealth_pct`: the share of its time alive in stealth while a teammate is in combat;
    - `ahead_engaged_pct` and `ahead_stealth_pct`: the same two while its team has more units alive (after a death,
      for the side that is ahead).
  - Where they go:
    - per class, `play/<class>/<metric>` in `progress.csv` and `play.jsonl`;
    - per team comp and class, `play/<comp>/<class>/<metric>`, also in both;
    - per comp pair and class under `"pairs"` in `play.jsonl`.
  - The runs page charts only the metric names listed in `viewer/runs.js`, so these need entries there.
- Rewards for the ABI 9 runs (now `train_arena.py`'s defaults): `--win-hp 0 --win-fast 0.5`. A win is worth 1 to
  1.5 (more for a fast one), a loss −1, a timeout −1.25 for every unit, so a timeout stays the worst result. The
  trainer refuses a `--win-hp` that would make a loss worth no more than a timeout.
- Pre-ABI 9 arena checkpoints (2 targets) cannot be loaded; `migrate_ckpt.py` refuses them. Arena runs start afresh.

### Bots
- A team kills one target at a time: the enemy with the lowest health that the team sees. It keeps that target
  until it dies, the whole team loses sight of it, it turns immune, it is under the team's own breakable CC, or
  another enemy is 25 points of health lower.
- Off-target control:
  - the mage polymorphs a second enemy (one sheep at a time, not while an enemy is within 8 yd, not into
    diminishing returns);
  - the rogue saps one that is out of combat while stealthed, and blinds one that is beating on a teammate;
  - the warrior makes such a one cower with Intimidating Shout;
  - every member interrupts an enemy cast in reach.
- Bots select only what `target_selectable` allows, cast only what `try_cast` allows on that target, and act through
  `apply_decision`, like the agents.
- The random bot picks a selectable slot, then (half of the time) an ability from that slot's mask row.

### Left for Phase 2 (done in ABI 10)
- ~~A hostile `"any"` spell (Penance) on a friend is still blocked in the preparation and starts combat~~: fixed.
- ~~Unrelenting Assault's −50% healing done is a data placeholder~~: it is a healing-done modifier now, and the
  regeneration auras take the strongest negative one, as AzerothCore does.

## ABI 10: the healing framework and the Discipline Priest

Phase 2a of `docs/plan_priest_arena.md` (2026-10-09). The rules are in `data/rules/wotlk335/priest_disc.json`; the numbers and AzerothCore references are in
`docs/research/priest.md`.

### The class
- `priest_disc.json` is appended to `ruleset.json`: mage 0, warrior 1, rogue 2 keep their indices, the priest is 3
  (`CLASS_PRIEST` 5). The compiled spells, auras and procs of the older classes keep their indices too.
- Blood Elf, 54/17/0 "Smite" Discipline, glyphs Penance / Pain Suppression / Smite, Wrathful Mooncloth with haste
  off-pieces. Inner Fire and Fortitude are in the sheet (they outlast the gate purge). The sheet equals priest.md §7:
  28,670 health, 22,393 mana, 3,351 spell power, 11.76 % spell crit (15.76 % Holy), 6.14 % hit, 23.42 % haste, 1,352
  resilience, 5,884 armor, 80.67 mana/s from Spirit and 40.33 while casting (Meditation).
- 14 action slots: Power Word: Shield, Penance, Flash Heal, Renew, Desperate Prayer, Pain Suppression, Power Infusion,
  Inner Focus, Smite, Holy Fire, Shadow Word: Pain, Arcane Torrent (mana), Battlemaster's, PvP trinket. Phase 2b appends
  Fear Ward, Psychic Scream, Dispel Magic, Mass Dispel, Shadowfiend and Shadow Word: Death.
- `BOT_PRIEST` plays as `BOT_RANDOM` (through the masks) until the scripted priest of Phase 2b.

### Healing (AzerothCore `Unit.cpp:9200-9573`)
- `EFF_HEAL`: `float(base + int32(SP * coef)) * healing done`, truncated; then healing taken, truncated; a crit adds
  `heal / 2` (integer), after the taken side. The crit roll is at launch: the caster's spell crit, the spell's
  `crit_bonus` (Holy Specialization), static crit auras, a next-spell buff (Inner Focus) and the target-aura bonus
  (Renewed Hope). Resilience never touches helpful spells.
- Healing done is the product of every `AE_MOD_HEAL_DONE_PCT` (Focused Power +4, Unrelenting Assault -50) and the
  arena's -10 %. Healing taken is the strongest negative `AE_MOD_HEAL_TAKEN_PCT` (Mortal Strike) times the strongest
  positive one (Focused Will, per stack), times `AE_MOD_HEAL_FROM_CASTER_PCT` of the healer's own auras (Grace, per
  stack), times the growing dampening.
- `AE_PERIODIC_HEAL` (Renew): `base + int32(SP * coef)` per tick is stored when the HoT lands; the healer's healing done
  and every taken modifier apply at each tick. No HoT crits.
- The regeneration auras (Enraged Regeneration, Second Wind) take the target's strongest negative healing-done
  modifier: the arena's -10 % or, stronger, Unrelenting Assault's -50 %.
- Power Word: Shield (`AF_HEAL_ABSORB`): `int(base) + int(coef * SP)` (Improved PW:S and Borrowed Time are talent mods
  on the aura), then `+ int(4 %)` for the largest positive healing-done modifier only, then `+ int(-10 %)` in an arena,
  then the growing dampening. A shield of the same kind that holds more is not overwritten (`FAIL_AURA_BOUNCED`), and
  `excl_target_aura` (Weakened Soul) blocks it from every caster (`FAIL_TARGET_STATE`).
- Divine Aegis (`PA_ABSORB_FROM_HEAL`): 30 % of a critical heal (overheal included) plus the target's existing Aegis,
  capped at the aura's value (125 * level = 10,000), 12 s. It comes from a heal that already had every layer, so the
  dampening is not applied to it again.
- Absorb order (`absorb_prio`, Acore::AbsorbAuraOrderPred): Divine Aegis first, then the mage's shields in application
  order, then Power Word: Shield. AzerothCore also puts the wards before Ice Barrier; that order is not imposed on the
  mage's own shields, so a duel is unchanged.
- `EFF_ENERGIZE` with `value` > 0 restores that % of the maximum (Arcane Torrent 6 %); Rapture is a script.
- Mana cost now: the static cost, then `x (1 + MOD_POWER_COST_SCHOOL_PCT)` for magic spells (Power Infusion -20 %),
  and free with Inner Focus.

### Procs and talents
- New events: `PE_HEAL`, `PE_HEAL_CRIT` (the whole heal, the healed unit), `PE_HELPFUL` (a helpful spell landed),
  `PE_SHIELD_BROKEN` (on the shield's caster when its absorb is used up; `shield_broken()` is the hook Phase 2b calls for
  dispels and steals), `PE_TAKEN_CRIT` (a crit taken that got through the absorbs).
- A triggered spell without `SF2_NOT_A_PROC` (ATTR3_NOT_A_PROC) raises heal events marked `PE_TRIGGERED`, which only
  procs with `PC_TRIGGERED_OK` (TRIGGERED_CAN_PROC) see. The Penance bolts have NOT_A_PROC, so they proc Divine Aegis.
- Divine Aegis, Inspiration (-10 % physical damage taken), Grace (50 %, +3 % per stack from this priest, one target per
  priest: `AF_UNIQUE_CASTER` now also for friendly auras), Borrowed Time (+25 % haste after a shield, spent at the CAST
  phase of the next non-triggered MAGIC-class spell; Penance is hasted but does not spend it), Rapture (2.5 % of maximum
  mana, the shielded unit 2 % mana / 8 rage / 16 energy, 12 s cooldown with AzerothCore's 500 ms window:
  `PC_ICD_WINDOW`), Renewed Hope (50 % on a shield, 15 s cooldown: -3 % damage taken on the team for 60 s; +2 % crit for
  Penance heals on a Weakened Soul target), Focused Will (+3 % crit; a crit taken: -4 % damage taken and +5 % healing
  taken per stack, 3 stacks).
- Next-spell buffs (`AF_NEXT_SPELL`): Inner Focus and Borrowed Time apply to, and are spent by, the next cast of a spell
  in their list (the `spells` of the proc def in their PROC effect).
- Static talents in the data: Unbreakable Will (-30 % stun, fear and silence durations), Searing Light, Divine Fury,
  Holy Specialization, Mental Strength, Enlightenment, Meditation, Improved Inner Fire, Mental Agility, Soul Warding,
  Improved PW:S, Aspiration, Focused Power; Healing Focus shortens each pushback by 70 % (`pushback_red_pct`: 500 ms
  becomes 150, a Penance channel loses 122 ms instead of 405).

### Penance
- An instant cast that starts a 2 s channel of three bolts (the first at once). `SF2_HASTED_CHANNEL`: the duration and
  the period shrink with cast speed (1,620 ms and 810 ms at the default sheet, 1,296 / 648 with Borrowed Time).
- Its effects have a `side`: the heal channel on a friend, the damage channel on a foe. The channel aura stores its
  target (`ch_target`); a dead target ends the channel. 40 yd at a friend, 30 yd (`range_enemy`) and facing at a foe.
- Moving cancels it, damage shortens it (DelayedChannel, with Healing Focus), silences, stuns and kicks stop it.
- Cooldown: 12 s, Glyph of Penance -2 s flat, Aspiration -20 %: AzerothCore's `ApplySpellMod` computes `base * 0.8 -
  2000` = 7.6 s (priest.md §8.6 writes (12 - 2) * 0.8 = 8 s).

### Targeting
- An `"any"` spell (Penance) or a friendly one at a friend is not hostile: it is allowed in the preparation and the duel
  countdown, and it starts no combat. A helpful spell on a friend in combat puts the caster in combat (assisting).
- Facing (`SF_REQ_FACING`) is checked against enemies only.
- A duel has no target action: a friendly spell with the opponent selected goes to the caster (the client's auto
  self-cast). Penance in a duel is the damage channel.

### Observation (ABI 10)
- Seven features per unit block (self, every ally and enemy; the duel's self and enemy): `absorb` (every absorb left /
  max health), `absorb_mine` (those the observer cast), `hot_mine` (time left of the observer's HoT / 15 s),
  `magic_debuffs` and `magic_buffs` (count / 4), `heal_taken` and `heal_done` (the multipliers). Weakened Soul, Grace
  stacks and the rest are in the aura block. Enemy blocks keep the hiding rules.
- Duel: 893 -> 999 features. The 893 old features keep their relative order; added are `self.class[3]`,
  `enemy.class[3]`, `self.aura[X].{active,remaining,count}` and `enemy.aura[X].*` for the 15 visible priest auras (X =
  48066, 6788, 47753, 48068, 47930, 15359, 45242, 68066, 59891, 14751, 33206, 10060, 48135, 48125, 28730), and the seven
  healer features of `self` and `enemy`. A checkpoint migrates by name (`tools/migrate_ckpt.py`).
- Arena: 2,526 -> 2,844 features (2v2 and 3v3).

### Gate opening
Checked against `Battleground.cpp:590-615` and unchanged: ResetAllPowers (full health and mana) and every positive,
non-permanent aura with 30 s or less left goes (Renew, Power Word: Shield, Power Infusion, Borrowed Time); Weakened Soul
(a debuff) and Inner Focus (permanent until used) stay. `test_priest.py` pins it.

### Duel invariance
The warrior, mage and rogue duel is bit-identical: per-step hashes of the 893 old observation features, the masks,
rewards, done flags, terminal observations and episode statistics over scripted, random and masked-random duels (all
nine pairings), and 18 recorded duels, equal the ABI 9 build's, with and without the Unrelenting Assault fix. The
fingerprints were re-saved: they cover all 16 pairings and the wider layout.

## ABI 11: control, dispels and counters (Phase 2b)

Phase 2b of `docs/plan_priest_arena.md`: the priest's control kit, the dispel rework, Spellsteal, Wound Poison, Cloak
of Shadows' AzerothCore rule, the Intimidating Shout fear, real fear movement and the scripted priest. Every open
question of `docs/research/priest.md` §12 follows AzerothCore (commit 93927ec).

### The priest's new slots (20 now)
Fear Ward, Psychic Scream, Dispel Magic, Mass Dispel, Shadowfiend and Shadow Word: Death, inserted after Arcane
Torrent (no priest checkpoint exists). Costs 106 / 538 / 502 / 1274 / 0 / 430 (int(3863 x pct), Mental Agility),
cooldowns 180 / 27 (Wrathful gloves) / 0 / 0 / 300 / 12 s, Mass Dispel 0.5 s (Focused Power, 405 ms hasted).
- **Fear Ward:** a charged MECHANIC_IMMUNITY fear (`AF_WARD`): the next fear-mechanic aura it blocks spends it
  (Psychic Scream, the cower and the area fear); Blind and Sap are not fears. AzerothCore's proc (spell_proc 6346,
  HitMask IMMUNE) would also spend it on any immune hit of a harmful NONE/MAGIC-class spell; that wider rule is not
  modelled.
- **Psychic Scream:** up to 5 enemies within 8 yd (`max_targets`, drawn at random when more are in reach), 8 s fear
  with +25 % run speed, a 2652 damage pool, fear DR with Intimidating Shout and Blind, Magic (not in Silent Resolve's
  mask: 100 % dispellable). An area spell ignores stealth: it hits and unstealths a rogue in reach.
- **Dispel Magic:** two attempts; a friend loses harmful Magic, a foe beneficial Magic; 40 yd / 30 yd.
- **Mass Dispel:** the circle (15 yd) is centred on the chosen target slot's unit (the own slot: the priest), within
  30 yd. Friends (the priest included, at most 10) lose 1 harmful Magic aura each; foes (at most 10, not in the
  preparation) lose 1 beneficial one unless school-immune (32592), then lose their IMMUNE_SHIELD auras (Ice Block)
  with the dispel roll, immunities ignored (39897: 70 % against Arcane Subtlety, 5 % under Pain Suppression).
- **Shadowfiend:** a pet as an aura (like the Water Elemental), 15 s, a swing at once and every 1.5 s (up to 11) at the
  enemy it was sent at, then the priest's target. Damage as AzerothCore builds the pet: 120-280 + 300 % of the
  priest's Shadow spell power as AP (0.3214 x SP), Shadow, resilience applies, no Focused Power (`SF2_PET_MELEE`).
  Each hit gives 5 % of the priest's maximum mana (`PA_ENERGIZE_PCT`: 1119). Simplifications: the pet has no body, so
  enemies cannot attack, control or kill it (the minor Glyph of Shadowfiend never pays); it never misses (its small
  dodge/parry share after +9 % hit and 56 expertise is not modelled); it pauses while its target is invisible, immune
  or in a crowd control that damage breaks.
- **Shadow Word: Death:** 750-870 + 0.4286 SP. A hit puts `EFF_BACKLASH` on the priest: 32409, a hidden 1 s DoT of
  the hit before crit, resilience and absorbs (2335 at the average roll); its tick takes the priest's own taken
  modifiers and resilience (1666), Power Word: Shield absorbs it (self-damage is absorbed now), and it breaks his own
  Polymorph / Blind / Sap (the "SW:D poly break"). A killing blow removes it (`AF_REMOVE_ON_KILL`, proc flag KILL);
  the Glyph of Polymorph's DoT removal spares it, as AzerothCore's script does.

### The dispel rework (`EFF_DISPEL`, `EFF_STEAL`)
Spell::EffectDispel and EffectStealBeneficialBuff: the candidates are the target's visible, non-passive auras of the
dispel types (a Magic one only of the right polarity); each attempt is a uniform random pick; the chance is
Aura::CalcDispelChance = 100 - the aura caster's SPELLMOD_RESIST_DISPEL_CHANCE - the target's MOD_DISPEL_RESIST on an
offensive dispel; 0 % auras leave the list without using an attempt; a failed roll uses it (`EV_DISPEL_FAIL`, amount =
the chance); successes take one stack each and are removed after the loop. The caster-side resistance is data: aura
field `dispel_resist` with `owner_class` (Silent Resolve 30 on the priest's spells with family flag 0x400 in mask 3:
his buffs and DoTs, not Inspiration or Psychic Scream; Arcane Subtlety 30 on the mage's with 0x8: Ice Barrier, Icy
Veins, Mana Shield, the wards, Fingers of Frost, Brain Freeze, Ice Block and the Frostfire Bolt / Fireball DoTs). A
stolen aura's caster is the thief, so it has no Silent Resolve: 35 % under Pain Suppression. A dispelled or stolen
Power Word: Shield pays Rapture (`shield_broken`, AURA_REMOVE_BY_ENEMY_SPELL); a dispelled Ice Barrier does not fire
Shattered Barrier (AzerothCore needs the absorb used up).
- **Spellsteal** (mage, appended as slot 26): 633 mana (20 %, Arcane Focus -3 %), 30 yd, GCD, a spell hit roll. One
  attempt among beneficial Magic auras without ATTR4_CANNOT_BE_STOLEN (`AF_NO_STEAL`: Inner Focus, Borrowed Time).
  The mage gets the aura cast by itself with the current amounts (the absorb left, the HoT tick), min(left, 2 min),
  its charges, one stack, the periodic timer restarted; a copy it already has that lasts as long stays.

### Cloak of Shadows (`EFF_CLOAK`)
AzerothCore has no `spell_rog_cloak_of_shadows`: the removal is the 35729 case of Spell::EffectTriggerSpell
(SpellEffects.cpp:881-918, unchanged on master). It walks the rogue's auras in spell id order; the first one with a
BLEED mechanic ends the walk (the code returns: auras with a higher id stay); every other harmful, non-passive aura
whose spell is of **DmgClass MAGIC** or of a Magic / Curse / Disease / Poison dispel type is removed. So the damage
class decides, not the dispel type alone: Piercing Howl, Demoralizing Shout, the Charge and Intercept stuns, the
Fireball DoT, Psychic Scream, the priest's DoTs and Wound Poison go; Hamstring, Mortal Strike, Rend (MELEE), the
cower, Deep Wounds, Garrote's silence (NONE) and Blind (RANGED) stay. Aura field `dmg_class` holds the DBC value for
every harmful aura. Before: a deterministic removal of every Magic / Poison / Curse / Disease debuff.

### Data fixes (priest.md §10.3)
`charge_stun`, `intercept_stun`, `piercing_howl_daze`, `demoralizing_shout_debuff`, `fireball_dot`: dispel None;
`fof_buff`, `brain_freeze_buff`: Magic; `ice_block_aura` stays None for the normal dispel (only Mass Dispel's mechanic
dispel and Shattering Throw reach it).

### Counters
- **Wound Poison VII** (57975): a loadout rule (class fields `healer`, `vs_healer_from`, `vs_healer_to`), decided at
  reset: against an enemy team with a priest the rogue's main hand carries Wound Poison (21.43 PPM, 231 + 0.04 AP
  Nature, -50 % healing taken 15 s, Poison) instead of Instant Poison; the off hand keeps Crippling. With Mortal Strike
  the strongest negative modifier counts: -50 %, not -75 %.
- **Intimidating Shout:** besides the target's cower, up to 5 other enemies within 8 yd of the warrior flee 8 s
  (5246: MOD_FEAR + 25 % speed, fear DR, dispel None, 2652 pool; `TGT_ENEMY_AOE_OTHER`, spell_warr_intimidating_shout).

### Fear movement (AzerothCore FleeingMovementGenerator)
Legs of straight flight: within 28 yd of the fear's caster, 0.4-1.3 x the missing distance away (+-22.5 degrees);
28-43 yd, 9-18 yd in any direction; beyond 43 yd, 6-15 yd at -casterAngle +-45 degrees (AzerothCore negates the angle).
The point stops at the first pillar or the wall, 0.5 yd short; a leg is at most 30 yd, one under 2 yd is retried in
100 ms, five in a row drop the caster from the choice. After a leg the unit pauses 0.8-1.5 s. A root or stun stops the
leg and the timer. Run speed with the fear's +25 %. The feared unit acts only through its escapes.

### Bots
`BOT_PRIEST` is scripted (`bots.cpp` priest_bot), through try_cast on the chosen target and apply_decision like the
agents: trinket, Desperate Prayer, Pain Suppression, Dispel Magic on hard CC, the SW:D poly break, Psychic Scream on
melee or two enemies, Arcane Torrent on a cast, Power Word: Shield on the unit being hit, Penance / Flash Heal / Renew
(Inner Focus first under 40 %), Mass Dispel on Ice Block, offensive Dispel Magic, Fear Ward against a warrior or a
priest, Power Infusion on the DPS partner during a go, Shadowfiend under 60 % mana, then damage on the team's kill
target; it walks to a teammate it cannot see. The DPS bots peel for their healer (Frost Nova / Polymorph, Gouge /
Blind, the shout / Hamstring on an enemy on it), lock the enemy healer when it is not the kill target (Polymorph, Sap /
Blind, the shout), and the mage steals shields, Pain Suppression, Power Infusion and Fear Ward.

### Layout (ABI 11)
New struct fields (at the ends): DuelSpellDef.max_targets; DuelAuraDef.dmg_class, dispel_resist, owner_class;
DuelClassDef.healer, vs_healer_from, vs_healer_to. New enums: EFF_STEAL 22, EFF_CLOAK 23, EFF_MASS_DISPEL 24,
EFF_BACKLASH 25, TGT_ENEMY_AOE_OTHER 4, AF_NO_STEAL, AF_REMOVE_ON_KILL, AF_WARD, SF2_PET_MELEE, PA_ENERGIZE_PCT 10,
DC_* (DmgClass), EV_DISPEL_FAIL 28, EV_STEAL 29, DBG_DISPEL_PASS / DBG_DISPEL_FAIL. The observation only adds the
aura features of the five new visible auras (Fear Ward, Psychic Scream, Shadowfiend, Intimidating Shout's fear, Wound
Poison): duel 999 -> 1029, arena 2,844 -> 2,934 (no feature renamed or removed). Spell and aura indices after the mage
shift by the new entries (the observation is matched by name; masks and heads by slot).

### Duel invariance
With the four deliberate changes taken out of the data (the dispel types reverted, Cloak's removal off in both trees,
the Spellsteal slot removed, the area fear removed), per-step hashes of the 999 ABI 10 features, the masks, rewards,
done flags, terminal observations, statistics and 18 recorded duels (indices mapped to keys) equal the ABI 10 build's
over scripted, random and masked-random duels; the 2v2 / 3v3 hashes of the three older classes too. With them in, the
duel changes through: the mage's slot 26 (Spellsteal: mask bit 27, `self.usable/cd/queued[26]`, `cast_slot[26]`,
`mem.enemy.cd[26]`; the mage bot steals Ice Barrier, Icy Veins and the like in mirrors), Cloak of Shadows' AzerothCore
rule, and the `magic_debuffs` / `magic_buffs` features (the fixed dispel types).

## ABI 12: retail dampening schedules (2026-10-10)

**What and why:** shorter games than the 6-minute 3v3 matches, with retail's schedules, from
Blizzard's Dragonflight pre-expansion values (Nov 2022):
- Solo Shuffle (for our 3v3): 10 % at the gate, then +25 %/min after 1 minute;
- 2v2: 30 % with a healer in the match, 10 % without, then +6 %/min from the gate.

The growing dampening could not express either, so `DuelConfig` gets two fields at its end:
- `damp_delay_s`: the rise starts this many seconds after the gate (the first step lands at delay + step). 0 = at the
  gate, as before.
- `damp_start_healer_pct`: the start when any unit in the match has a healer class (`DuelClassDef.healer`, either
  team). 0 = `damp_start_pct`, as before.

**Trainers:** `train_arena.py` and `train_arena_lstm.py` take `--damp-delay` and `--damp-start-healer`. The
evaluation, recorder (header `healing.dampening.delay_s` / `start_healer_pct`), `eval_arena.py` and `h2h_arena.py`
follow the run's values. The observation already carries the current value (`arena.dampening`) and `time_left`;
the layout is unchanged.

**The runs** (`tools/launch_retail_damp.sh`) resume with these flags; the flat 3.3.5a −10 % (74410) stays on:

| runs | flags |
|---|---|
| `arena3`, `arena3l` (2v2) | `--damp-start 10 --damp-start-healer 30 --damp-rate 1 --damp-step 10` |
| `arena5`, `arena5l` (3v3) | `--damp-start 10 --damp-rate 1 --damp-step 2.4 --damp-delay 60` (100 % at 4:36) |

**Checks:**
- 392 C checks; a Python test from the trainer flags to the observation, the eval tools and the replay header.
- The duel and arena fingerprints are identical with the defaults.

## ABI 13: the first death ends the match (2026-10-10)

**What and why:** the endgames after a death looked odd: the 2v1 idling and, in 3v3, a rogue
hiding in stealth 1v3 until the time limit. A match now ends at the first death, as a retail Solo Shuffle round
does, and that death loses it for the team.

- `DuelConfig.arena_first_death` (at the end): 1 = the first death ends the match. The team with a unit down loses.
  A death on both teams in the same tick is both teams out (`winner` 3, `end_reason` 4), as a double wipe was. 0 =
  a team is out when all of its members are dead, as before. A duel ignores it (1v1: the first death is the last).
- The rewards are unchanged: a win is +1 plus `reward_win_fast` x the share of the time limit left, a loss −1. That
  includes the units of the losing team still alive. A timeout is −1.25.
- The "ahead" play statistics (`ahead_engaged_pct`, `ahead_stealth_pct`, time while a team has more units alive)
  stay empty with it, since a match never goes on a unit down.

**Trainers:** `train_arena.py` and `train_arena_lstm.py` take `--first-death`. The evaluation, the recorder (header
`first_death`), `eval_arena.py` and `h2h_arena.py` follow the run's value. The observation is unchanged.

**Scripted bots, same seeds** (24 matches each, Solo Shuffle dampening, 4-minute limit):

| comp | first death ends it | to a wipe |
|---|---|---|
| 3v3 Rogue/Mage/Priest mirror | 52 s; exactly one unit down every time | 109 s |
| 2v2 Warrior/Priest vs Rogue/Mage | 44 s | 79 s |

The team that scored the first kill also won the full match in 24 of 24 3v3 matches and 22 of 24 2v2 matches.

**The runs** (`tools/launch_first_death.sh`) resume with `--first-death` on top of `launch_retail_damp.sh`'s flags.

**Checks:**
- 397 C checks (`test_arena_first_death`: either team's first death, both in one tick, 2v2).
- 253 pytest, among them a test from the trainer flag through bot matches (who stands, the rewards, shorter matches
  than without) to the eval tools and the replay header.
- The duel and arena fingerprints are identical with the defaults.
