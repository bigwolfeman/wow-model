"""Fast action sampling for the policies.

`categorical` samples (or scores) masked logits with the same distribution as
torch.distributions.Categorical, without the object's validation and normalisation overhead, which
dominates at the trainers' batch sizes. `StackedActors` runs several opponent models of one architecture
in a single vectorised call (torch.func.vmap over stacked weights) instead of one call per model.
"""
from __future__ import annotations

import torch


def categorical(logits: torch.Tensor, action: torch.Tensor | None = None, greedy: bool = False):
    """(action, log-prob, entropy) for categorical `logits` [B, K] whose invalid entries are already
    filled with a large negative number. Sampling uses the Gumbel-max trick."""
    logp_all = torch.log_softmax(logits.float(), -1)
    if action is None:
        if greedy:
            action = logp_all.argmax(-1)
        else:
            u = torch.rand_like(logp_all).clamp(min=1e-20)   # out of place: vmap has no rule for clamp_
            action = (logp_all - torch.log(-torch.log(u))).argmax(-1)
    logp = logp_all.gather(-1, action.unsqueeze(-1)).squeeze(-1)
    ent = -(logp_all.exp() * logp_all).sum(-1)
    return action, logp, ent


class StackedActors:
    """k models with identical architecture, each driving its own fixed set of rows of a flat batch.

    act() gathers each model's rows (padded to the longest row set by repeating the model's first row; a
    padded row's action is a second sample of the same model for that row, so it is harmless), evaluates
    all models at once with vmap over their stacked parameters, and writes the sampled actions back.
    Falls back to a loop over the models when vmap is unavailable for the model (set STACK=False to
    force the loop)."""

    STACK = True

    def __init__(self, models: list[torch.nn.Module], rows: list[torch.Tensor]):
        self.models = models
        self.rows = rows
        self.k = len(models)
        self.n = max((len(r) for r in rows), default=0)
        dev = rows[0].device if rows else torch.device("cpu")
        # padded row index per model; padding repeats the model's first row and is discarded
        self.pad = torch.zeros((self.k, max(self.n, 1)), dtype=torch.long, device=dev)
        self.valid = []
        for j, r in enumerate(rows):
            if len(r):
                self.pad[j, :len(r)] = r
                self.pad[j, len(r):] = r[0]
            self.valid.append(len(r))
        self.params = None
        self.ok = self.STACK and self.k > 1 and self.n > 0 and min(self.valid) > 0   # a model with no
        # rows would pad onto row 0, which is not its own: use the loop then

    def refresh(self):
        """Call after any model's weights change."""
        if not self.ok:
            return
        from torch.func import stack_module_state
        for m in self.models:   # opponents only ever act; stacking needs one mode for all
            m.eval()
        params, buffers = stack_module_state(self.models)
        self.params, self.buffers = params, buffers
        self.base = self.models[0]

    @torch.no_grad()
    def act(self, act: torch.Tensor, obs: torch.Tensor, cls: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        if self.ok and self.params is not None:
            try:
                from torch.func import functional_call, vmap
                base = self.base

                def one(p, b, o, c, m):
                    return functional_call(base, (p, b), (o, c, m))[0]

                o, c, m = obs[self.pad], cls[self.pad], mask[self.pad]
                out = vmap(one, randomness="different")(self.params, self.buffers, o, c, m)
                act[self.pad.view(-1)] = out.reshape(-1, out.shape[-1])
                return act
            except Exception as ex:   # an op without a vmap rule: fall back to the loop for good
                print(f"StackedActors: vmap failed ({type(ex).__name__}: {ex}); using one call per model",
                      flush=True)
                self.ok = False
        for j, r in enumerate(self.rows):
            if len(r):
                act[r] = self.models[j].act(obs[r], cls[r], mask[r])[0]
        return act
