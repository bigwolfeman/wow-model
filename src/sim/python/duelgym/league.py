"""Opponent league for the self-play trainers: the recent snapshots plus the run's kept milestone checkpoints,
picked by prioritized fictitious self-play (PFSP, Vinyals et al. 2019, AlphaStar).

With only recent snapshots in the pool, self-play can cycle: the policy learns to beat its current self and
forgets how to beat an older strategy (arena1 at iteration 3250 lost 40:60 to its own iteration-1000
checkpoint). Each opponent here carries the learner's recent win rate p against it (an EMA over the pool
episodes it played); it is picked with weight (1 - p)^power + floor, so opponents that the learner still
loses to come back often and the ones it beats safely come back rarely.

Milestones are read lazily from runs/<run>/ckpt_itNNNNN.pt (from --league-from on, same observation size).

`OpponentSlots` plays several opponents at once. Every pool env keeps its slot, one slot gets a new opponent
at a time, and an episode only counts for the league when its slot kept one opponent from the start of the
episode to its end (a 2v2 match lasts about 100 s, longer than the time between opponent changes).
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import torch

from .sampling import StackedActors


class League:
    def __init__(self, run_dir: Path, obs_dim: int, rng: np.random.Generator, first_iter: int = 0,
                 power: float = 2.0, floor: float = 0.05, ema: float = 0.2, ema_batch_games: int = 64,
                 ema_max_batches: int = 8):
        """The keyword defaults are upstream's; the trainers pass every value from configs/league/."""
        self.run_dir = Path(run_dir)
        self.obs_dim = obs_dim
        self.rng = rng
        self.first_iter = first_iter
        self.power, self.floor, self.ema = power, floor, ema
        self.ema_batch_games, self.ema_max_batches = ema_batch_games, ema_max_batches
        self.recent: dict[str, dict] = {}       # name -> state_dict (the trainer's in-memory pool)
        self.milestones: dict[str, Path] = {}   # name -> checkpoint path
        self.p: dict[str, float] = {}           # name -> learner win rate against it
        self.games: dict[str, int] = {}
        self._cache: tuple[str, dict] | None = None
        self._skip: set[str] = set()            # files of another observation layout

    # ---- members ----
    def set_recent(self, pool: list[dict], iters: list[int]):
        self.recent = {f"recent_it{i:05d}": sd for sd, i in zip(pool, iters)}
        for k in list(self.p):
            if k.startswith("recent_") and k not in self.recent:
                del self.p[k]
                self.games.pop(k, None)

    def drop_missing(self):
        """Forget milestones whose file is gone (trainkit/ckpt.py thins them to a bounded count)."""
        for name, f in list(self.milestones.items()):
            if not Path(f).exists():
                del self.milestones[name]
                self.p.pop(name, None)
                self.games.pop(name, None)
                if self._cache and self._cache[0] == name:
                    self._cache = None

    def refresh_milestones(self):
        self.drop_missing()
        for f in sorted(self.run_dir.glob("ckpt_it*.pt")):
            m = re.fullmatch(r"ckpt_it(\d+)\.pt", f.name)
            if (not m or int(m.group(1)) < self.first_iter or f.name in self._skip
                    or f"milestone_it{int(m.group(1)):05d}" in self.milestones):
                continue
            try:
                ck = torch.load(f, map_location="cpu", weights_only=False)
            except Exception:  # noqa: BLE001 - a file still being written is picked up next time
                continue
            if ck.get("config", {}).get("obs_dim") != self.obs_dim:
                self._skip.add(f.name)
                continue
            self.milestones[f"milestone_it{int(m.group(1)):05d}"] = f

    def names(self) -> list[str]:
        recent_iters = {n[-5:] for n in self.recent}      # a snapshot that is also a milestone is listed once
        return [n for n in self.milestones if n[-5:] not in recent_iters] + list(self.recent)

    # ---- picking ----
    def weights(self) -> np.ndarray:
        p = np.array([self.p.get(n, 0.5) for n in self.names()])
        w = (1.0 - p) ** self.power + self.floor
        return w / w.sum()

    def pick(self) -> tuple[str, dict]:
        names = self.names()
        name = names[int(self.rng.choice(len(names), p=self.weights()))]
        return name, self.state_dict(name)

    def state_dict(self, name: str) -> dict:
        if name in self.recent:
            return self.recent[name]
        if self._cache and self._cache[0] == name:
            return self._cache[1]
        sd = torch.load(self.milestones[name], map_location="cpu", weights_only=False)["policy"]
        self._cache = (name, sd)
        return sd

    # ---- results ----
    def record(self, name: str, wins: int, games: int):
        """`wins` of `games` finished pool episodes against `name` went to the learner (timeouts count as lost)."""
        if games <= 0:
            return
        rate = wins / games
        a = 1.0 - (1.0 - self.ema) ** min(games / float(self.ema_batch_games), float(self.ema_max_batches))   # a bigger batch moves the estimate further
        self.p[name] = (1.0 - a) * self.p.get(name, 0.5) + a * rate
        self.games[name] = self.games.get(name, 0) + games

    def summary(self, top: int = 6) -> str:
        rows = sorted(((self.p.get(n, 0.5), n) for n in self.names()))[:top]
        return ", ".join(f"{n.replace('milestone_', 'm').replace('recent_', 'r')} {p:.2f}" for p, n in rows)

    def state(self) -> dict:
        return {"p": dict(self.p), "games": dict(self.games)}

    def load_state(self, d: dict | None):
        if d:
            self.p.update(d.get("p", {}))
            self.games.update(d.get("games", {}))


