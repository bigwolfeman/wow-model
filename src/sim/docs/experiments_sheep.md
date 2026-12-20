# Experiment: is Polymorph on the second enemy worth it in 2v2? (2026-10-09)

**Question.** The trained 2v2 policy almost never casts Polymorph (0.01 casts per minute in `runs/arena1`).
In real arenas the mage sheeps one enemy while the team kills the other. Does that pay off in this
simulator, where a sheep heals a third of its health every 2 s (AzerothCore `Player::RegenerateHealth`)?
If not, the rules make Polymorph weak; if so, the policy has not found a strong play.

**Setup.**
- Scripted bots only, rogue + mage vs rogue + mage, 4 pillars, 5 s preparation.
- Team 1 always plays the normal bots: each bot attacks the weakest enemy it can see.
- Team 0 plays a variant of `src/bots.cpp`, built into a separate DLL (the repo's engine is unchanged):
  - **focus:** both members attack the enemy rogue whenever they see it;
  - **focus + sheep:** the same, and the mage casts Polymorph on the enemy mage whenever it is visible,
    not already confused and the cast is legal (range, line of sight, diminishing returns).
- 2,048 matches per run, two independent seeds (`reset(seed)` seeds env i with seed + i, so the seeds are
  400,000 apart).

**Result** (team 0 wins / team 1 wins; the rest are timeouts and draws):

| Team 0 | Seed A | Seed B | Polymorphs per match (team 0) |
|---|---|---|---|
| normal bots (baseline) | 49.2% / 48.3% | 48.2% / 48.8% | 0 |
| focus | 55.5% / 41.0% | 53.8% / 41.0% | 0 |
| focus + sheep | **74.4% / 20.7%** | **76.1% / 20.3%** | 0.9 |

**Conclusion.**
- Sheeping the second enemy is worth about +20 points of win rate on top of focusing one target.
- The fast regeneration does not make Polymorph useless in 2v2. The sheep is the healthy enemy; it is out
  of the fight for up to 10 s, and its partner dies 2v1.
- The 2v2 policy misses a strong, standard play. It would need to:
  1. pick the second enemy as its target;
  2. stand still for the 1.5 s cast;
  3. have its partner keep hitting the other enemy and avoid area damage on the sheep.

  Self-play exploration has not found this chain.

**The trained team against a sheeping team.**
- The arena1 policy (iteration ~5500) plays team 0 against scripted team-1 bots, 512 matches.
- It beats the normal bots 97.9% and the focus + sheep bots 97.7%.
- The bot mage casts Polymorph about 5 times per match there, so the sheep does not rescue a weaker team.
- The +20 points above are between equal scripted teams.

**Ideas** (not done): a short imitation phase from the scripted team (kickstarting); opponents that sheep,
so the policy at least learns to answer it (PvP trinket, interrupting the cast, breaking line of sight);
more exploration on the target head.

**Reproduce.** Copy `src/` and apply the bot change below inside `bot_action` (after the arena target pick).
Build with `/DSHEEP=1` or `/DSHEEP=0`. Then load that DLL with `core.load_library(path)` and run the four
class bots in `MODE_ARENA`.

```cpp
if (me.team == 0) {   /* team 0 kills the enemy non-caster and (SHEEP) sheeps the caster */
    int kill = -1, other = -1;
    for (int k = 0; k < DUEL_N_TARGETS; ++k) {
        int j = enemy_slot(e, agent, k);
        if (j < 0 || !unit_alive(e->u[j])) continue;
        if (K_OF(s, e->u[j]).power_type == POWER_MANA) other = j; else kill = j;
    }
    if (kill >= 0 && can_see(b.c, agent, kill)) { me.target = kill; out[3] = enemy_index(e, agent, kill); }
#if SHEEP
    if (bot == BOT_MAGE && other >= 0 && kill >= 0 && me.cast_spell < 0 &&
        !(e->u[other].state & US_CONFUSED) && can_see(b.c, agent, other)) {
        int poly = slot_of(s, me.cls, ID_POLYMORPH, NIDS(ID_POLYMORPH));   /* {118, 12824, 12825, 12826} */
        int keep = me.target;
        me.target = other;
        if (b.usable(poly)) {
            out[0] = poly + 1; out[1] = MV_NONE; out[2] = FC_TARGET; out[3] = enemy_index(e, agent, other);
            return;
        }
        me.target = keep;
    }
#endif
}
```

## Follow-up (2026-10-11): Polymorph and a dozen other buttons are dead

**Question.** Why do the mages never sheep? Do the policies ever press the button?

**Probe.** A feed-forward checkpoint plays itself with sampled actions, as in training. At every mage decision the
probe records whether Polymorph is legal on an enemy slot, and the policy's probability of pressing it. That
probability goes through both heads: the target slot first, then the ability for that target.

| | 2v2 `arena3` (it 37550) | 3v3 `arena5` (it 28600) |
|---|---|---|
| Decisions where Polymorph is castable on an enemy | 10% | 25% |
| Probability of pressing it then | ~1e-16 mean, 1e-36 median | ~1e-16 mean, 1e-26 median |
| Presses in 345,600 mage decisions | 0 | 0 |

- `arena3`'s mages cast Polymorph about 0.1 times a minute in its first ~2,000 iterations. Then it died.
- `arena5` started from `arena3`'s weights with Polymorph already dead.
- The pre-priest `arena2` kept it: 0.4 casts a minute at the end.

The same scan over every class of `arena3` found other castable buttons with p < 1e-5:
- rogue: Kidney Shot, Garrote, Rupture, Gouge, Sprint, Slice and Dice, Shiv, Feint, Expose Armor, Fan of Knives,
  Sinister Strike;
- warrior: Hamstring, Recklessness, Thunder Clap, Demoralizing Shout, Slam;
- priest: Mass Dispel, Fear Ward.

**Cause.** PPO moves only the logits of sampled actions. In early random play the partner's area damage and damage
over time break a sheep at once, so the 1.5 s cast looked like a waste and its probability fell. At 1e-16 it is never
sampled again, so it can never show its +20 points.
- An entropy bonus pushes an action up in proportion to its probability, so it cannot revive it.
- Neither can an epsilon mixture: the gradient to the logit still passes through p.
- OpenAI Five noted the same risk: a new action can be learned "never to take", and then the agent can "fail to
  explore" where it helps (arXiv 1912.06680, appendix F.1). They worked around it with scripting, separate heads for
  rare actions, gradual hand-over and randomization.

**Fix, in two parts** (both tested on a CPU copy of `arena3`, 30 iterations each, against a control without them):
1. `tools/revive_abilities.py` resets every ability whose mean probability where castable is below 1e-5.
   - It finds them by self-play, then sets the policy's `rel_ab` flag for each one, zeroes its ability-head row and
     sets its bias to logit(1e-3).
   - With the flag, the head's output for that ability is an offset on the log-sum-exp of the other castable
     abilities (`train_arena.ability_logits`). Its probability is therefore 1e-3 in every state, and PPO learns the
     offset from there.
   - A plain logit row cannot start flat. These policies are so confident that the normaliser spans ~70 nats between
     states: one bias gave 1e-15 to 1, and a least-squares fit of the normaliser still left 4 nats of spread (5-95%
     from 1e-11 to 0.6).
2. `--ab-floor 1e-3` (`train_arena.ability_floor`) adds `--ab-floor-coef` × the mean over the reset abilities of
   max(0, log 1e-3 − log p), given the chosen target, so a revived ability cannot die again.
   - The hinge's push does not fade as p shrinks.
   - The softmax normaliser and the shared features are detached, so the hinge moves only the ability head's rows
     for those abilities.

What the tests showed along the way:
- The hinge alone, on every castable ability with the normaliser attached, lifted Polymorph from 1e-16 to 5% on
  average in 30 iterations, and to ~100% in some states. Adam moves a dead row's large weights as a block, so the
  highest states overshoot while the lowest are still below the floor.
- The same version also turned Adam's small, steady push on every other logit into a large shift: the mage's
  "no ability" fell from 66% to under 5%.
- Detaching the normaliser but still flooring every castable ability left "no ability" at 42%. These policies keep
  most abilities far below 1e-3 in most states, so a floor on all of them makes the whole policy noisier.
- KL (0.04–0.07) and clip fraction (~0.2) were the same in the control: that comes from the small CPU batches.

The runs resumed with `tools/launch_ab_floor.sh` after the reset (`switch_floor.sh` runs the tool on each
checkpoint). If Polymorph comes back but the sheep chain does not, the next step is imitation of the sheeping bot
above.

### Outcome (2026-10-11, ~1.7 h after the switch): it broke three of the four runs

Bots win rate (greedy eval every 25 iterations) before the switch and ~1,600 iterations after (~1,000 for the LSTMs):

| run | revived | bots before | after | what else |
|---|---|---|---|---|
| arena3 (FF 2v2) | 20 | 0.98 | 0.00 (from ~+500 it) | games 45 → 350 s for a while (90% timeouts), floor term 0.1–0.4 |
| arena5 (FF 3v3) | 21 | 0.97 | 0.32 at +50 it, 0.00 from +175 | entropy 1.5 → 0.001, every game a 360 s timeout for ~800 it |
| arena5l (LSTM 3v3) | 20 | 0.98 | 0.20 at +25 it, 0.00 from +125 | KL to 0.20, clip to 0.39, then entropy 0.003 |
| arena3l (LSTM 2v2) | 8 | 0.96 | 0.93–0.96, then 0.90 at +800 it | games 39 → 48 s and the floor term ×10 in the last 150 it |

The engine and the rules did not change at the switch (only the trainers and the reset), and the 30-iteration CPU
test had not shown it.

**The cause was a bug in the reset's gradient.** `ability_logits` put a reset ability's output on the log-sum-exp of
the other castable abilities and *detached* that log-sum-exp. The probabilities were right, but the backward pass
treated the reset abilities' logits as constants. Raising every ordinary logit together then looked like a way to make a
reset ability rarer, although it changes no probability. On random logits, a try of a reset ability gave the ordinary
logits a gradient of 0.97 in that direction, more than an ordinary pick's own gradient (0.24). After the fix it is 2e-7.
Each time a reset ability was tried and did badly (most tries), PPO pushed the torso to raise the favoured ordinary
ability, always the same way and never satisfied:
- the torso's last two layers drifted 5–13× faster than in ordinary training, mostly in their biases (a push that is the
  same in every state); the move and face heads did not;
