from __future__ import annotations
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

import numpy as np
import onnx
import onnxruntime as ort
import torch
from torch.utils.data import DataLoader, TensorDataset

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.architectures.patchtst import PatchTST
from ai_models.feature_config import (
    FORECAST_HORIZONS_MINUTES,
    GAS_FEATURE_NAMES,
    QUANTILE_LEVELS,
    SEQ_LEN,
)

PROCESSED_DIR = ROOT_DIR / "data" / "processed"
SAVED_DIR = ROOT_DIR / "ai_models" / "saved"
SEED = 42


def pinball_loss(preds: torch.Tensor, target: torch.Tensor, quantiles: list[float]) -> torch.Tensor:
    # preds: (B, 3, 3, 3), target: (B, 3, 3)
    losses = []
    for idx, q in enumerate(quantiles):
        err = target - preds[..., idx]
        losses.append(torch.maximum(q * err, (q - 1.0) * err))
    return torch.stack(losses, dim=-1).mean()


def evaluate_quantiles(preds: np.ndarray, target: np.ndarray) -> Dict[str, object]:
    cov = {}
    for idx, q in enumerate(QUANTILE_LEVELS):
        cov[f"p{int(q * 100)}_coverage"] = float(np.mean(target <= preds[..., idx]))
    crossing_rate = float(
        np.mean((preds[..., 0] > preds[..., 1]) | (preds[..., 1] > preds[..., 2]))
    )
    mae = float(np.mean(np.abs(target - preds[..., 1])))
    rmse = float(np.sqrt(np.mean((target - preds[..., 1]) ** 2)))
    return {**cov, "crossing_rate": crossing_rate, "mae_p50": mae, "rmse_p50": rmse}


def main() -> None:
    torch.manual_seed(SEED)
    np.random.seed(SEED)
    SAVED_DIR.mkdir(parents=True, exist_ok=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"PyTorch: {torch.__version__} | Device: {device}")

    train_npz = np.load(PROCESSED_DIR / "train_sequences.npz")
    val_npz = np.load(PROCESSED_DIR / "val_sequences.npz")
    test_npz = np.load(PROCESSED_DIR / "test_sequences.npz")

    x_train, y_train = train_npz["X"], train_npz["Y_gas_horizons"]
    x_val, y_val = val_npz["X"], val_npz["Y_gas_horizons"]
    x_test, y_test = test_npz["X"], test_npz["Y_gas_horizons"]

    train_loader = DataLoader(
        TensorDataset(torch.from_numpy(x_train), torch.from_numpy(y_train)),
        batch_size=128,
        shuffle=True,
        pin_memory=(device.type == "cuda"),
    )

    model = PatchTST(seq_len=SEQ_LEN).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-4)
    epochs = 25
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs)

    best_val_loss = float("inf")
    best_ckpt = SAVED_DIR / "patchtst_best.pt"
    t0 = time.perf_counter()

    for epoch in range(1, epochs + 1):
        model.train()
        tr_loss = 0.0
        for xb, yb in train_loader:
            xb = xb.to(device, non_blocking=True)
            yb = yb.to(device, non_blocking=True)
            optimizer.zero_grad()
            preds = model(xb)
            loss = pinball_loss(preds, yb, QUANTILE_LEVELS)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()
            tr_loss += loss.item() * len(xb)
        scheduler.step()
        tr_loss /= len(x_train)

        model.eval()
        with torch.no_grad():
            vp = model(torch.from_numpy(x_val).to(device))
            val_loss = float(pinball_loss(vp, torch.from_numpy(y_val).to(device), QUANTILE_LEVELS).item())
        if val_loss < best_val_loss:
            best_val_loss = val_loss
            torch.save(model.state_dict(), best_ckpt)
        if epoch % 5 == 0 or epoch == 1:
            print(f"Epoch {epoch:02d}/{epochs} | train_pinball={tr_loss:.4f} | val_pinball={val_loss:.4f}")

    train_sec = time.perf_counter() - t0
    model.load_state_dict(torch.load(best_ckpt, map_location=device))
    model.eval()

    with torch.no_grad():
        val_preds = model(torch.from_numpy(x_val).to(device)).cpu().numpy()
        test_preds = model(torch.from_numpy(x_test).to(device)).cpu().numpy()

    val_metrics = evaluate_quantiles(val_preds, y_val)
    test_metrics = evaluate_quantiles(test_preds, y_test)
    print(f"Val Metrics:  {json.dumps(val_metrics, indent=2)}")
    print(f"Test Metrics: {json.dumps(test_metrics, indent=2)}")

    onnx_path = SAVED_DIR / "patchtst_ttf.onnx"
    model_cpu = model.cpu().eval()
    dummy = torch.randn(1, SEQ_LEN, 10, dtype=torch.float32)
    torch.onnx.export(
        model_cpu,
        dummy,
        str(onnx_path),
        export_params=True,
        opset_version=18,
        do_constant_folding=True,
        input_names=["input"],
        output_names=["forecast_quantiles"],
        dynamic_axes={"input": {0: "batch_size"}, "forecast_quantiles": {0: "batch_size"}},
    )
    onnx.checker.check_model(str(onnx_path))

    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    ort_out = sess.run(None, {"input": dummy.numpy()})[0]
    with torch.no_grad():
        pt_out = model_cpu(dummy).numpy()
    max_diff = float(np.max(np.abs(ort_out - pt_out)))
    print(f"PatchTST ONNX valid | PyTorch vs ONNX max diff: {max_diff:.2e}")

    np.savez_compressed(
        SAVED_DIR / "patchtst_stats.npz",
        gas_names=np.array(GAS_FEATURE_NAMES),
        horizons_minutes=np.array(FORECAST_HORIZONS_MINUTES, dtype=np.int64),
        quantiles=np.array(QUANTILE_LEVELS, dtype=np.float32),
    )
    meta = {
        "model_version": "patchtst_v1",
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "device": str(device),
        "epochs": epochs,
        "train_seconds": round(train_sec, 2),
        "best_val_pinball": best_val_loss,
        "val_metrics": val_metrics,
        "test_metrics": test_metrics,
        "onnx_max_diff": max_diff,
    }
    (SAVED_DIR / "patchtst_metadata.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
