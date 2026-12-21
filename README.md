# wow-model

A learned PvP policy for server-side bots on a vanilla 1.12.1 private server (CMaNGOS Classic + cmangos/playerbots). The first classes are the Shadow Priest and the Arms Warrior. The policy controls combat and footwork at 20 Hz under human limits (reaction delay, 60 ms latency, only what a player can see). PlayerBots keeps buffs, pathing and battleground plans.

**Status:** early work in progress. The training simulator runs. The vanilla rules port is under way. No trained vanilla policy exists yet.

## How it works

```
Tier A sim (src/sim, C++)  →  PPO self-play + league (Hydra, wandb)  →  policy file + spec
        ↑                                                                    │
        └──── Tier B referee: CMaNGOS with a fake clock (planned) ←──────────┘
```

- The project vision, scope and principles: [docs/constitution.md](docs/constitution.md)
- The design decisions: [.agents/notes/](.agents/notes/)
- The simulator and how to build it: [src/sim/README.md](src/sim/README.md), [src/sim/AGENTS.md](src/sim/AGENTS.md)
- The vanilla rules spec, with CMaNGOS citations: [src/sim/docs/research/vanilla1121-shadow-arms-spec.md](src/sim/docs/research/vanilla1121-shadow-arms-spec.md)
- The upstream baseline measurements: [lab/spikes/2026-12-20-upstream-sim-baseline/](lab/spikes/2026-12-20-upstream-sim-baseline/README.md)

## Layout

| Path | Contents |
|---|---|
| `src/sim/` | Training simulator, forked from [Sorrow321/RL_WoW_Arena](https://github.com/Sorrow321/RL_WoW_Arena) at `68ef3fc` |
| `configs/` | Hydra configs for every training run |
| `docs/` | Constitution and documentation rules |
| `.agents/notes/` | Decision records |
| `lab/` | Spikes and experiments |

The repo layout follows [ai-project-template](https://github.com/bigwolfeman/ai-project-template).

## Credits and license

- Everything outside `src/sim/` is under the **MIT License**: see [LICENSE](LICENSE).
- `src/sim/` is a fork of RL_WoW_Arena (RL_Duel) and keeps its upstream license, the **PolyForm Noncommercial License 1.0.0**: see [src/sim/LICENSE.md](src/sim/LICENSE.md). Required Notice: Copyright 2026 The RL_Duel authors. The MIT License does not apply to `src/sim/`, and any use of `src/sim/` must be noncommercial.
- Vanilla rules are re-implemented from [CMaNGOS Classic](https://github.com/cmangos/mangos-classic) and cite its source.

## Disclaimer

This is an AI research project. It contains no game client, game files or artwork. It runs only inside private servers that its operators control. It does not connect to or automate any official game service. World of Warcraft is a trademark of Blizzard Entertainment. This project is not affiliated with or endorsed by Blizzard Entertainment.
