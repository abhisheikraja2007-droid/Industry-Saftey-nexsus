from __future__ import annotations
import json
import sys
import time
from pathlib import Path

import numpy as np
import onnxruntime as ort

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.anomaly_detector import MTADGATDetector
from ai_models.feature_config import FEATURE_NAMES
from ai_models.forecaster import PatchTSTForecaster
from ai_models.risk_scorer import CrossAttnRiskScorer


def main() -> None:
    mtad = MTADGATDetector()
    assert mtad.load(), "MTADGATDetector ONNX missing"
    patchtst = PatchTSTForecaster()
    assert patchtst.load(), "PatchTSTForecaster ONNX missing"
    risk = CrossAttnRiskScorer()
    assert risk.load(), "CrossAttnRiskScorer ONNX missing"

    test_npz = np.load(ROOT_DIR / "data" / "processed" / "test_sequences.npz")
    x = test_npz["X"][0]

    # Warm-up
    for _ in range(50):
        m = mtad.predict_window(x)
        f = patchtst.predict(x)
        risk.score([1, 1, 1, 0], 0, [m["score"], float(m["is_anomaly"])], [0.1, 0.5, 0.2, 0.1, 1.0], [0.9, 0.0, 0.2, 0.0], [0.0, 0.0, 0.5, 0.0])

    n_iters = 1000
    m_lats, p_lats, r_lats, total_lats = [], [], [], []
    for _ in range(n_iters):
        t0 = time.perf_counter_ns()
        m = mtad.predict_window(x)
        t1 = time.perf_counter_ns()
        f = patchtst.predict(x)
        t2 = time.perf_counter_ns()
        drv = m["primary_driver"]
        d_idx = FEATURE_NAMES.index(drv) if drv in FEATURE_NAMES else 10
        risk.score(
            [1, 1, 1, 0],
            d_idx,
            [m["score"], float(m["is_anomaly"])],
            [1.0 / max(f["ttf_minutes"], 1.0), float(x[-1, 0]) / 25.0, float(x[-1, 1]) / 50.0, float(x[-1, 2]) / 10.0, 1.0],
            [float(x[-1, 4]) / 1500.0, 0.0, float(x[-1, 5]) / 7.5, 0.0],
            [0.0, 0.0, 0.5, 0.0],
            ttf_minutes=f["ttf_minutes"],
            limiting_gas=f["limiting_gas"],
            forecast_status=f["forecast_status"],
        )
        t3 = time.perf_counter_ns()
        m_lats.append((t1 - t0) / 1e6)
        p_lats.append((t2 - t1) / 1e6)
        r_lats.append((t3 - t2) / 1e6)
        total_lats.append((t3 - t0) / 1e6)

    def _stats(arr):
        return {
            "p50_ms": round(float(np.percentile(arr, 50)), 3),
            "p95_ms": round(float(np.percentile(arr, 95)), 3),
            "p99_ms": round(float(np.percentile(arr, 99)), 3),
            "mean_ms": round(float(np.mean(arr)), 3),
        }

    results = {
        "iterations": n_iters,
        "onnxruntime_version": ort.__version__,
        "provider": mtad.provider,
        "mtad_gat": _stats(m_lats),
        "patchtst": _stats(p_lats),
        "cross_attn": _stats(r_lats),
        "combined": _stats(total_lats),
    }
    out_dir = ROOT_DIR / "artifacts" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "phase4_phase5_benchmark.json").write_text(json.dumps(results, indent=2))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
