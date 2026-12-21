# Spike: upstream sim baseline

Date: 2026-12-20. Host: the training machine. Sim: `src/sim/` = RL_WoW_Arena `68ef3fc`, **no code changes**.

This is a spike, not an experiment. It has no hypothesis. It records what the unmodified upstream does on our
training box, so that every later port has a fixed reference. The decision it serves is
[the two-tier simulator note](../../../.agents/notes/proposed/architecture/2026-12-20-two-tier-simulator.md).

```
build:        bash build.sh --test                      -> C checks pass/fail
tests:        pytest tests/python                        -> pass/fail counts
determinism:  fingerprint --save, --check (duel, arena)  -> digest
              thread_fingerprint.py: same digest at 1,4,8,16 threads?
              same digest on a second machine (local 9950X3D, gcc 16)?
scripted:     sim_duel --n 4096 at 1,4,8,12,16 threads   -> env-steps/s
learner:      profile_train duel   {4096, 6144, 8192} x {fp32, bf16}  -> ms per phase
              profile_train arena 2v2 {512, 768, 1024, 1536} x {fp32, bf16}
              profile_train --rollout-only (engine + policy forward, no update)
end to end:   train_selfplay 8192 envs bf16, 90 iters (~4 min), runs/ on the HDD
              sample nvidia-smi (1 s) and vmstat (5 s); per-iter time from progress.csv
log:          log_to_wandb.py replays run.json + progress.csv into wandb (the trainer has no wandb hook)
```

## Environment

| Item | Value |
|---|---|
| CPU | Ryzen 7 5800X, 8 cores / 16 threads |
| GPU | RTX 3070, 8 GB, driver 590.48.01 (CUDA 13.1), sm_86, bf16 supported |
| OS | Arch Linux, gcc 15.2.1 (20260209) |
| Python | 3.12.12 (uv-managed) in `~/projects/wow-model/.venv` |
| Packages | torch 2.14.1+cu130, numpy 2.5.5, pytest 9.2.0, hydra-core 1.3.8, wandb 0.32.0 |
| Background load | `librewxr.data_pipeline` (root) and 17 worker processes, about 0.7 to 0.9 of one core in total, no GPU use. Not touched. |

Python 3.12 was chosen because the uv cache on the SSD already held a cp312 `torch 2.14.1+cu130` wheel, so the venv
hardlinks to it and costs about 0.34 GB of new SSD bytes instead of about 5.4 GB. System Python 3.14 was not needed.

## Setup commands

```bash
# local: copy the tree, then push
rsync -a --exclude=.git ignored/clones/RL_WoW_Arena/ src/sim/
rsync -a --delete --exclude=ignored/ --exclude=.git/ --exclude=Incomplete/ --exclude=.venv/ \
      --exclude=__pycache__/ --exclude=.pytest_cache/ --exclude=src/sim/build/ --exclude=src/sim/runs \
      ./ "$TRAIN_HOST":~/projects/wow-model/   # TRAIN_HOST: ssh alias of the training machine

# on the training machine
cd ~/projects/wow-model
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python torch==2.14.1 --index-url https://download.pytorch.org/whl/cu130
uv pip install --python .venv/bin/python numpy pytest hydra-core wandb
cd src/sim
mkdir -p /mnt/bigdata/wow-model/runs && ln -sfn /mnt/bigdata/wow-model/runs runs
bash build.sh --test          # build.sh has no exec bit in the upstream tree
../../.venv/bin/python -m pytest tests/python -q -p no:cacheprovider
```

## Results

### Tests

| Suite | Result | Time |
|---|---|---|
| C (`build/test_engine`) | **519 checks, 0 failures** | build + tests 15 s |
| Python (`tests/python`) | **264 passed, 0 failed** | 31 s |

The upstream README still says 383 C checks and 203 Python tests. The suites grew after the README was written.
Nothing needed a fix, so no environment change was made beyond the missing exec bit (run with `bash build.sh`).

### Determinism

| Check | Digest | Result |
|---|---|---|
| duel (`fingerprint.py`) | `84f759eda8328f0ebd14ff785653e61e7f2e2986ca630d26d59efdb4a6cd6f7e` | `--check` identical |
| arena 2v2/3v3 (`--arena`) | `3ffee5d6baba3cf1b87609fa4e21747c325b492b2cc7e550c6e6bd8787825389` | `--check` identical |
| thread counts 1, 4, 8, 16 ([thread_fingerprint.py](thread_fingerprint.py)) | both digests above at every count | thread-invariant |
| second machine (local 9950X3D, gcc 16.2.1, numpy 2.5.5) | both digests above | identical across machines |

Upstream does not ship a reference digest: `build/fingerprint.txt` is untracked, and the last digests in the
`fingerprint.py` docstring are for ABI 10 (the code is ABI 15). `--check` on a fresh build fails with
`FileNotFoundError` until `--save` runs. **The two digests above are now our reference for `68ef3fc`.**
They are saved on the 3070 in `src/sim/build/fingerprint*.txt`.

