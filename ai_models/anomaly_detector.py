"""
Isolation Forest anomaly detector for sensor data.
Trained on historical sensor readings at startup.
"""
from __future__ import annotations
import os
import pickle
import logging
import numpy as np
import pandas as pd
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Tuple

from sklearn.ensemble import IsolationForest
from sklearn.preprocessing import StandardScaler

logger = logging.getLogger(__name__)

MODEL_PATH  = Path("/app/ai_models/saved/isolation_forest.pkl")
SCALER_PATH = Path("/app/ai_models/saved/scaler.pkl")

# Fallback local paths for development
if not MODEL_PATH.parent.exists():
    MODEL_PATH  = Path("ai_models/saved/isolation_forest.pkl")
    SCALER_PATH = Path("ai_models/saved/scaler.pkl")


class AnomalyDetector:
    """Isolation Forest anomaly detector for multi-variate sensor streams."""

    FEATURES = ["gas_ch4", "gas_co", "gas_h2s", "temperature", "hour", "weekday"]

    def __init__(self, contamination: float = 0.05):
        self.contamination = contamination
        self.model:  IsolationForest = None
        self.scaler: StandardScaler  = None
        self.trained = False

    # ─── Training ────────────────────────────────────────────

    def train(self, df: pd.DataFrame) -> None:
        """
        Train on historical sensor DataFrame.
        Expected columns: timestamp, zone, sensor_type, value
        """
        logger.info("Training Isolation Forest anomaly detector …")

        # Pivot to wide format
        wide = df.pivot_table(
            index   = ["timestamp", "zone"],
            columns = "sensor_type",
            values  = "value",
            aggfunc = "mean",
        ).reset_index()

        # Ensure expected columns
        for col in ["gas_ch4", "gas_co", "gas_h2s", "temp"]:
            if col not in wide.columns:
                wide[col] = 0.0

        wide.rename(columns={"temp": "temperature"}, inplace=True)
        wide["hour"]    = pd.to_datetime(wide["timestamp"]).dt.hour
        wide["weekday"] = pd.to_datetime(wide["timestamp"]).dt.weekday

        X = wide[self.FEATURES].fillna(0).values

        self.scaler = StandardScaler()
        X_scaled    = self.scaler.fit_transform(X)

        self.model = IsolationForest(
            n_estimators  = 100,
            contamination = self.contamination,
            random_state  = 42,
            n_jobs        = -1,
        )
        self.model.fit(X_scaled)
        self.trained = True

        # Persist
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(MODEL_PATH,  "wb") as f:
            pickle.dump(self.model,  f)
        with open(SCALER_PATH, "wb") as f:
            pickle.dump(self.scaler, f)

        logger.info(f"Isolation Forest trained on {len(X)} samples — saved to {MODEL_PATH}")

    def load(self) -> bool:
        """Load persisted model. Returns True if successful."""
        try:
            with open(MODEL_PATH,  "rb") as f:
                self.model  = pickle.load(f)
            with open(SCALER_PATH, "rb") as f:
                self.scaler = pickle.load(f)
            self.trained = True
            logger.info("Anomaly detector loaded from disk.")
            return True
        except FileNotFoundError:
            logger.warning("No saved anomaly model found — will train from scratch.")
            return False

    # ─── Inference ───────────────────────────────────────────

    def predict(
        self,
        gas_ch4: float,
        gas_co:  float,
        gas_h2s: float,
        temperature: float,
        ts: datetime = None,
    ) -> Tuple[bool, float]:
        """
        Returns (is_anomaly: bool, anomaly_score: float 0-1).
        Higher score = more anomalous.
        """
        if not self.trained:
            # Return not anomalous if not trained
            return False, 0.0

        ts = ts or datetime.utcnow()
        X  = np.array([[
            gas_ch4, gas_co, gas_h2s, temperature, ts.hour, ts.weekday()
        ]])
        X_scaled = self.scaler.transform(X)

        # IsolationForest: -1 = anomaly, +1 = normal
        prediction = self.model.predict(X_scaled)[0]
        raw_score  = self.model.decision_function(X_scaled)[0]  # more negative = more anomalous

        # Normalise to 0–1 (higher = more anomalous)
        score = float(np.clip((-raw_score + 0.5) / 1.0, 0.0, 1.0))
        is_anomaly = prediction == -1

        return is_anomaly, round(score, 3)


