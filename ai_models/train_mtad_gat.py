from __future__ import annotations
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Tuple

import numpy as np
import onnx
import onnxruntime as ort
import torch
import torch.nn as nn
from scipy.stats import genpareto
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score, average_precision_score
from torch.utils.data import DataLoader, TensorDataset

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.architectures.mtad_gat import MTADGAT
from ai_models.feature_config import FAULT_TYPE_MAP, FEATURE_NAMES, FEATURE_VERSION, NUM_FEATURES, SEQ_LEN

PROCESSED_DIR = ROOT_DIR / "data" / "processed"
SAVED_DIR = ROOT_DIR / "ai_models" / "saved"
SEED = 42


def fit_pot_threshold(scores: np.ndarray, q: float = 0.98, target_p: float = 0.005) -> Dict[str, float]:
    u = float(np.quantile(scores, q))
    exceedances = scores[scores > u] - u
    if len(exceedances) < 15 or np.std(exceedances) < 1e-8:
        fallback = float(np.quantile(scores, 0.995))
        return {"u": u, "xi": 0.0, "beta": 1e-4, "threshold": fallback, "method": "quantile_fallback"}
    try:
        xi, _, beta = genpareto.fit(exceedances, floc=0.0)
        n_total = len(scores)
        n_exc = len(exceedances)
        if abs(xi) < 1e-6:
            thresh = u + beta * np.log((n_exc / n_total) / target_p)
        else:
            thresh = u + (beta / xi) * (np.power((target_p * n_total) / n_exc, -xi) - 1.0)
        if not np.isfinite(thresh) or thresh <= u:
            thresh = float(np.quantile(scores, 0.995))
        return {"u": u, "xi": float(xi), "beta": float(beta), "threshold": float(thresh), "method": "pot_gpd"}
    except Exception:
        fallback = float(np.quantile(scores, 0.995))
        return {"u": u, "xi": 0.0, "beta": 1e-4, "threshold": fallback, "method": "quantile_fallback"}


def compute_composite_scores(
    x_norm: np.ndarray,
    x_next_norm: np.ndarray,
    recon: np.ndarray,
    forecast: np.ndarray,
    gamma: float = 0.5,
) -> Tuple[np.ndarray, np.ndarray]:
    e_f = np.abs(x_next_norm - forecast)  # (N, F)
    e_r = np.mean(np.abs(x_norm - recon), axis=1)  # (N, F)
    per_feature = e_f + gamma * e_r
    agg = np.mean(per_feature, axis=1)
    return agg, per_feature


def run_batched_inference(model: nn.Module, x: np.ndarray, device: torch.device, batch_size: int = 256) -> Tuple[np.ndarray, np.ndarray]:
    model.eval()
    recons, forecasts = [], []
    with torch.no_grad():
        for i in range(0, len(x), batch_size):
            xb = torch.from_numpy(x[i : i + batch_size]).to(device)
            r, f, _ = model(xb)
            recons.append(r.cpu().numpy())
            forecasts.append(f.cpu().numpy())
    return np.concatenate(recons, axis=0), np.concatenate(forecasts, axis=0)


