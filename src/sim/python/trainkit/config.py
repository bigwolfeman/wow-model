"""Hydra configs of the trainers (repo-root `configs/`) and the values derived from them.

Every hyperparameter of a run lives in the composed config; this module only converts. The timing rule: every
time-dependent value derives from the live `sim.tick_ms` and `sim.frame_skip` (the two-tier simulator note,
.agents/notes/proposed/architecture/2026-12-20-two-tier-simulator.md):

    decision_s  = tick_ms * frame_skip / 1000
    max_ticks   = round(engine.max_s * 1000 / tick_ms)
    gamma       = 0.5 ** (decision_s / ppo.gamma_half_life_s)     (1 when the half-life is null)
    gae_lambda  = 0.5 ** (decision_s / ppo.gae_half_life_s)
    opp_every   = max(1, round(opponents.change_every_s / (ppo.rollout * decision_s)))   iterations

At sim=upstream (50 ms, frame_skip 2) these give max_ticks 3600, gamma 1, lambda 0.95 (equal in fp32) and
opp_every 10, the upstream argparse defaults.
"""
from __future__ import annotations

import dataclasses
import hashlib
from pathlib import Path

from omegaconf import DictConfig, OmegaConf

REPO_ROOT = Path(__file__).resolve().parents[4]
CONFIG_DIR = REPO_ROOT / "configs"
SIM_DIR = Path(__file__).resolve().parents[2]

if not OmegaConf.has_resolver("floordiv"):
    OmegaConf.register_new_resolver("floordiv", lambda a, b: int(a) // int(b))

# engine/ keys that are not DuelCore config fields
ENGINE_EXTRA = ("max_s",)
# reward/ keys that the trainer applies itself (not DuelCore fields)
REWARD_TRAINER_ONLY = ("stealth_idle_cost", "idle_grace_s", "idle_major_cd_ms")


def compose(config_name: str, overrides: list[str] | tuple[str, ...] = ()) -> DictConfig:
    """The trainer config `config_name` (e.g. "train/duel") with Hydra command-line style overrides, for callers
    that do not go through @hydra.main (tests, tools)."""
    from hydra import compose as hydra_compose, initialize_config_dir
    with initialize_config_dir(config_dir=str(CONFIG_DIR), version_base="1.3"):
        cfg = hydra_compose(config_name=config_name, overrides=list(overrides))
    OmegaConf.resolve(cfg)
    return cfg


def per_decision(half_life_s, decision_s: float) -> float:
    """A per-decision decay factor from a half-life in game seconds (None: no decay)."""
    if half_life_s is None:
        return 1.0
    if not half_life_s > 0:
        raise ValueError(f"a half-life must be > 0 s or null, got {half_life_s}")
    return 0.5 ** (decision_s / float(half_life_s))


@dataclasses.dataclass(frozen=True)
class Timing:
    tick_ms: int
    frame_skip: int
    decision_s: float
    decision_hz: float
    max_ticks: int
    gamma: float
    gae_lambda: float
    rollout_s: float          # game seconds per env covered by one rollout
    opp_every: int            # iterations between opponent changes

    def as_dict(self) -> dict:
        return dataclasses.asdict(self)


def timing(cfg: DictConfig) -> Timing:
    tick_ms, fs = int(cfg.sim.tick_ms), int(cfg.sim.frame_skip)
    if tick_ms < 1 or fs < 1:
        raise ValueError(f"sim.tick_ms {tick_ms} and sim.frame_skip {fs} must be >= 1")
    dec = tick_ms * fs / 1000.0
    rollout_s = int(cfg.ppo.rollout) * dec
    return Timing(tick_ms=tick_ms, frame_skip=fs, decision_s=dec, decision_hz=1.0 / dec,
                  max_ticks=int(round(float(cfg.engine.max_s) * 1000.0 / tick_ms)),
                  gamma=per_decision(cfg.ppo.gamma_half_life_s, dec),
                  gae_lambda=per_decision(cfg.ppo.gae_half_life_s, dec),
                  rollout_s=rollout_s,
                  opp_every=max(1, int(round(float(cfg.opponents.change_every_s) / rollout_s))))


def eval_sim_kw(cfg: DictConfig, tm: Timing) -> dict:
    """DuelCore kwargs of an evaluation or recording sim: the timing and the game rules, no rewards, no
    shaping, no randomization (the standard game)."""
    kw = {k: v for k, v in OmegaConf.to_container(cfg.engine, resolve=True).items() if k not in ENGINE_EXTRA}
    kw.update(tick_ms=tm.tick_ms, frame_skip=tm.frame_skip, max_ticks=tm.max_ticks)
    return kw


def train_sim_kw(cfg: DictConfig, tm: Timing) -> dict:
    """DuelCore kwargs of the training sim: eval_sim_kw plus the rewards and the domain randomization."""
    kw = eval_sim_kw(cfg, tm)
    kw.update({k: v for k, v in OmegaConf.to_container(cfg.reward, resolve=True).items()
               if k not in REWARD_TRAINER_ONLY})
    kw.update(OmegaConf.to_container(cfg.rand, resolve=True))
    return kw


def model_kw(cfg: DictConfig) -> dict:
    """Constructor keywords shared by the trainers' policies (every one comes from model/)."""
    m = cfg.model
    return dict(hidden=int(m.hidden), emb=int(m.emb), torso_layers=int(m.torso_layers),
                head_hidden=int(m.head_hidden), stop_prior=float(m.stop_prior),
                head_init_gain=float(m.head_init_gain), value_init_gain=float(m.value_init_gain))


def file_sha(path: Path) -> str | None:
    path = Path(path)
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def code_fingerprint(trainer_file: str) -> dict:
    """Hashes of what a run's behaviour depends on besides its config: the engine library, the trainer, the
    binding and the rules data."""
    from duelgym import core
    rules = sorted((SIM_DIR / "data" / "rules").rglob("*.json"))
    h = hashlib.sha256()
    for p in rules:
        h.update(p.name.encode())
        h.update(p.read_bytes())
    lib = SIM_DIR / "build" / "libduelcore.so"
    return {"abi": int(core.load_library().duel_abi_version()), "libduelcore": file_sha(lib),
            "trainer": file_sha(Path(trainer_file)), "core_py": file_sha(SIM_DIR / "python" / "duelgym" / "core.py"),
            "rules": h.hexdigest()[:16]}
