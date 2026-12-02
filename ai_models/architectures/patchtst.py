from __future__ import annotations
from typing import Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


class RevIN(nn.Module):
    def __init__(self, num_features: int = 3, eps: float = 1e-5, affine: bool = True):
        super().__init__()
        self.num_features = num_features
        self.eps = eps
        self.affine = affine
        if affine:
            self.affine_weight = nn.Parameter(torch.ones(1, 1, num_features))
            self.affine_bias = nn.Parameter(torch.zeros(1, 1, num_features))

    def normalize(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        # x: (B, T, C)
        mean = x.mean(dim=1, keepdim=True)
        var = x.var(dim=1, unbiased=False, keepdim=True)
        stdev = torch.sqrt(var + self.eps)
        x_norm = (x - mean) / stdev
        if self.affine:
            x_norm = x_norm * self.affine_weight + self.affine_bias
        return x_norm, mean, stdev

    def denormalize(self, y: torch.Tensor, mean: torch.Tensor, stdev: torch.Tensor) -> torch.Tensor:
        # y: (B, C, H, Q), mean/stdev: (B, 1, C)
        m = mean.squeeze(1).unsqueeze(-1).unsqueeze(-1)  # (B, C, 1, 1)
        s = stdev.squeeze(1).unsqueeze(-1).unsqueeze(-1)
        if self.affine:
            w = self.affine_weight.squeeze(1).unsqueeze(-1).unsqueeze(-1)
            b = self.affine_bias.squeeze(1).unsqueeze(-1).unsqueeze(-1)
            w_safe = torch.where(w.abs() < 1e-6, torch.sign(w) * 1e-6 + 1e-6, w)
            y = (y - b) / w_safe
        return y * s + m


class PatchTST(nn.Module):
    def __init__(
        self,
        seq_len: int = 30,
        patch_len: int = 6,
        stride: int = 3,
        num_gases: int = 3,
        num_horizons: int = 3,
        num_quantiles: int = 3,
        d_model: int = 64,
        n_heads: int = 4,
        n_layers: int = 2,
        dropout: float = 0.1,
    ):
        super().__init__()
        self.seq_len = seq_len
        self.patch_len = patch_len
        self.stride = stride
        self.num_gases = num_gases
        self.num_horizons = num_horizons
        self.num_quantiles = num_quantiles
        self.num_patches = (seq_len - patch_len) // stride + 1  # 9

        self.revin = RevIN(num_features=num_gases, eps=1e-5, affine=True)
        self.patch_proj = nn.Linear(patch_len, d_model)
        self.pos_embed = nn.Parameter(torch.randn(1, self.num_patches, d_model) * 0.02)
        encoder_layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=128,
            dropout=dropout,
            activation="gelu",
            batch_first=True,
        )
        self.encoder = nn.TransformerEncoder(encoder_layer, num_layers=n_layers)
        self.head = nn.Sequential(
            nn.Flatten(start_dim=1),
            nn.Linear(self.num_patches * d_model, 128),
            nn.GELU(),
            nn.Linear(128, num_horizons * num_quantiles),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, 30, 10) -> extract first 3 gas channels
        x_gas = x[:, :, : self.num_gases]  # (B, 30, 3)
        b = x_gas.size(0)
        x_norm, mean, stdev = self.revin.normalize(x_gas)  # (B, 30, 3)

        # Channel-independent: (B, 3, 30) -> (B*3, 30)
        ci = x_norm.transpose(1, 2).reshape(b * self.num_gases, self.seq_len)
        patches = ci.unfold(dimension=1, size=self.patch_len, step=self.stride)  # (B*3, 9, 6)
        tok = self.patch_proj(patches) + self.pos_embed  # (B*3, 9, 64)
        enc = self.encoder(tok)  # (B*3, 9, 64)
        raw_out = self.head(enc).view(b, self.num_gases, self.num_horizons, self.num_quantiles)

        # Monotonic quantile parameterization: P10 <= P50 <= P90
        p10 = raw_out[..., 0:1]
        d50 = F.softplus(raw_out[..., 1:2])
        d90 = F.softplus(raw_out[..., 2:3])
        p50 = p10 + d50
        p90 = p50 + d90
        q_norm = torch.cat([p10, p50, p90], dim=-1)  # (B, 3, 3, 3)

        return self.revin.denormalize(q_norm, mean, stdev)
