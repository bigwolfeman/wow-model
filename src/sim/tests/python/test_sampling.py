"""The fast sampler matches torch.distributions.Categorical, and stacked opponents drive their own rows."""
import sys
from pathlib import Path

import pytest

torch = pytest.importorskip("torch")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "python"))

from duelgym.sampling import StackedActors, categorical  # noqa: E402

NEG = -1e9


def test_categorical_matches_torch_distribution():
    g = torch.Generator().manual_seed(3)
    logits = torch.randn(512, 9, generator=g) * 3
    mask = torch.rand(512, 9, generator=g) > 0.3
    mask[:, 0] = True
    logits = logits.masked_fill(~mask, NEG)
    ref = torch.distributions.Categorical(logits=logits)
    a = ref.sample()
    _, lp, ent = categorical(logits, a)
    assert torch.allclose(lp, ref.log_prob(a), atol=1e-5)
    assert torch.allclose(ent, ref.entropy(), atol=1e-4)
    g_act, _, _ = categorical(logits, greedy=True)
    assert torch.equal(g_act, logits.argmax(-1))


def test_categorical_samples_follow_the_probabilities_and_skip_masked_actions():
    torch.manual_seed(0)
    logits = torch.tensor([[0.0, 1.0, NEG, 2.0]]).expand(200_000, 4).contiguous()
    a, _, _ = categorical(logits)
    freq = torch.bincount(a, minlength=4).float() / a.numel()
    p = torch.softmax(logits[0], -1)
    assert freq[2] == 0
    assert torch.allclose(freq, p, atol=0.005)


class Peaked(torch.nn.Module):
    """A tiny actor whose action is always `k` (one huge logit), shaped like the policies' act()."""

    def __init__(self, k: int, n: int = 6):
        super().__init__()
        self.lin = torch.nn.Linear(3, n)
        with torch.no_grad():
            self.lin.weight.zero_()
            self.lin.bias.fill_(0.0)
            self.lin.bias[k] = 50.0

    def act(self, obs, cls, mask):
        logits = self.lin(obs).masked_fill(~mask, NEG)
        a, lp, ent = categorical(logits)
        return torch.stack([a, a], -1), lp, ent, lp

    forward = act


@pytest.mark.parametrize("stack", [True, False])
def test_stacked_actors_write_each_models_rows(stack):
    StackedActors.STACK = stack
    try:
        models = [Peaked(k) for k in (1, 2, 3)]
        rows = [torch.tensor([0, 3, 6]), torch.tensor([1, 4]), torch.tensor([7, 8, 9])]   # unequal sets
        sa = StackedActors(models, rows)
        sa.refresh()
        obs = torch.randn(10, 3)
        mask = torch.ones(10, 6, dtype=torch.bool)
        act = torch.full((10, 2), -1, dtype=torch.long)
        out = sa.act(act, obs, torch.zeros(10, dtype=torch.long), mask)
        for k, r in zip((1, 2, 3), rows):
            assert (out[r] == k).all()
        assert (out[[2, 5]] == -1).all()            # rows no model owns are left alone
        if stack:
            assert sa.ok                           # the vectorised path was used, not the fallback
    finally:
        StackedActors.STACK = True
