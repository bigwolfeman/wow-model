# RL_Duel

**A fast, deterministic 1v1 duel and 2v2 / 3v3 arena simulator built on WotLK 3.3.5a combat rules, for self-play RL.**

> **An AI research project, not a game.** RL_Duel simulates the arena combat rules of World of Warcraft: Wrath of
> the Lich King (patch 3.3.5a) so that reinforcement-learning agents can be trained and studied. You cannot play
> World of Warcraft with it: it contains no game client, server, game files or artwork, and it does not connect to,
> read or automate the game or any game server. World of Warcraft is made by Blizzard Entertainment; this project is
> not affiliated with, endorsed or sponsored by Blizzard Entertainment. Free for research and other noncommercial
> use only (see [License and disclaimer](#license-and-disclaimer)).

Classes: Frost Mage (Undead), Arms Warrior (Orc), Subtlety Rogue (Blood Elf) and, since ABI 10, Discipline Priest
(Blood Elf, the healer; Phase 2a of `docs/plan_priest_arena.md`), each with its full 3.3.5a PvP kit, talents,
glyphs, Season 8 gear and the PvP trinket. The architecture follows the author's earlier RL project, RL_Surf:
a C/C++ core behind a versioned C ABI, a ctypes binding with zero-copy numpy buffers,
scripted bots, a replay recorder, and a local dashboard with a 2D replay viewer.

The rules are re-implemented from AzerothCore (the open-source 3.3.5a server emulator) and recorded as data:
`docs/research/mechanics_*.md` cite the emulator source file:line for every formula, and
`data/rules/wotlk335/*.json` hold the spell/talent/gear numbers (Spell.dbc 3.3.5a values). No Blizzard
files are part of this repository.

[![AI agents play WoW 3v3 arena (v4)](https://img.youtube.com/vi/mMjOT_U3DGY/hqdefault.jpg)](https://www.youtube.com/watch?v=mMjOT_U3DGY)

Latest video: [AI agents play WoW 3v3 arena (v4)](https://www.youtube.com/watch?v=mMjOT_U3DGY) on YouTube.

## Results so far

The longest runs trained on one rented RTX 4090 for about a week. `arena3` is one network for 2v2 with six mixed
teams (rogue/mage, mage/priest, warrior/priest, rogue/priest, warrior/mage, warrior/rogue; every team meets every
team): 157k PPO iterations, 82 billion agent decisions. `arena5` is a 3v3 rogue/mage/priest mirror: 163k
iterations, 96 billion decisions. At the end they won 96.5 % (2v2) and 99.6 % (3v3) of their evaluation games
against the scripted bots. `replays/` has a final 2v2 and 3v3 match and a duel. `docs/review_2026-10-09.md`
explains the bad habits of the early agents and compares the setup with OpenAI Five; `docs/experiments_sheep.md`
(abilities the policies stopped using), `docs/lstm.md` (a recurrent policy) and `docs/2v2_design.md` (the arena
rules and every change to them) cover the rest.

## Quickstart (Windows, VS2022; Linux: `./build.sh --test`)

```powershell
.\build.ps1 -Test                          # build/duelcore.dll + C unit tests (383 checks)
python -m pytest tests\python -q           # binding, compiler, scenarios, full kits, 2v2, 3v3, league, memory, CC, priest (203)
python tools\cc_matrix.py                  # crowd-control matrix: what each class can use in each CC state (docs/cc_audit.md)
python tools\sim_duel.py --a rogue --b mage --log   # one scripted duel, full combat log
python tools\sim_duel.py --n 4096          # batch: win rates, durations, DPS, throughput
python tools\validate.py                   # statistical validation -> docs/validation.md
python tools\dashboard.py                  # http://127.0.0.1:8100  (simulate, batch, replays, ruleset, runs)
python python\train_selfplay.py --run duel4 --envs 8192 --device cuda   # PPO self-play, all 9 class pairings
python tools\eval_matrix.py runs\duel4\ckpt_latest.pt   # who beats whom: class-vs-class win-rate matrix
python python\train_arena.py --run arena1 --envs 2048 --device cuda --threads 12 --league   # 2v2: rogue+mage vs rogue+mage
python python\train_arena.py --run a3 --teams rogue+mage,warrior+mage,warrior+rogue --hidden 1024 --league --damp   # every comp vs every comp (defaults: --win-hp 0 --win-fast 0.5)
python python\train_arena.py --run a4 --comps rogue+mage+warrior:rogue+mage+warrior --hidden 1024 --league   # 3v3
python tools\ladder.py runs\arena1\ckpt_latest.pt runs\arena1\ckpt_it0*.pt   # still improving, or cycling?
python tools\fingerprint.py --check         # the duel must stay bit-identical through engine refactors (--arena: 2v2 / 3v3)
python tools\migrate_ckpt.py runs\duel4\ckpt_latest.pt --old-names old.json   # new obs features: keep training
python tools\profile_train.py --mode duel --envs 8192 --threads 16 --amp bf16   # where an iteration's time goes
python tools\profile_train.py --mode arena --team-size 3 --envs 2048 --threads 16 --rollout-only   # the 3v3 loop
```

The dashboard records scripted duels on demand and opens them in the replay viewer
(`viewer/duel.html?file=<replay>&t=<seconds>`), which shows the arena, both units' bars, cast bars,
auras, cooldowns, projectiles, floating combat text, the HP timeline and a clickable combat log.

Next to each character, both the replay viewer and the 3D view show its key auras with the time left: loss
of control on that unit (stuns, roots, incapacitates, fears, silences, disarms and interrupt lockouts; red
border) and the unit's own major cooldowns while they last (gold border: Ice Block, Icy Veins, Evasion,
Bladestorm, ...). A major instant without a lasting aura (PvP trinket, Will of the Forsaken, Cold Snap,
Blink, Preparation, Shattering Throw) pops up there for 1.5 s. `viewer/keyauras.js` derives the set from
the ruleset data: effect types and mechanics for loss of control, and for cooldowns the auras that a spell
with a base cooldown of 30 s or more (or an escape) puts on its caster. Without the local icons each one is
a badge with an abbreviation (`FN` over `4.2`: Frost Nova, 4.2 s left). Ice Block is drawn as a block of
ice around the mage (it is immune, not stunned).

## Game assets are not included

This repository contains no game artwork: no icons, models, textures or sounds. Everything works without them:
the dashboard and the replay viewers show spell names and short badges instead of icons, and the 3D view draws
simple stand-in figures in a built-in arena (or free CC0 models by Kay Lousberg: `python tools\assets3d.py kaykit`).

If you already have such files on your own computer, the viewers can show them. They go into two local folders
that `.gitignore` excludes, so they never become part of the repository:

- **Icons:** `icons/<name>.jpg` (or `.png`, `.webp`), one per icon name in the ruleset data
  (`"icon": "spell_frost_frostbolt02"` is an identifier, like the spell ids).

  ```powershell
  python tools\import_icons.py --list                  # the icon names the ruleset uses
  python tools\import_icons.py --from-dir D:\my_icons   # copy them from a folder of yours (any capitalisation)
  ```

- **3D models:** glTF/GLB characters with animations in `assets3d/`, one per class, and optionally an arena, spell
  effects and pets, described in `assets3d/manifest.json` (`docs/3d.md`).

  ```powershell
  python tools\assets3d.py model assets3d\my\priest.glb --class priest   # its animations are mapped by name
  python tools\assets3d.py                                               # check: files, clips, bones
  ```

Reload the page afterwards. Files you add stay under their owners' terms; this repository's license does not
cover them.

## Optional 3D view

`viewer/duel3d.html?file=<replay>` (the **3D** links on the dashboard and the runs page) plays a replay in
3D with animated characters, spell effects and a video recorder (`.webm`). It is for presentation only.
Models come from the local `assets3d/` folder above; without it the page draws stand-in figures. Details:
`docs/3d.md`.

## What is simulated

| Area | Model |
|---|---|
| Time | 50 ms ticks; decisions every 2 ticks (10 Hz); AzerothCore update order (all movement first, then each player's update in random order); integer-ms timers; per-env splitmix64 RNG; bit-identical for any thread count |
| Movement | 2D arena; run/strafe 7.0, backpedal 4.5 yd/s; strongest slow only; roots/stuns; instant mouse-turn facing; Charge path fixed at cast, 42 yd/s capped at max(28, 4 × run speed); duel flag (50 yd / 10 s flee rule) and 3 s countdown |
| Casting | GCD (hasted for spells, 1.0 s floor), cast times with haste, cast-time spells can't start while moving and movement cancels them (GCD refunded), 500 ms pushback ×2, range/facing re-checked at completion (+min(3 yd,10%)), AzerothCore's 400 ms spell queue (one pending request per spell category, fired in order when the GCD/cast ends); projectiles roll hit, crit and damage at launch and land after (d − caster reach) / speed |
| Melee | auto-attack swing timer (100 ms retry out of range/facing, full reset after a swing, attack-speed slows rescale the running swing), 5 yd reach (+2.66 leeway when both move), AzerothCore's 6.0 yd ability reach, 120° swing arc, parry haste |
| Hit tables | one-roll white table, two-roll yellow, magic hit 96% + hit rating; no dodge/parry/block while casting/stunned or from behind (players) |
| Damage | AzerothCore order and rounding: done → taken → armor (ceil, ArP) → crit (meta gem, Ice Shards/Impale on the bonus) → resilience (crit ×2.2 cap 33%, damage ×2) |
| Auras | durations, periodic ticks (first after one amplitude), refresh rules, rolling DoTs, break-on-damage thresholds (2652), stacks/charges, mechanic immunity |
| Diminishing returns | groups, 100/50/25/immune, 15 s reset after the last aura fades, 10 s PvP cap applied before DR |
| Resources | mana (5-second rule, spirit regen), rage (AzerothCore RewardRage incl. integer weapon factor, refunds on avoided abilities, decay out of combat) |
| Procs | generic proc table (events, spell/aura filters, chance or PPM, ICD, combo-point scaling, conditions, charges, recursion guard) + small scripts (Deep Wounds, Rend) |
| Talents | baked into the tables with AzerothCore's ApplySpellMod arithmetic (flat mods sum, percent mods add, damage percents multiply) |
| Crowd control | stun, root, cower, confuse (Polymorph and Blind wander in a 4×4 yd box), silence and school lockouts, disarm; AzerothCore's cast-permission check incl. casting through CC with an immunity (PvP trinket, Will of the Forsaken, Berserker Rage, Blink, Ice Block) and purge on apply; break on any damage or after 2652 |
| Stealth | detection range from stealth and detection levels (4.5 yd in front for the default rogue, never from behind beyond 1.5 yd, at most 30 yd even with Shadow Sight), units turn toward where an unseen enemy was last seen, break rules, Vanish (leaves combat, drops casts and projectiles aimed at the rogue), the arena Shadow Sight orbs ("the eye", 90 s after the start) |
| Warrior systems | stances (25 rage kept), on-next-swing Heroic Strike, Slam freezing the swing timer, Execute's extra rage, Bladestorm, Retaliation, enrage effects |
| Rogue systems | energy (10/s, avoided strikes refund all but irand(0, cost/4)), combo points and finishers, dual wield (+19% white miss, off hand ×0.5, swings 200 ms apart), poisons by PPM or chance, Cheat Death, Honor Among Thieves |
| Arena (2v2, 3v3) | `mode = MODE_ARENA`, `team_size` 2 or 3: two teams starting at gates `arena_start_dist` apart (the live runs: 66 yd in a 40 yd circle), up to three per gate in a line, in random order; area spells hit every enemy in reach; real deaths, a team loses when all its members are dead; four line-of-sight pillars (casts need line of sight at start and completion, units walk around them); team rewards (`python/train_arena.py`, `docs/2v2_design.md`); at the gate, as AzerothCore, every positive non-permanent aura with ≤ 30 s left is removed and powers reset (Stealth stays) |
| Targets (arena) | since ABI 9 a target action picks one of six slots of the unit's own frame: enemies 0-2, itself, allies 0-1, each group ordered by class (then by the random gate formation), never by env slot or team; one ability mask per slot; hostile spells only on enemies, friendly ones (data `"target": "friendly"`) only on itself and allies, `"any"` on both, spells without a target on every slot; dead, absent and unseen units cannot be selected; the auto attack and the pets keep on the last enemy targeted (the victim), as AzerothCore keeps the melee victim apart from the selection |
| Arena healing | two layers, never in a duel: the 3.3.5a rule "Arena - Dampening" 74410, −10% healing done (heals; heal-like shields such as Power Word: Shield; not Ice Barrier, Mana Shield or the wards), on by default; and the growing dampening (`dampening`, `damp_start_pct` 0, `damp_rate_pct` 1 per `damp_step_s` 10 from the gates, `damp_max_pct` 100), not a 3.3.5a rule and off by default, which shrinks healing taken and every absorb shield when it is applied |
| Healing (ABI 10) | AzerothCore's pipeline: direct heals `float(base + int(SP * coef)) * healing done` (the product of Focused Power, Unrelenting Assault, the arena's -10 %), then healing taken (the strongest negative modifier times the strongest positive one, times the healer's own Grace, times the dampening), a crit adds heal / 2 (no resilience); HoTs store the spell-power part and apply the modifiers per tick; Power Word: Shield with its script's formula, Weakened Soul and the no-weaker-overwrite rule; Divine Aegis (30 % of a crit heal, stacking to 10,000); absorbs in AzerothCore's order (Divine Aegis first, Power Word: Shield last); Penance as a hasted three-bolt channel on a friend or a foe; next-spell buffs (Inner Focus, Borrowed Time); Power Infusion's -20 % cost; Rapture with its 12 s / 500 ms cooldown; heal procs with the triggered-spell rule |

Every ability of the three older kits that matters in a duel is in the data (mage 21 actions, warrior 30, rogue
31, see `data/rules/wotlk335/*.json`); the priest has 14 so far (Phase 2b adds Fear Ward, Psychic Scream, the
dispels, Shadowfiend and Shadow Word: Death), with the deviations listed in each file's `_build` note (pets are abstract, no
weapon swap for Spell Reflection, no Invisibility, …).

Rewards: ±1 for a win or loss, −1.25 for both at the 180 s limit, optional HP-difference shaping whose
potential is zero at the end (it speeds learning without changing which policy is best), and γ = 1 in the
trainers: with any discount the side that is losing prefers to stall. Two optional end-of-fight terms give a
one-sided matchup something to learn: `reward_win_hp` moves that much times the winner's health left from
the loser to the winner (win with health to spare, lose having dealt damage), and `reward_win_fast` pays the
winner that much times the share of the time limit left (the loser is not paid for stalling). For training
only, `rand_stat_pct` scales each unit's health and damage by up to ±p and `rand_cd_prob` starts cooldowns of
30 s or more as already used (OpenAI Five's randomized initial states). Since ABI 14 (arena), against
near-deterministic, symmetric self-play: `rand_healer_immune_prob` makes each team's healer immune to all damage for
the match with that probability (it can only be crowd-controlled, so its team loses by another death; every unit
sees it in `*.match_immune`, and the bots stop focusing it), and `rand_hp_bonus_pct` raises every unit's max health
by U(0, p) % (seen in `*.max_hp`); the trainers' `--healer-immune` and `--hp-bonus`. Evaluation leaves all six at 0.
Since ABI 15, `healer_heal_done_pct` (`--healer-heal`) changes a healer's healing done in an arena by that %: its heals,
HoT ticks and Power Word: Shield, on top of the arena's -10 % (not a 3.3.5a rule: a balance knob). It is a rule of the
game, so evaluation uses it too.

## Layout

```
src/            C++ core: duelcore.h (the ABI), engine.cpp, combat.cpp, obs.cpp, bots.cpp
python/duelgym  core.py (ctypes binding), ruleset.py (JSON -> tables, talents baked), stats.py
                (gear -> stat sheet), recorder.py (replays), batch.py, combatlog.py, league.py (opponent
                league: past milestones picked by prioritized fictitious self-play)
data/rules/     wotlk335/: globals.json, common.json (PvP trinket, Shadow Sight), mage_frost.json,
                warrior_arms.json, rogue_sub.json (swappable ruleset)
python/         train_selfplay.py (duel PPO self-play; runs/<run>/run.json, progress.csv, checkpoints),
                train_arena.py (2v2 / 3v3 PPO self-play: target slot, ability, move, face; --comps or a --teams pool),
                train_arena_lstm.py (the same with an LSTM core, docs/lstm.md)
tools/          dashboard.py, sim_duel.py, validate.py, record_ckpt.py (replays from checkpoints),
                eval_matrix.py (class-vs-class win rates of a checkpoint), fingerprint.py (behaviour hash
                of the duel), migrate_ckpt.py (checkpoints across observation changes), migrate_class.py
                (a run's checkpoints to a ruleset with a new class or a new observation layout, FF or LSTM), eval_arena.py (arena checkpoint vs bots or an
                older checkpoint), ladder.py (a checkpoint against its own milestones), h2h_arena.py (two
                arena checkpoints head to head, feed-forward or LSTM, both sides of every comp pair),
                side_balance.py (team 0 vs team 1 balance of the bot mirrors), cc_highlights.py (replays with the most crowd control and cooldown use),
                report_figures.py (win matrix, CC and cooldown use, ladder charts), import_icons.py
                (your own icons, local only), assets3d.py (your own 3D models, local only), profile_train.py (time per
                phase of a training iteration); rented GPU boxes: vast_pick.py (offers under a price cap),
                vast_deploy.sh (code + runs + build + tests), bench_box.sh, vast_sync.py (runs back home),
                launch_abi8.sh / launch_abi9.sh / launch_abi11.sh / launch_lstm.sh / launch_warm3v3.sh /
                launch_retail_damp.sh / launch_first_death.sh / launch_ab_floor.sh / launch_augment.sh /
                launch_long.sh (the runs on the boxes)
viewer/         dashboard (index.html), replay viewer (duel.html), 3D replay view (duel3d.html, docs/3d.md),
                run charts (runs.html); vendored uPlot and three.js (MIT)
tests/          test_engine.cpp (C mechanics tests), python/ (binding, compiler, real-data scenarios)
docs/research/  mechanics specs extracted from AzerothCore + class/gear research
replays/        example replays (JSONL); the dashboard records more here, locally
```

## Observations and actions

Per agent per decision: `ability` (0 = none, 1..32 = class slots, masked), `move` (9 directions
relative to facing), `face` (keep / target / away). The observation is egocentric (self, the enemy as a
player would see it — no enemy cooldowns, and only class and max health of an undetected stealthed enemy —
geometry, the duel countdown and the Shadow Sight orbs); `DuelCore.obs_names()` lists every feature.
Besides win rates, training logs play-style statistics per class (`runs/<run>/play.jsonl` and the `play/*`
columns: crowd control landed per minute, the share of the fight the enemy spent under loss of control,
interrupts, casts per ability), shown on the dashboard's runs page. The arena trainer also logs, per class and per
team comp, each unit's share of its team's damage and healing, its time engaged, and its time in stealth while a
teammate fights, overall and while its team is ahead: they show a partner who leaves the fighting to the other.
The ability mask also hides spells that would do nothing right now: the PvP trinket or Will of the
Forsaken with nothing to remove, and Cold Snap or Preparation with nothing to reset. The engine itself
still casts them when asked, as AzerothCore does.
As in the game, an agent must stop (move = none) to start a cast-time spell; the trainers' policies stop
for it when they pick one. A request made in the last 400 ms of the GCD or of a cast is queued (the mask allows
it only when everything but the timing already holds), and the agent observes its own pending requests
(`self.queued[slot]`). In the arena (2v2 and 3v3, one layout of 2,844 features) the action also picks a target slot
of the unit's own frame, `[enemy 0, enemy 1, enemy 2, self, ally 0, ally 1]` (each group by class, then by the
random gate formation; entry 0 of a slot's mask row says whether it can be selected), and the observation adds the
allies and the enemies in that order, each with a presence flag and its class (an enemy hidden while no teammate
sees it), who targets whom in the unit's frame, and the arena's healing rules (`arena.heal_done`,
`arena.dampening`). Details: `docs/2v2_design.md`, section ABI 9.
What a player remembers is in the `mem.*` features: where and when each enemy was last seen and its health
then, the enemy's cooldowns as the team saw them used (what an arena cooldown tracker shows; uses it did not
see stay unknown), and every unit's health change over the last 1 s and 3 s.

## License and disclaimer

RL_Duel is released under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): you may use, change and share it
for research, study, hobby and other noncommercial purposes; commercial use is not allowed. The vendored three.js
and uPlot (`viewer/vendor/`) keep their own MIT licenses.

This is an independent AI research project. It is not a game, a game client or a game server: it cannot be used to
play World of Warcraft, and it does not connect to, read, modify or automate the game or any game server. World of
Warcraft, Warcraft, Wrath of the Lich King and Blizzard Entertainment are trademarks or registered trademarks of
Blizzard Entertainment, Inc. in the U.S. and/or other countries; the game and its content are Blizzard's. RL_Duel is
not affiliated with, endorsed or sponsored by Blizzard Entertainment.

The repository contains no Blizzard game files, artwork, models, sounds or client data. Game names (classes,
spells, items) and the numbers of the 3.3.5a rules appear only to describe the simulated mechanics. The rules were
re-implemented by studying AzerothCore, the open-source 3.3.5a server emulator: no AzerothCore source code is part of
the simulator, and the research notes cite each formula's file and line.
