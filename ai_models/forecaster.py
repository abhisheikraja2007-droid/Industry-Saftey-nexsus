from __future__ import annotations
import logging
import os
import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

from ai_models.feature_config import (
    DEFAULT_GAS_THRESHOLDS,
    FORECAST_HORIZONS_MINUTES,
    GAS_FEATURE_NAMES,
    NUM_FEATURES,
    SEQ_LEN,
)

logger = logging.getLogger(__name__)
BEYOND_HORIZON_CAP_MINUTES = float(os.getenv("BEYOND_HORIZON_CAP_MINUTES", "120.0"))


class PatchTSTForecaster:
    def __init__(
        self,
        onnx_path: Optional[Path] = None,
        thresholds: Optional[Dict[str, float]] = None,
    ):
        base_dir = Path(__file__).resolve().parent / "saved"
        self.onnx_path = onnx_path or (base_dir / "patchtst_ttf.onnx")
        self.thresholds = thresholds or dict(DEFAULT_GAS_THRESHOLDS)
        self.session = None
        self.provider = "CPUExecutionProvider"
        self.loaded = False
        self.model_version = "patchtst_v1"

    def load(self) -> bool:
        try:
            import onnxruntime as ort
            if not self.onnx_path.exists():
                return False
            available = ort.get_available_providers()
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if "CUDAExecutionProvider" in available else ["CPUExecutionProvider"]
            self.session = ort.InferenceSession(str(self.onnx_path), providers=providers)
            self.provider = self.session.get_providers()[0]
            self.loaded = True
            logger.info("PatchTSTForecaster loaded (%s)", self.provider)
            return True
        except Exception as exc:
            logger.warning("Failed to load PatchTSTForecaster: %s", exc)
            self.loaded = False
            return False

    def _compute_ttf_from_p90(
        self,
        c_curr: np.ndarray,
        p90_horizons: np.ndarray,
    ) -> Tuple[float, str, str]:
        best_ttf = BEYOND_HORIZON_CAP_MINUTES
        limiting_gas = "none"
        status = "beyond_forecast_horizon"

        for g_idx, g_name in enumerate(GAS_FEATURE_NAMES):
            thresh = float(self.thresholds.get(g_name, 100.0))
            c0 = float(c_curr[g_idx])
            if c0 >= thresh:
                return 0.0, g_name, "already_above_threshold"

            pts = [
                (0.0, c0),
                (5.0, float(p90_horizons[g_idx, 0])),
                (15.0, float(p90_horizons[g_idx, 1])),
                (30.0, float(p90_horizons[g_idx, 2])),
            ]
            for (ta, ca), (tb, cb) in zip(pts[:-1], pts[1:]):
                if cb >= thresh and cb > ca:
                    t_cross = ta + ((thresh - ca) / (cb - ca)) * (tb - ta)
                    if t_cross < best_ttf:
                        best_ttf = float(t_cross)
                        limiting_gas = g_name
                        if tb <= 5.0:
                            status = "crossing_within_5m"
                        elif tb <= 15.0:
                            status = "crossing_within_15m"
                        else:
                            status = "crossing_within_30m"
                    break

        return round(best_ttf, 2), limiting_gas, status

    def predict(self, window: np.ndarray) -> Dict[str, Any]:
        arr = np.asarray(window, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr[np.newaxis, :, :]
        if arr.shape != (1, SEQ_LEN, NUM_FEATURES) or not np.all(np.isfinite(arr)):
            return {
                "ttf_minutes": BEYOND_HORIZON_CAP_MINUTES,
                "limiting_gas": "none",
                "pred_15m_p50": {},
                "pred_15m_p90": {},
                "horizons": {},
                "forecast_status": "insufficient_data",
                "uncertainty_interval": {},
                "model_version": self.model_version,
                "inference_latency_ms": 0.0,
            }

        c_curr = arr[0, -1, :3]
        if self.loaded and self.session is not None:
            t0 = time.perf_counter()
            q_out = self.session.run(None, {"input": arr})[0][0]  # (3, 3, 3)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            ttf, lim_gas, status = self._compute_ttf_from_p90(c_curr, q_out[:, :, 2])
            horizons: Dict[str, Dict[str, Dict[str, float]]] = {}
            for h_idx, h_min in enumerate(FORECAST_HORIZONS_MINUTES):
                h_key = f"T+{h_min}m"
                horizons[h_key] = {}
                for g_idx, g_name in enumerate(GAS_FEATURE_NAMES):
                    horizons[h_key][g_name] = {
                        "p10": round(float(q_out[g_idx, h_idx, 0]), 3),
                        "p50": round(float(q_out[g_idx, h_idx, 1]), 3),
                        "p90": round(float(q_out[g_idx, h_idx, 2]), 3),
                    }
            return {
                "ttf_minutes": ttf,
                "limiting_gas": lim_gas,
                "pred_15m_p50": {g: horizons["T+15m"][g]["p50"] for g in GAS_FEATURE_NAMES},
                "pred_15m_p90": {g: horizons["T+15m"][g]["p90"] for g in GAS_FEATURE_NAMES},
                "horizons": horizons,
                "forecast_quantiles": q_out,
                "forecast_status": status,
                "uncertainty_interval": {
                    g: round(horizons["T+15m"][g]["p90"] - horizons["T+15m"][g]["p10"], 3)
                    for g in GAS_FEATURE_NAMES
                },
                "model_version": self.model_version,
                "inference_latency_ms": round(latency_ms, 3),
            }

        # Analytical fallback
        best_ttf = BEYOND_HORIZON_CAP_MINUTES
        lim_gas = "none"
        for g_idx, g_name in enumerate(GAS_FEATURE_NAMES):
            thresh = float(self.thresholds.get(g_name, 100.0))
            if c_curr[g_idx] >= thresh:
                return {
                    "ttf_minutes": 0.0,
                    "limiting_gas": g_name,
                    "pred_15m_p50": {},
                    "pred_15m_p90": {},
                    "horizons": {},
                    "forecast_status": "already_above_threshold",
                    "uncertainty_interval": {},
                    "model_version": "analytical_fallback",
                    "inference_latency_ms": 0.0,
                }
            slope = float(arr[0, -1, g_idx] - arr[0, -6, g_idx]) / 2.5
            if slope > 1e-4:
                est = (thresh - float(c_curr[g_idx])) / slope
                if est < best_ttf:
                    best_ttf = est
                    lim_gas = g_name
        return {
            "ttf_minutes": round(best_ttf, 2),
            "limiting_gas": lim_gas,
            "pred_15m_p50": {},
            "pred_15m_p90": {},
            "horizons": {},
            "forecast_status": "analytical_fallback",
            "uncertainty_interval": {},
            "model_version": "analytical_fallback",
            "inference_latency_ms": 0.0,
        }


_forecaster: Optional[PatchTSTForecaster] = None


def get_forecaster() -> PatchTSTForecaster:
    global _forecaster
    if _forecaster is None:
        _forecaster = PatchTSTForecaster()
        _forecaster.load()
    return _forecaster