class MTADGATDetector:
    """ONNX Runtime MTAD-GAT anomaly detector with POT calibration and physical attribution."""

    def __init__(
        self,
        onnx_path: Optional[Path] = None,
        stats_path: Optional[Path] = None,
    ):
        base_dir = Path(__file__).resolve().parent / "saved"
        self.onnx_path = onnx_path or (base_dir / "mtad_gat.onnx")
        self.stats_path = stats_path or (base_dir / "mtad_stats.npz")
        self.session = None
        self.provider = "CPUExecutionProvider"
        self.trained = False
        self.mean: Optional[np.ndarray] = None
        self.std: Optional[np.ndarray] = None
        self.threshold: float = 1.0
        self.gamma: float = 0.5
        self.model_version: str = "mtad_gat_v1"

    def load(self) -> bool:
        try:
            import onnxruntime as ort
            if not self.onnx_path.exists() or not self.stats_path.exists():
                return False
            available = ort.get_available_providers()
            providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if "CUDAExecutionProvider" in available else ["CPUExecutionProvider"]
            self.session = ort.InferenceSession(str(self.onnx_path), providers=providers)
            self.provider = self.session.get_providers()[0]
            stats = np.load(self.stats_path)
            self.mean = stats["mean"].astype(np.float32)
            self.std = np.maximum(stats["std"].astype(np.float32), 1e-6)
            self.threshold = float(stats["threshold"][0])
            self.gamma = float(stats["gamma"][0]) if "gamma" in stats else 0.5
            self.trained = True
            logger.info("MTADGATDetector loaded (%s) | threshold=%.4f", self.provider, self.threshold)
            return True
        except Exception as exc:
            logger.warning("Failed to load MTADGATDetector: %s", exc)
            self.trained = False
            return False

    def predict_window(self, window: np.ndarray, normalize: bool = True) -> Dict[str, Any]:
        import time
        from ai_models.feature_config import FEATURE_NAMES, NUM_FEATURES, PHYSICAL_DEPENDENCY_GRAPH, SEQ_LEN

        if not self.trained or self.session is None:
            raise RuntimeError("MTADGATDetector is not loaded")

        arr = np.asarray(window, dtype=np.float32)
        if arr.ndim == 2:
            arr = arr[np.newaxis, :, :]
        if arr.shape != (1, SEQ_LEN, NUM_FEATURES):
            raise ValueError(f"Expected shape (1, {SEQ_LEN}, {NUM_FEATURES}), got {arr.shape}")
        if not np.all(np.isfinite(arr)):
            raise ValueError("Input window contains NaN or Inf")

        x_norm = ((arr - self.mean) / self.std).astype(np.float32) if normalize else arr

        t0 = time.perf_counter()
        recon, forecast, feat_attn = self.session.run(None, {"input": x_norm})
        latency_ms = (time.perf_counter() - t0) * 1000.0

        e_f = np.abs(x_norm[0, -1, :] - forecast[0])
        e_r = np.mean(np.abs(x_norm[0] - recon[0]), axis=0)
        per_feat = e_f + self.gamma * e_r
        raw_score = float(np.mean(per_feat))

        norm_score = float(np.clip(1.0 / (1.0 + np.exp(-2.5 * (raw_score - self.threshold))), 0.0, 1.0))
        is_anomaly = raw_score > self.threshold

        feature_scores = {name: round(float(val), 4) for name, val in zip(FEATURE_NAMES, per_feat)}
        primary_idx = int(np.argmax(per_feat))
        primary_driver = FEATURE_NAMES[primary_idx]

        causal_edge = "unknown"
        attn_mat = feat_attn[0]
        for src, targets in PHYSICAL_DEPENDENCY_GRAPH.items():
            if primary_driver in targets:
                src_idx = FEATURE_NAMES.index(src)
                if per_feat[src_idx] > 0.35 * per_feat[primary_idx] or attn_mat[primary_idx, src_idx] > 0.12:
                    causal_edge = f"{src} -> {primary_driver}"
                    break

        return {
            "is_anomaly": bool(is_anomaly),
            "score": round(norm_score, 4),
            "raw_score": round(raw_score, 4),
            "threshold": round(self.threshold, 4),
            "primary_driver": primary_driver,
            "causal_edge": causal_edge,
            "feature_scores": feature_scores,
            "confidence": round(norm_score, 4),
            "model_version": self.model_version,
            "inference_latency_ms": round(latency_ms, 3),
        }


# Singleton
anomaly_detector = AnomalyDetector()
mtad_detector = MTADGATDetector()


def get_anomaly_detector():
    if not mtad_detector.trained:
        mtad_detector.load()
    if mtad_detector.trained:
        return mtad_detector
    logger.warning("Falling back to legacy IsolationForest AnomalyDetector")
    return anomaly_detector
