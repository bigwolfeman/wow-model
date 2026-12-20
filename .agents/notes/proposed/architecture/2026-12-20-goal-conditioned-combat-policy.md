# Agent Note: Goal-conditioned combat policy under a scripted executive

Status: proposed

## Problem

Battlegrounds tangle combat with objectives. A WSG flag carrier who stops to duel loses the game. A pure combat policy cannot see that. A separate policy for each battleground multiplies training and drifts apart. Some needed actions pay off too slowly for RL to find, for example Power Word: Fortitude, which lasts one hour.

## Proposal

Split control into two layers.

- **Executive (scripted).** This is PlayerBots as it is today:
  - The non-combat engine buffs, eats and rezzes. PW:Fortitude already fires from `PriestBuffStrategy::InitNonCombatTriggers`, `PriestStrategy.cpp:368-410`.
  - Global pathing stays on Detour.
  - Battleground plans come from `BattleGroundTactics` and the warsong strategy.
  - The executive emits a role and a goal point.
- **Combat policy (learned).** A new `"nn pvp"` combat strategy takes the place of `"shadow"` and `"arms"`. Its default action, `"nn decide"`, runs the policy and calls existing actions through `PlayerbotAI::DoSpecificAction` and `CastSpell`. It masks the actions each tick with `Engine::CanExecuteAction`.
- **Roles.**

  | Role | Meaning | Example |
  |---|---|---|
  | CARRY | take the objective to point P | WSG flag carrier |
  | ESCORT | keep unit U alive near P | flag carrier support |
  | INTERCEPT | stop unit U from reaching P | chase the enemy flag carrier |
  | HOLD | control the area around P | AB node, WSG base defense |
  | SKIRMISH | win the fight | duels, world PvP |

  The policy sees the role as one-hot, plus P and U as egocentric features. The reward adds role terms on top of the combat reward.
- **Handoff.** The policy takes over when an enemy player comes within the engage radius, about 40 yd. It does not wait for the combat flag, because openers (Charge, pre-shield) happen before the flag is set. The executive takes back control when no enemy is within that radius.
- **Observation.** The observation builder reads `Unit*` and `Player*` fields directly. It never reads through PlayerBots `Value`s, which cache by `time(0)`.
- **Training data.** An `ActionExecutionListener` (`Engine.h:15`) logs (state, action) pairs from the rule bots. This gives a behavior-cloning prior for free.

## Alternatives considered

- **Combat-only policy with no objective input.** Simple, but it fails in battlegrounds for the flag-carrier reason above. Rejected.
- **A policy for each battleground.** Training cost goes up with each BG and the policies drift apart. Rejected (constitution Principle 4).
- **A learned executive now.** It needs the combat policy first, and its rewards are much sparser. Deferred. The role interface is the seam for it later.
- **Hand off on the combat flag.** It misses openers and pre-positioning. Rejected in favor of proximity.
- **Movement intents only (no raw steps).** This was my first proposal. RL_WoW_Arena's good pillar and kiting play came from 9 raw direction steps at 10 Hz. So we keep the raw steps and add one path-to-goal intent.

## Acceptance criteria

- With the `"nn pvp"` strategy active, the scripted buffs still fire out of combat. A test checks that PW:Fortitude is up at engage time.
- The handoff happens at the engage radius in both directions, and no frame passes with both layers issuing moves.
- In a Tier A CARRY scenario, a role-conditioned policy reaches P more often than the same policy with the role input zeroed.

## Risks

- **Executive and policy can fight over movement.** PlayerBots `MovementAction` and the policy may both issue moves. The handoff needs one owner per tick.
- **Role rewards can be farmed.** For example, an escort can stand near the carrier and do nothing. Watch the play-style stats.
- **The engage radius is a guess.** Tune it in Tier B.