- the policy sharpened until the entropy collapsed;
- runs with more castable reset abilities broke faster (the 3v3 runs and their major cooldowns; arena3l with 8, slowest).

Adam was a suspect too: the reset rows' second moments were ~1e-9 against ~5e-5 for live rows (arena3, arena5, arena3l),
so their first steps would be several times the learning rate. But arena5l had normal ones (3.6e-5) and broke fastest.

Fix: the log-sum-exp stays attached (`test_a_reset_ability_never_pushes_the_other_logits` fails on the old code), the
floor uses the exact log-softmax, and `revive_abilities.py` seeds the reset rows' Adam moments from the live rows'
(`seed_optimizer`).

A CPU A/B test from arena5's pre-reset checkpoint (64 envs, bots win rate every 25 iterations):

| arm | +25 | +50 | +75 | +100 | +125 | +150 | +175 | +200 | +225 | +250 |
|---|---|---|---|---|---|---|---|---|---|---|
| reset, old code | 0.92 | 0.81 | 0.80 | 0.73 | 0.73 | 0.46 | 0.71 | 0.49 | 0.60 | 0.80 |
| reset, fixed code | 0.96 | 0.98 | 0.95 | 0.96 | 0.93 | 0.90 | 0.94 | 0.83 | 0.78 | 0.78 |
| no reset | 0.96 | 0.97 | 0.95 | 0.91 | 0.91 | 0.93 | 0.95 | 0.98 | 0.99 | 0.96 |

