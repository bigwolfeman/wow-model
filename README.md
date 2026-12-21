# wow-model

A learned PvP policy for server-side bots on a vanilla 1.12.1 private server (CMaNGOS Classic + cmangos/playerbots). The first classes are the Shadow Priest and the Arms Warrior. The policy controls combat and footwork at 20 Hz under human limits (reaction delay, 60 ms latency, only what a player can see). PlayerBots keeps buffs, pathing and battleground plans.

**Status:** early work in progress. The training simulator runs on the vanilla 1.12.1 rules. The first trained duel policy is released as [v0.1.0](https://github.com/bigwolfeman/wow-model/releases/tag/v0.1.0), with known flaws listed in its notes.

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

## Quickstart (Linux)

```bash
git clone https://github.com/bigwolfeman/wow-model && cd wow-model
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python torch --index-url https://download.pytorch.org/whl/cpu   # or a CUDA build
uv pip install --python .venv/bin/python -r requirements.txt
.venv/bin/playwright install chromium                                    # videos only; also needs ffmpeg
cd src/sim && bash build.sh --test                                       # C core + C tests
../../.venv/bin/python -m pytest tests/python -q
# watch a released policy (download policy.pt from the release page first)
../../.venv/bin/python tools/render_replay.py --ckpt policy.pt --eval-set -o /tmp/wow-videos
# train (Hydra config: configs/train/duel.yaml; output in src/sim/runs/<run>, or $WOW_RUNS_ROOT/<run>)
../../.venv/bin/python python/train_selfplay.py run=my_duel sim.ruleset=vanilla1121
```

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