def main() -> None:
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    SAVED_DIR.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"PyTorch: {torch.__version__} | Device: {device}")
    if device.type == "cuda":
        print(f"GPU: {torch.cuda.get_device_name(0)}")

    train_npz = np.load(PROCESSED_DIR / "train_sequences.npz")
    val_npz = np.load(PROCESSED_DIR / "val_sequences.npz")
    test_npz = np.load(PROCESSED_DIR / "test_sequences.npz")
    norm_npz = np.load(PROCESSED_DIR / "normalization_stats.npz")

    x_train = train_npz["X_norm"]
    y_train_next = train_npz["X_next_norm"]

    val_norm_mask = val_npz["hazard_labels"] == 0
    x_val_norm = val_npz["X_norm"][val_norm_mask]
    y_val_norm_next = val_npz["X_next_norm"][val_norm_mask]

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(x_train), torch.from_numpy(y_train_next)),
        batch_size=128,
        shuffle=True,
        pin_memory=(device.type == "cuda"),
    )

    model = MTADGAT(seq_len=SEQ_LEN, num_features=NUM_FEATURES, gru_hidden=64).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    epochs = 25
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)
    mse = nn.MSELoss()

    best_val_loss = float("inf")
    best_ckpt = SAVED_DIR / "mtad_gat_best.pt"
    t0 = time.perf_counter()

    for epoch in range(1, epochs + 1):
        model.train()
        train_loss = 0.0
        for xb, yb in train_loader:
            xb = xb.to(device, non_blocking=True)
            yb = yb.to(device, non_blocking=True)
            optimizer.zero_grad()
            recon, forecast, _ = model(xb)
            loss = mse(forecast, yb) + mse(recon, xb)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            train_loss += loss.item() * len(xb)
        scheduler.step()
        train_loss /= len(x_train)

        r_val, f_val = run_batched_inference(model, x_val_norm, device)
        val_loss = float(np.mean((y_val_norm_next - f_val) ** 2) + np.mean((x_val_norm - r_val) ** 2))
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            torch.save(model.state_dict(), best_ckpt)
        if epoch % 5 == 0 or epoch == 1:
            print(f"Epoch {epoch:02d}/{epochs} | train_loss={train_loss:.5f} | val_loss={val_loss:.5f}")

    train_sec = time.perf_counter() - t0
    model.load_state_dict(torch.load(best_ckpt, map_location=device))
    model.eval()

    # POT calibration on normal validation windows only
    r_val, f_val = run_batched_inference(model, x_val_norm, device)
    val_scores, _ = compute_composite_scores(x_val_norm, y_val_norm_next, r_val, f_val, gamma=0.5)
    pot = fit_pot_threshold(val_scores, q=0.98, target_p=0.005)
    print(f"POT Calibration: {pot}")

    # Test evaluation
    x_test = test_npz["X_norm"]
    y_test_next = test_npz["X_next_norm"]
    y_test_lbl = test_npz["hazard_labels"]
    fault_lbl = test_npz["fault_type_labels"]

    r_test, f_test = run_batched_inference(model, x_test, device)
    test_scores, _ = compute_composite_scores(x_test, y_test_next, r_test, f_test, gamma=0.5)
    preds = (test_scores > pot["threshold"]).astype(int)

    metrics = {
        "precision": float(precision_score(y_test_lbl, preds, zero_division=0)),
        "recall": float(recall_score(y_test_lbl, preds, zero_division=0)),
        "f1": float(f1_score(y_test_lbl, preds, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_test_lbl, test_scores)),
        "pr_auc": float(average_precision_score(y_test_lbl, test_scores)),
        "per_fault_recall": {},
    }
    for fname, fid in FAULT_TYPE_MAP.items():
        if fid == 0:
            continue
        mask = fault_lbl == fid
        if np.any(mask):
            metrics["per_fault_recall"][fname] = float(np.mean(preds[mask]))
    print(f"Test Metrics: {json.dumps(metrics, indent=2)}")

    # Export ONNX opset 18
    onnx_path = SAVED_DIR / "mtad_gat.onnx"
    model_cpu = model.cpu().eval()
    dummy = torch.randn(1, SEQ_LEN, NUM_FEATURES, dtype=torch.float32)
    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["recon_out", "forecast_out", "feature_attention"],
        dynamic_axes={"input": {0: "batch_size"}, "recon_out": {0: "batch_size"}, "forecast_out": {0: "batch_size"}, "feature_attention": {0: "batch_size"}},
    )
    onnx.checker.check_model(str(onnx_path))

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_out = sess.run(None, {"input": dummy.numpy()})
    with torch.no_grad():
        pt_out = [t.numpy() for t in model_cpu(dummy)]
    max_diff = max(float(np.max(np.abs(a - b))) for a, b in zip(ort_out, pt_out))
    print(f"ONNX export valid | PyTorch vs ONNX max diff: {max_diff:.2e}")

    np.savez_compressed(
        SAVED_DIR / "mtad_stats.npz",
        mean=norm_npz["mean"],
        std=norm_npz["std"],
        threshold=np.array([pot["threshold"]], dtype=np.float32),
        pot_u=np.array([pot["u"]], dtype=np.float32),
        pot_xi=np.array([pot["xi"]], dtype=np.float32),
        pot_beta=np.array([pot["beta"]], dtype=np.float32),
        gamma=np.array([0.5], dtype=np.float32),
        feature_names=np.array(FEATURE_NAMES),
    )

    meta = {
        "model_version": "mtad_gat_v1",
        "feature_version": FEATURE_VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "device": str(device),
        "epochs": epochs,
        "train_seconds": round(train_sec, 2),
        "best_val_loss": best_val_loss,
        "pot": pot,
        "test_metrics": metrics,
        "onnx_max_diff": max_diff,
    }
    (SAVED_DIR / "mtad_metadata.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