The fixed arm held for 150 iterations, then dipped. Its torso drift matched the control's, and its reset abilities were
picked on 0.1–0.6% of castable decisions (Polymorph's mean p 1e-3 → 5.5e-3, Ice Block's 99.9th percentile 0.2): no
sign of the old mechanism, but not settled either. These CPU runs use 24× smaller batches than the boxes.

**OpenAI Five** (arXiv 1912.06680, appendix B, "surgery") changed its model mid-training more carefully:
- the new policy computed the same function as the old one;
- new actions were annealed in from 0% to 100% of games, and reverted when TrueSkill dropped;
- the learning rate was 0 for several hours after each surgery, so that Adam's moments could catch up;
- gradients were also clipped per parameter against a running estimate of their second moment.

**Redeploy (17:05Z):** every run went back to `ckpt_latest.pt.pre_revive` (the broken state in
`runs/<run>/floor_broken_1011_17xxZ/`). The reset was redone with the fixed code (arena3 20 abilities, arena5 21,
arena3l 10, arena5l 20; all at p = 1e-3, Adam seeded) and the runs resumed with `--ab-floor 1e-3`. A guard runs on each
box (`/root/floor_guard.sh`): if a run's bots win rate stays below 0.85 for 3 evals in a row, it is rolled back to
the pre-reset checkpoint without the floor (`/root/rollback_floor.sh`), the revert rule above. 35 minutes later
(~500 iterations FF, ~280 LSTM) the evals were:
- arena3 0.95–0.98 and arena3l 0.93–0.97 (both as before);
- arena5 0.91–0.96 (0.97 before);
- arena5l at 0.70 at +25, back to 0.94 by +275 (0.97 before).
