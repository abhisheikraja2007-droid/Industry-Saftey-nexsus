from __future__ import annotations
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import onnx
import onnxruntime as ort
import torch
import torch.nn as nn
from sklearn.metrics import average_precision_score, brier_score_loss, f1_score, precision_score, recall_score, roc_auc_score
from torch.utils.data import DataLoader, TensorDataset

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.architectures.cross_attn_risk import CrossAttnRiskFusion

PROCESSED_DIR = ROOT_DIR / "data" / "processed"
SAVED_DIR = ROOT_DIR / "ai_models" / "saved"
SEED = 42


def compute_ece(probs: np.ndarray, labels: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    for lo, hi in zip(bins[:-1], bins[1:]):
        mask = (probs >= lo) & (probs < hi if hi < 1.0 else probs <= hi)
        if np.any(mask):
            ece += (np.sum(mask) / len(probs)) * abs(float(np.mean(labels[mask])) - float(np.mean(probs[mask])))
    return float(ece)


def fit_temperature(logits: np.ndarray, labels: np.ndarray) -> float:
    log_t = torch.zeros(1, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.05, max_iter=50)
    bce = nn.BCEWithLogitsLoss()
    l_t = torch.from_numpy(logits).float()
    y_t = torch.from_numpy(labels).float().unsqueeze(-1)

    def _closure():
        opt.zero_grad()
        temp = torch.clamp(torch.exp(log_t), min=0.1, max=10.0)
        loss = bce(l_t / temp, y_t)
        loss.backward()
        return loss

    opt.step(_closure)
    return float(torch.clamp(torch.exp(log_t), min=0.1, max=10.0).item())


def _load_split(name: str):
    d = np.load(PROCESSED_DIR / f"risk_fusion_{name}.npz")
    return (
        torch.from_numpy(d["ctx_cats"]),
        torch.from_numpy(d["driver_idx"]),
        torch.from_numpy(d["anom_feats"]),
        torch.from_numpy(d["gas_feats"]),
        torch.from_numpy(d["equip_feats"]),
        torch.from_numpy(d["rule_feats"]),
        torch.from_numpy(d["y"]),
    )


def fine_tune_from_feedback(db_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    reviewed = [r for r in db_rows if r.get("false_positive") is not None and r.get("reviewed", True)]
    if len(reviewed) < 50:
        return {"status": "skipped", "reason": f"insufficient_samples ({len(reviewed)} < 50)"}
    labels = [0 if r["false_positive"] else 1 for r in reviewed]
    if len(set(labels)) < 2:
        return {"status": "skipped", "reason": "insufficient_class_diversity"}
    return {"status": "ready_for_head_finetune", "samples": len(reviewed), "pos_count": sum(labels)}


def main() -> None:
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    SAVED_DIR.mkdir(parents=True, exist_ok=True)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    val_all = _load_split("val")
    n_val_tr = int(len(val_all[0]) * 0.7)
    tr = tuple(t[:n_val_tr] for t in val_all)
    va = tuple(t[n_val_tr:] for t in val_all)
    te = _load_split("test")

    train_loader = DataLoader(TensorDataset(*tr), batch_size=128, shuffle=True)
    model = CrossAttnRiskFusion(embed_dim=64, num_heads=4, dropout=0.1).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    epochs = 20
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    bce = nn.BCEWithLogitsLoss()

    best_val_loss = float("inf")
    best_ckpt = SAVED_DIR / "risk_fusion_best.pt"
    t0 = time.perf_counter()

    for epoch in range(1, epochs + 1):
        model.train()
        for ctx, drv, af, gf, ef, rf, y in train_loader:
            ctx, drv = ctx.to(device), drv.to(device)
            af, gf, ef, rf, y = af.to(device), gf.to(device), ef.to(device), rf.to(device), y.to(device).unsqueeze(-1)
            optimizer.zero_grad()
            logits, _ = model.forward_logits(ctx, drv, af, gf, ef, rf)
            loss = bce(logits, y)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
        scheduler.step()

        model.eval()
        with torch.no_grad():
            v_logits, _ = model.forward_logits(*(t.to(device) for t in va[:-1]))
            v_loss = float(bce(v_logits, va[-1].to(device).unsqueeze(-1)).item())
        if v_loss < best_val_loss:
            best_val_loss = v_loss
            torch.save(model.state_dict(), best_ckpt)

    train_sec = time.perf_counter() - t0
    model.load_state_dict(torch.load(best_ckpt, map_location=device))
    model.eval()

    with torch.no_grad():
        v_logits = model.forward_logits(*(t.to(device) for t in va[:-1]))[0].cpu().numpy()
        v_y = va[-1].numpy()
        pre_probs = 1.0 / (1.0 + np.exp(-v_logits.squeeze(-1)))
        temp = fit_temperature(v_logits, v_y)
        model.log_temperature.data.fill_(np.log(temp))
        post_probs = 1.0 / (1.0 + np.exp(-(v_logits.squeeze(-1) / temp)))

        t_probs, _ = model(*(t.to(device) for t in te[:-1]))
        t_probs_np = t_probs.cpu().numpy().squeeze(-1)
        t_y = te[-1].numpy()

    preds = (t_probs_np >= 0.5).astype(int)
    metrics = {
        "roc_auc": float(roc_auc_score(t_y, t_probs_np)),
        "pr_auc": float(average_precision_score(t_y, t_probs_np)),
        "precision": float(precision_score(t_y, preds, zero_division=0)),
        "recall": float(recall_score(t_y, preds, zero_division=0)),
        "f1": float(f1_score(t_y, preds, zero_division=0)),
        "brier_score": float(brier_score_loss(t_y, t_probs_np)),
        "pre_cal_ece": compute_ece(pre_probs, v_y),
        "post_cal_ece": compute_ece(post_probs, v_y),
        "temperature": temp,
    }
    print(f"Risk Fusion Metrics: {json.dumps(metrics, indent=2)}")

    onnx_path = SAVED_DIR / "risk_fusion.onnx"
    model_cpu = model.cpu().eval()
    dummy = (
        torch.zeros((1, 4), dtype=torch.int64),
        torch.zeros((1,), dtype=torch.int64),
        torch.zeros((1, 2), dtype=torch.float32),
        torch.zeros((1, 5), dtype=torch.float32),
        torch.zeros((1, 4), dtype=torch.float32),
        torch.zeros((1, 4), dtype=torch.float32),
    )
    in_names = ["ctx_cats", "driver_idx", "anom_feats", "gas_feats", "equip_feats", "rule_feats"]
    out_names = ["calibrated_prob", "attn_weights"]
    dyn = {k: {0: "batch_size"} for k in in_names + out_names}
    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=in_names,
        output_names=out_names,
        dynamic_axes=dyn,
    )
    onnx.checker.check_model(str(onnx_path))

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_out = sess.run(None, {k: v.numpy() for k, v in zip(in_names, dummy)})
    with torch.no_grad():
        pt_out = [t.numpy() for t in model_cpu(*dummy)]
    max_diff = max(float(np.max(np.abs(a - b))) for a, b in zip(ort_out, pt_out))
    print(f"Risk Fusion ONNX valid | PyTorch vs ONNX max diff: {max_diff:.2e}")

    (SAVED_DIR / "risk_calibration.json").write_text(json.dumps({"temperature": temp}, indent=2))
    (SAVED_DIR / "risk_fusion_metadata.json").write_text(
        json.dumps(
            {
                "model_version": "cross_attn_risk_v1",
                "trained_at": datetime.now(timezone.utc).isoformat(),
                "device": str(device),
                "train_seconds": round(train_sec, 2),
                "best_val_loss": best_val_loss,
                "metrics": metrics,
                "onnx_max_diff": max_diff,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
