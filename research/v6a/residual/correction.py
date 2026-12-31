"""An optional retractable correction to a fixed, causal exponential baseline."""
from typing import NamedTuple

import torch
from torch import nn

from network import Batch, Scale, normalize, masks
from router import Offers, choose, rolling

MODES = ("residual", "no_loss", "no_prior", "no_sign")


class Evidence(NamedTuple):
    proposals: torch.Tensor   # batch, step, axis, path
    ready: torch.Tensor       # batch, step, path
    baseline: torch.Tensor    # batch, step, axis
    base_mix: torch.Tensor    # batch, step, axis, path
    features: torch.Tensor    # batch, step, axis, invariant statistics
    direction: torch.Tensor   # batch, step, axis, two signed past innovations


class Adjusted(NamedTuple):
    forecast: torch.Tensor
    strength: torch.Tensor
    alternative_mix: torch.Tensor


def innovations(key, error):
    """Smooth symbol overlap; weights vanish for all unmet or future cues."""
    lag, visible = masks(key.size(1), key.device)
    proximity = ((key @ key.transpose(1, 2) - .40) / .55).clamp(0., 1.).square()
    weight = proximity[:, None] * visible * torch.exp2(-lag / key.new_tensor([2., 24.])[:, None, None])
    mass = weight.sum(-1, keepdim=True)
    support = (mass / (mass + 1.)).transpose(1, 2).transpose(2, 3)
    # Dividing by at least one shrinks corrections from weak, isolated matches.
    signed = (weight @ error[:, None].clamp(-3., 3.)) / mass.clamp_min(1.)
    return signed.permute(0, 2, 3, 1), support.expand(-1, -1, error.size(-1), -1)


def prepare(offers: Offers, batch: Batch, scale: Scale, mode: str) -> Evidence:
    if mode not in MODES:
        raise ValueError(mode)
    k = 3 if mode == "no_prior" else 4
    p, ready = offers.prediction[..., :k], offers.ready[..., :k]
    truth = normalize(batch, scale)[1]
    error = (truth[..., None] - p).clamp(-3., 3.)
    # Exactly the 2402 comparator for half_life=18 and sharpness=8.
    loss = error.square()
    base, a = choose(p, ready, -8. * rolling(loss, (18.,))[:, :, 0])
    zero = base.new_zeros((*base.shape, 2))
    if mode == "no_loss":
        # The default remains adaptive. The correction sees only a constant.
        return Evidence(p, ready, base, a, torch.ones_like(base[..., None]), zero)
    deviation = truth - base
    gain = (deviation[..., None].square().clamp_max(9.) - loss).clamp(-4., 4.)
    z = torch.cat([gain, gain.square(), error.abs(), error.sign()], -1)
    mean, square, mae, signs = rolling(z, (1., 4., 18.)).chunk(4, dim=-1)
    var = (square - mean.square()).clamp_min(0.)
    pooled = mean.mean(3, keepdim=True).expand_as(mean)
    fields = [mean, var, mae, pooled]
    if mode != "no_sign":
        # Persistent and reversing forecast errors have different sign products.
        # Changing signs globally cannot change the confidence network.
        fields += [signs.abs(), signs * signs[:, :, -1:]]
    features = torch.cat(fields, -1).transpose(2, 3).flatten(3)
    if mode == "no_sign":
        return Evidence(p, ready, base, a, features, zero)
    residual, support = innovations(batch.key, deviation)
    features = torch.cat([features, residual.abs(), support], -1)
    return Evidence(p, ready, base, a, features, residual)


class Correction(nn.Module):
    def __init__(self, mode="residual"):
        super().__init__()
        if mode not in MODES:
            raise ValueError(mode)
        self.mode = mode
        self.paths = 3 if mode == "no_prior" else 4
        self.use_signs = mode in ("no_prior", "residual")
        width = 1 if mode == "no_loss" else 12 * self.paths
        if self.use_signs:
            width = 18 * self.paths + 4
        outputs = self.paths + 1 + (2 if self.use_signs else 0)
        self.scorer = nn.Sequential(nn.Linear(width, 40), nn.SiLU(), nn.Linear(40, outputs))
        with torch.no_grad():
            self.scorer[-1].bias[self.paths].fill_(-2.)

    def forward(self, data: Evidence, enabled=True) -> Adjusted:
        p, ready, base, base_mix, features, direction = data
        if not enabled:
            return Adjusted(base, torch.zeros_like(base), base_mix)
        score = self.scorer(features)
        alternative, alpha = choose(p, ready, score[..., :self.paths])
        strength = score[..., self.paths].sigmoid()
        warm = torch.arange(base.size(1), device=base.device) >= 4
        strength = strength * warm[None, :, None]
        if self.use_signs:
            signed = (score[..., -2:].tanh() * direction).sum(-1)
            alternative = alternative + .75 * signed.tanh()
        # No persistent latch. At each timestep the innovation is relative to
        # the baseline again, rather than to a previous corrected prediction.
        change = (alternative - base).clamp(-2., 2.)
        return Adjusted(base + strength * change, strength, alpha)


@torch.no_grad()
def predict(predictor, correction, scale, x, key, completed, enabled=True):
    n = len(x)
    if (not 1 <= n <= 112 or x.shape != (n, 44) or key.shape != (n, 16)
            or completed.shape != (n - 1, 5)
            or not all(torch.isfinite(z).all() for z in (x, key, completed))):
        raise ValueError("Missing or invalid terminal observation.")
    batch = Batch(x[None], key[None], torch.cat([completed, x.new_zeros((1, 5))])[None])
    data = prepare(predictor(batch, scale), batch, scale, correction.mode)
    result = correction(data, enabled=enabled)
    return scale.my + scale.sy * result.forecast[0, -1], result.strength[0, -1]
