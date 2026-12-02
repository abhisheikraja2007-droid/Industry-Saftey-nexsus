from __future__ import annotations
from typing import Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


class CausalConv1d(nn.Module):
    def __init__(self, in_channels: int, out_channels: int, kernel_size: int = 7):
        super().__init__()
        self.left_pad = kernel_size - 1
        self.conv = nn.Conv1d(in_channels, out_channels, kernel_size=kernel_size, padding=0)
        self.act = nn.GELU()
        self.proj = nn.Conv1d(in_channels, out_channels, kernel_size=1) if in_channels != out_channels else nn.Identity()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        # x: (B, T, F)
        x_t = x.transpose(1, 2)  # (B, F, T)
        x_padded = F.pad(x_t, (self.left_pad, 0))
        out = self.act(self.conv(x_padded) + self.proj(x_t))
        return out.transpose(1, 2)  # (B, T, out_channels)


class FeatureGATv2(nn.Module):
    def __init__(self, seq_len: int = 30, num_features: int = 10, hidden_dim: int = 30, dropout: float = 0.1):
        super().__init__()
        self.num_features = num_features
        self.seq_len = seq_len
        self.w = nn.Linear(seq_len, hidden_dim, bias=False)
        self.a = nn.Linear(2 * hidden_dim, 1, bias=False)
        self.leaky_relu = nn.LeakyReLU(0.2)
        self.dropout = nn.Dropout(dropout)
        self.out_proj = nn.Linear(hidden_dim, seq_len)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        # x: (B, T, F) -> node features: (B, F, T)
        h = self.w(x.transpose(1, 2))  # (B, F, H)
        f = self.num_features
        h_i = h.unsqueeze(2).expand(-1, -1, f, -1)  # (B, F, F, H)
        h_j = h.unsqueeze(1).expand(-1, f, -1, -1)  # (B, F, F, H)
        e = self.a(self.leaky_relu(torch.cat([h_i, h_j], dim=-1))).squeeze(-1)  # (B, F, F)
        attn = F.softmax(e, dim=-1)  # A[b, target_feature, source_feature]
        attn_drop = self.dropout(attn)
        agg = torch.bmm(attn_drop, h)  # (B, F, H)
        out = F.elu(self.out_proj(agg)).transpose(1, 2)  # (B, T, F)
        return out, attn


class TemporalGATv2(nn.Module):
    def __init__(self, num_features: int = 10, hidden_dim: int = 16, dropout: float = 0.1):
        super().__init__()
        self.w = nn.Linear(num_features, hidden_dim, bias=False)
        self.a = nn.Linear(2 * hidden_dim, 1, bias=False)
        self.leaky_relu = nn.LeakyReLU(0.2)
        self.dropout = nn.Dropout(dropout)
        self.out_proj = nn.Linear(hidden_dim, num_features)

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        # x: (B, T, F)
        h = self.w(x)  # (B, T, H)
        t = x.size(1)
        h_i = h.unsqueeze(2).expand(-1, -1, t, -1)
        h_j = h.unsqueeze(1).expand(-1, t, -1, -1)
        e = self.a(self.leaky_relu(torch.cat([h_i, h_j], dim=-1))).squeeze(-1)  # (B, T, T)
        attn = F.softmax(e, dim=-1)
        agg = torch.bmm(self.dropout(attn), h)  # (B, T, H)
        out = F.elu(self.out_proj(agg))  # (B, T, F)
        return out, attn


class MTADGAT(nn.Module):
    def __init__(self, seq_len: int = 30, num_features: int = 10, gru_hidden: int = 64):
        super().__init__()
        self.seq_len = seq_len
        self.num_features = num_features
        self.causal_conv = CausalConv1d(num_features, num_features, kernel_size=7)
        self.feature_gat = FeatureGATv2(seq_len=seq_len, num_features=num_features, hidden_dim=seq_len)
        self.temporal_gat = TemporalGATv2(num_features=num_features, hidden_dim=16)
        self.gru = nn.GRU(input_size=num_features * 3, hidden_size=gru_hidden, batch_first=True)
        self.forecast_head = nn.Sequential(
            nn.Linear(gru_hidden, 32),
            nn.GELU(),
            nn.Linear(32, num_features),
        )
        self.recon_head = nn.Sequential(
            nn.Linear(gru_hidden, 32),
            nn.GELU(),
            nn.Linear(32, num_features),
        )

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        # x: (B, 30, 10)
        conv_out = self.causal_conv(x)
        feat_out, feat_attn = self.feature_gat(conv_out)
        temp_out, _ = self.temporal_gat(conv_out)
        fused = torch.cat([x, feat_out, temp_out], dim=-1)  # (B, 30, 30)
        gru_out, _ = self.gru(fused)  # (B, 30, 64)
        recon_out = self.recon_head(gru_out)  # (B, 30, 10)
        forecast_out = self.forecast_head(gru_out[:, -1, :])  # (B, 10)
        return recon_out, forecast_out, feat_attn