class OpponentSlots:
    """`k` opponent models in play at once for the pool envs (env e uses slot e % k for good)."""

    def __init__(self, make_model, k: int, n_envs: int, pool_envs: np.ndarray, agents: list[int], units: int, dev):
        self.k = k
        self.models = [make_model() for _ in range(k)]
        self.names: list[str | None] = [None] * k
        self.ver = np.zeros(k, np.int64)                 # bumps when a slot gets a new opponent
        self.env_slot = np.full(n_envs, -1, np.int64)
        self.env_slot[pool_envs] = np.arange(len(pool_envs)) % k
        self.env_ver = np.zeros(n_envs, np.int64)        # the slot's version when the env's episode began
        self.rows = []                                   # per slot: the flat (env * units + agent) rows it drives
        for j in range(k):
            es = np.asarray(pool_envs)[np.arange(len(pool_envs)) % k == j]
            r = (es[:, None] * units + np.asarray(agents)[None, :]).ravel()
            self.rows.append(torch.as_tensor(r, dtype=torch.long, device=dev))
        self.wins: dict[str, int] = {}
        self.games: dict[str, int] = {}
        self.stack = StackedActors(self.models, self.rows)   # all slots in one vectorised call

    def load(self, j: int, name: str, state_dict: dict):
        self.models[j].load_state_dict(state_dict)
        self.models[j].eval()
        self.names[j] = name
        self.ver[j] += 1
        self.stack.refresh()

    def start(self):
        """Episodes running now count from here on (call once after the first loads)."""
        m = self.env_slot >= 0
        self.env_ver[m] = self.ver[self.env_slot[m]]

    @torch.no_grad()
    def act(self, act: torch.Tensor, obs, cls, mask) -> torch.Tensor:
        """Overwrite the opponent rows of `act` (flat [envs * units, ...]) with each slot's actions."""
        return self.stack.act(act, obs, cls, mask)

    def episodes_done(self, envs: np.ndarray, learner_won: np.ndarray):
        for e, w in zip(np.asarray(envs), np.asarray(learner_won)):
            j = self.env_slot[e]
            if j < 0:
                continue
            if self.env_ver[e] == self.ver[j] and self.names[j] is not None:
                n = self.names[j]
                self.games[n] = self.games.get(n, 0) + 1
                self.wins[n] = self.wins.get(n, 0) + int(bool(w))
            self.env_ver[e] = self.ver[j]

    def flush(self) -> list[tuple[str, int, int]]:
        out = [(n, self.wins.get(n, 0), g) for n, g in self.games.items()]
        self.wins, self.games = {}, {}
        return out
