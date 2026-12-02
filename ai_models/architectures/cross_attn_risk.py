from __future__ import annotations
import math
from typing import Tuple

import torch
import torch.nn as nn
import torch.nn.functional as F


class ExplicitCrossAttentionBlock(nn.Module):
    def __init__(self, embed_dim: int = 64, num_heads: int = 4, dropout: float = 0.1):
        super().__init__()
        self.embed_dim = embed_dim
        self.num_heads = num_heads
        self.head_dim = embed_dim // num_heads

        self.q_proj = nn.Linear(embed_dim, embed_dim)
        self.k_proj = nn.Linear(embed_dim, embed_dim)
        self.v_proj = nn.Linear(embed_dim, embed_dim)
        self.out_proj = nn.Linear(embed_dim, embed_dim)

        self.norm1 = nn.LayerNorm(embed_dim)
        self.norm2 = nn.LayerNorm(embed_dim)
        self.drop = nn.Dropout(dropout)
        self.ffn = nn.Sequential(
            nn.Linear(embed_dim, embed_dim * 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(embed_dim * 2, embed_dim),
        )

    def forward(self, q: torch.Tensor, k: torch.Tensor, v: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        b, lq, d = q.shape
        lk = k.size(1)

        qh = self.q_proj(q).view(b, lq, self.num_heads, self.head_dim).transpose(1, 2)
        kh = self.k_proj(k).view(b, lk, self.num_heads, self.head_dim).transpose(1, 2)
        vh = self.v_proj(v).view(b, lk, self.num_heads, self.head_dim).transpose(1, 2)

        scores = torch.matmul(qh, kh.transpose(-2, -1)) / math.sqrt(self.head_dim)
        attn_heads = F.softmax(scores, dim=-1)  # (B, H, 4, 4)
        ctx = torch.matmul(self.drop(attn_heads), vh)  # (B, H, 4, D_h)
        ctx = ctx.transpose(1, 2).contiguous().view(b, lq, d)

        x = self.norm1(q + self.drop(self.out_proj(ctx)))
        x = self.norm2(x + self.drop(self.ffn(x)))
        return x, attn_heads.mean(dim=1)  # (B, 4, 64), (B, 4, 4)


class CrossAttnRiskFusion(nn.Module):
    def __init__(self, embed_dim: int = 64, num_heads: int = 4, dropout: float = 0.1):
        super().__init__()
        self.permit_emb = nn.Embedding(4, embed_dim)
        self.equip_emb = nn.Embedding(4, embed_dim)
        self.shift_emb = nn.Embedding(3, embed_dim)
        self.ppe_emb = nn.Embedding(3, embed_dim)

        self.driver_emb = nn.Embedding(11, 16)  # 10 features + unknown(10)
        self.tok_anom = nn.Sequential(nn.Linear(2 + 16, embed_dim), nn.LayerNorm(embed_dim))
        self.tok_gas = nn.Sequential(nn.Linear(5, embed_dim), nn.LayerNorm(embed_dim))
        self.tok_equip = nn.Sequential(nn.Linear(4, embed_dim), nn.LayerNorm(embed_dim))
        self.tok_rules = nn.Sequential(nn.Linear(4, embed_dim), nn.LayerNorm(embed_dim))

        self.block1 = ExplicitCrossAttentionBlock(embed_dim, num_heads, dropout)
        self.block2 = ExplicitCrossAttentionBlock(embed_dim, num_heads, dropout)

        self.classifier = nn.Sequential(
            nn.Flatten(start_dim=1),
            nn.Linear(4 * embed_dim, 64),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(64, 1),
        )
        self.log_temperature = nn.Parameter(torch.zeros(1))

    def forward_logits(
        self,
        ctx_cats: torch.Tensor,     # (B, 4) int64: [permit, equip, shift, ppe]
        driver_idx: torch.Tensor,   # (B,) int64
        anom_feats: torch.Tensor,   # (B, 2) float32
        gas_feats: torch.Tensor,    # (B, 5) float32
        equip_feats: torch.Tensor,  # (B, 4) float32
        rule_feats: torch.Tensor,   # (B, 4) float32
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        q = torch.stack(
            [
                self.permit_emb(ctx_cats[:, 0]),
                self.equip_emb(ctx_cats[:, 1]),
                self.shift_emb(ctx_cats[:, 2]),
                self.ppe_emb(ctx_cats[:, 3]),
            ],
            dim=1,
        )  # (B, 4, 64)

        d_emb = self.driver_emb(driver_idx)  # (B, 16)
        t0 = self.tok_anom(torch.cat([anom_feats, d_emb], dim=-1))
        t1 = self.tok_gas(gas_feats)
        t2 = self.tok_equip(equip_feats)
        t3 = self.tok_rules(rule_feats)
        kv = torch.stack([t0, t1, t2, t3], dim=1)  # (B, 4, 64)

        h, _ = self.block1(q, kv, kv)
        h, attn = self.block2(h, kv, kv)
        logits = self.classifier(h)  # (B, 1)
        return logits, attn

    def forward(
        self,
        ctx_cats: torch.Tensor,
        driver_idx: torch.Tensor,
        anom_feats: torch.Tensor,
        gas_feats: torch.Tensor,
        equip_feats: torch.Tensor,
        rule_feats: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        logits, attn = self.forward_logits(ctx_cats, driver_idx, anom_feats, gas_feats, equip_feats, rule_feats)
        temp = torch.clamp(torch.exp(self.log_temperature), min=0.1, max=10.0)
        calibrated_prob = torch.sigmoid(logits / temp)
        return calibrated_prob, attn