### Scripted throughput (`tools/sim_duel.py --n 4096`, mage bot vs warrior bot, 16,384 episodes)

| Threads | env-steps/s | agent decisions/s (x2) |
|---|---|---|
| 1 | 107,431 | 214,862 |
| 4 | 409,289 | 818,577 |
| 8 | 747,558 | 1,495,116 |
| 12 | 726,138 | 1,452,276 |
| 16 | 863,117 | 1,726,234 |

One env-step is one 10 Hz decision for both units (two 50 ms ticks). The scaling is near linear to 8 physical
cores. SMT adds about 15%. The 12-thread point is below the 8-thread point; that is noise from the background job.
Warrior bot vs priest bot at 16 threads: 829,792 env-steps/s (68% of those fights time out at 180 s).

### Training loop breakdown (`tools/profile_train.py`, hidden 512, rollout 64, 3 epochs x 8 minibatches, 16 threads)

| Mode | Envs | AMP | ms/iter | decisions/s | engine alone | update share | env_step share | GPU peak |
|---|---|---|---|---|---|---|---|---|
| duel | 4096 | fp32 | 1897 | 276,376 | 1.74 M/s | 63% (1202 ms) | 16% | 5.41 GB |
| duel | 4096 | bf16 | 1400 | 374,543 | 1.51 M/s | 50% (700 ms) | 25% | 5.41 GB |
| duel | 6144, 8192 | both | OOM | | | | | > 7.6 GB |
| duel, rollout only | 8192 | fp32 | 1298 | 808,018 | 1.62 M/s | none | | 4.27 GB |
| duel, rollout only, 8 threads | 8192 | fp32 | 1581 | 663,243 | 1.16 M/s | none | | 4.27 GB |
| arena 2v2 | 512 | fp32 | 971 | 135,015 | 0.65 M/s | 47% | 21% | 3.9 GB |
| arena 2v2 | 512 | bf16 | 775 | 169,037 | 0.76 M/s | 31% | 22% | 3.9 GB |
| arena 2v2 | 768 | bf16 | 939 | 209,376 | 0.99 M/s | 37% | 21% | 5.82 GB |
| arena 2v2 | 1024, 1536 | both | OOM | | | | | |
| arena 2v2, rollout only | 2048 | fp32 | 1232 | 425,611 | 0.97 M/s | none | | 6.07 GB |

bf16 duel 4096 phase split: h2d 84, fwd_learner 128, fwd_opponents 92, store 19, d2h 9, env_step 348, gae 6,
ppo_update 700 ms. Arena 2v2 768 bf16: h2d 92, fwd_learner 133, fwd_opponents 122, env_step 199, ppo_update 347 ms.

`profile_train.py` overstates memory. It always keeps the rollout obs buffer in fp32 (`tools/profile_train.py:139`),
and the gather `buf_obs.view(-1, D)[lm]` makes a second copy. The real trainer stores obs in bf16 under `--amp bf16`
(`python/train_selfplay.py:452-453`), so it fits 8192 duel envs in 5.3 GB where the profiler runs out of memory.

### End to end (`python/train_selfplay.py`, duel, all 16 class pairings)

```bash
python python/train_selfplay.py --run base_duel_8192 --envs 8192 --threads 16 --amp bf16 --device cuda --max-iters 90
```

| Measure | Value |
|---|---|
| decisions per iteration | 1,048,576 (8192 envs x 64 steps x 2 units) |
| wall time | 4 min 06 s total, 244 s of iterations, 94.4 M decisions |
| median iteration | 2.447 s → **428k decisions/s** (p10 2.42 s, p90 2.59 s) |
| last 40 iterations | 2.568 s → 408k decisions/s |
| cumulative (trainer's `fps`, includes eval) | 386k decisions/s |
| eval iterations (every 25) | 5.9 to 6.7 s, so about +3.5 to 4.2 s each, about 6% overhead |
| GPU | peak 5,281 MiB, mean utilization 71%, mean 145 W of 220 W |
| CPU | mean 39.5% user of 16 threads (vmstat), about 53% idle |
| disk | 27 MB per run: 17 MB `ckpt_final.pt`, 10 MB of 18 replay JSONL files from iteration 1 |

The trainer itself does not split rollout and learner time. A rough split: at 16 threads the engine does about
1.6 M decisions/s, so the 1.05 M decisions of one iteration cost about 0.65 s of engine time. The other ~1.8 s is
policy forward passes, copies and the PPO update on the GPU.

wandb: `wow-model` project, group `upstream-sim-baseline`, run `base_duel_8192`, logged by
[log_to_wandb.py](log_to_wandb.py) with the full `run.json` config plus the measurements in
[raw/measurements.json](raw/measurements.json). The wandb dir is `/mnt/bigdata/wow-model/wandb`.

## Reading the numbers

- **The 3070 box is GPU-bound in the learner, not CPU-bound.** With bf16 the PPO update is the largest phase
  (50% of a duel iteration at 4096 envs). The engine has spare CPU: mean CPU use is 40% during training, and
  the engine alone runs 4x faster than the full loop. GPU utilization is 71% because the loop alternates
  CPU rollout and GPU update; nothing overlaps them.
- **bf16 is worth 1.35x in the duel and 1.25x in 2v2** at the same env count, and it is the only way to fit
  8192 duel envs in 8 GB. The update math stays as upstream wrote it (autocast only).
- **2v2 is memory-bound on 8 GB.** The arena observation has 2,844 features per unit, so only 512 to 768 envs fit
  with the full update. The 4090 runs used 2048 envs.
- **Scale.** At 428k decisions/s the 3070 does about 37 B duel decisions per day at 10 Hz. The 2v2 profile
  (768 envs, 209k/s) gives about 18 B per day. Upstream's `arena3` did 82 B in about a week on a 4090, which is
  about 135k/s on average, but with hidden 1024 and a 4-slot league, so the numbers are not like for like.
  30 Hz triples the decisions per game second, so the same game time costs 3x.

## Things the port must know

- `tick_ms` and `frame_skip` are already config fields (`DuelConfig`, defaults 50 and 2 in `python/duelgym/core.py:375`),
  not constants. But `tick_ms` is an `int32`: 33 ms with `frame_skip 1` is 30.3 Hz, not 30. `train_arena.py:398` and
  `train_arena_lstm.py:71` compute `max_ticks` from `core.DEFAULT_CONFIG["tick_ms"]`, not the live config, and
  `combatlog.py:13` defaults `tick_ms=50`. Those break if the tick changes. The 100 ms swing retry is a literal (`combat.cpp:3008`).
- `record_every 100` writes about 18 replay files (about 10 MB) per record step. A 150k-iteration run makes about
  27k small files. That breaks our HDD rule, so a long run needs a larger `--record-every` or one archive per record step.
- WotLK rules that live in C++ or in the Python stat compiler, not in JSON. Mapped by a read-only survey; file:line refer to `src/sim/`:
  - **Missing vanilla mechanics:** no school resistance or partial resists, no mana burn or drain, no heal-from-damage
    (Vampiric Embrace), no glancing blows or weapon skill. `spell_miss_min` exists in `globals.json` but no C++ reads it
    (`combat.cpp:328-336` clamps the miss chance to 0..100%). Shadow Priest needs several of these.
  - **`python/duelgym/stats.py` is level 80 all the way through:** rating-per-% table (line 40), class table for four
    classes (43-62), AP `3*80`/`2*80` (109-114), WotLK dodge diminishing returns (151-160), mana regen
    `sqrt(int)*spi*0.003345` (194).
  - **The rage model:** attacker rage with the TBC/WotLK weapon factor (`combat.cpp:2899-2913`), rage from dodged
    and parried swings (2966-2967), and the miss refund `cost/4` (2085-2095).
  - **Class scripts:** Rend (1098-1108), Deep Wounds (1480-1496), Rapture (1497-1513), Heroic Strike vs a dazed
    target (526-529), Power Word: Shield formula (627-638), Cheat Death cooldown (741), Execute at 20% (2509, 2718).
    `bots.cpp:7-78` holds WotLK spell ids for the scripted bots.
  - **Fixed numbers:** channel pushback 25% (819), parry haste 40%/20% (2973-2975), melee reach
    `melee_ability_range - (lee ? 2 : 4)` (121), cone 104° (1682), mana added smoothly per tick rather than in 2 s
    ticks (`engine.cpp:801-802`), armor penetration's WotLK formula (`combat.cpp:454-470`, inert at 0 ArP).
  - **Observation normalizers sized for level 80:** `max_hp/40000` (`obs.cpp:275, 310, 416, 486`), `gcd/1500`, `dr_reset/18000`.
  - **Already data or config:** resilience (zero it), the 400 ms spell queue (`queue_window_ms 0` turns it off),
    DR groups, reset and PvP cap, GCD floor, break-on-damage threshold, swing arc and leeway constants, Charge speed,
    Shadow Sight orbs, both arena dampening layers. The engine has no `case <spell id>` switches.

## Disk use added

| Where | Bytes |
|---|---|
| SSD `~/projects/wow-model` (code + build) | 12 MB (build 0.8 MB) |
| SSD `.venv` | 0.34 GB of new files; 5.38 GB more are hardlinks into `~/.cache/uv`. If someone prunes the uv cache, those bytes become the venv's own. |
| HDD `/mnt/bigdata/wow-model` | 28 MB: `runs/base_duel_8192` (27 MB), `baseline/` logs, `wandb/` (0.5 MB) |

## Files

- [thread_fingerprint.py](thread_fingerprint.py): both upstream digests at several thread counts, by wrapping `DuelCore`.
- [log_to_wandb.py](log_to_wandb.py): replays the run files into wandb.
- [raw/](raw/): `run.json`, `progress.csv`, `gpu_e2e_8192.csv` (nvidia-smi, 1 s), `vmstat_e2e_8192.txt` (5 s),
  `e2e.sh` (the run wrapper), `e2e_8192.time`, `measurements.json`.
