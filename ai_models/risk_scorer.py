"""
Composite risk scorer.
Combines: rule engine score + anomaly detector + YOLO vision score.
"""
from __future__ import annotations
from typing import List, Tuple
from rule_engine.rules import RuleResult


RISK_LEVELS = {
    (0,  30): ("SAFE",     "#22c55e"),
    (31, 60): ("WARNING",  "#eab308"),
    (61, 80): ("HIGH",     "#f97316"),
    (81, 100): ("CRITICAL", "#ef4444"),
}


def score_to_level(score: int) -> Tuple[str, str]:
    """Returns (level_label, hex_color)."""
    for (lo, hi), (label, color) in RISK_LEVELS.items():
        if lo <= score <= hi:
            return label, color
    return "CRITICAL", "#ef4444"


def compute_risk_score(
    triggered_rules:   List[RuleResult],
    anomaly_score:     float = 0.0,   # 0–1, from Isolation Forest
    vision_score:      float = 0.0,   # 0–1, from YOLO PPE non-compliance
    base_score:        int   = 0,
) -> int:
    """
    Composite risk score (0–100).

    Components:
    - Rule engine:    sum of score_deltas for triggered rules (dominant)
    - Anomaly score:  0–20 contribution (scaled from Isolation Forest confidence)
    - Vision score:   0–15 contribution (scaled from YOLO non-compliance rate)
    - Base score:     carried-over score from previous tick (exponential decay)
    """
    # Rule component (capped at 80 to leave room for anomaly/vision)
    rule_score = min(80, sum(r.score_delta for r in triggered_rules if r.triggered))

    # Anomaly component: anomaly_score 0–1 → 0–20
    anomaly_contribution = int(anomaly_score * 20)

    # Vision component: vision_score 0–1 → 0–15
    vision_contribution = int(vision_score * 15)

    # Decay previous score (10% decay per tick)
    decayed_base = int(base_score * 0.9)

    # Composite
    raw = max(decayed_base, rule_score + anomaly_contribution + vision_contribution)
    return min(100, max(0, raw))


def zone_risk_breakdown(
    zone_states: dict,  # zone -> SystemState
    anomaly_scores: dict = None,  # zone -> float
) -> dict:
    """Compute per-zone risk scores for heatmap."""
    from rule_engine.rules import evaluate_rules
    anomaly_scores = anomaly_scores or {}
    breakdown = {}
    for zone, state in zone_states.items():
        rules     = evaluate_rules(state)
        triggered = [r for r in rules if r.triggered]
        score     = compute_risk_score(
            triggered_rules = triggered,
            anomaly_score   = anomaly_scores.get(zone, 0.0),
        )
        level, color = score_to_level(score)
        breakdown[zone] = {
            "risk_score":     score,
            "risk_level":     level,
            "color":          color,
            "triggered_rules": [r.rule_code for r in triggered],
        }
    return breakdown


class CrossAttnRiskScorer:
    """ONNX Runtime Cross-Attention Multimodal Risk Scorer with deterministic safety overrides."""

    QUERY_NAMES = ["permit_type", "equipment_status", "shift_fatigue", "ppe_violation"]
    TELEMETRY_NAMES = ["anomaly_intelligence", "gas_forecast_intelligence", "equipment_ventilation", "safety_rules"]

    def __init__(self, onnx_path=None):
        from pathlib import Path
        base_dir = Path(__file__).resolve().parent / "saved"
        self.onnx_path = onnx_path or (base_dir / "risk_fusion.onnx")
        self.session = None
        self.provider = "CPUExecutionProvider"
        self.loaded = False
        self.model_version = "cross_attn_risk_v1"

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
            return True
        except Exception:
            self.loaded = False
            return False

    def score(
        self,
        ctx_cats,
        driver_idx: int,
        anom_feats,
        gas_feats,
        equip_feats,
        rule_feats,
        ttf_minutes: float = 120.0,
        limiting_gas: str = "none",
        forecast_status: str = "beyond_forecast_horizon",
        triggered_rules: list = None,
    ) -> dict:
        import time
        import numpy as np
        triggered_rules = triggered_rules or []

        if not self.loaded or self.session is None:
            fallback_score = compute_risk_score(triggered_rules, anomaly_score=float(anom_feats[0]))
            lvl, _ = score_to_level(fallback_score)
            return {
                "risk_score": fallback_score,
                "risk_level": lvl,
                "risk_probability": fallback_score / 100.0,
                "ttf_minutes": ttf_minutes,
                "limiting_gas": limiting_gas,
                "top_interaction": "fallback",
                "attention_weights": [],
                "detector_type": "legacy_fallback",
                "forecast_status": forecast_status,
                "model_version": "legacy_v1",
                "inference_latency_ms": 0.0,
            }

        inputs = {
            "ctx_cats": np.asarray([ctx_cats], dtype=np.int64),
            "driver_idx": np.asarray([driver_idx], dtype=np.int64),
            "anom_feats": np.asarray([anom_feats], dtype=np.float32),
            "gas_feats": np.asarray([gas_feats], dtype=np.float32),
            "equip_feats": np.asarray([equip_feats], dtype=np.float32),
            "rule_feats": np.asarray([rule_feats], dtype=np.float32),
        }
        t0 = time.perf_counter()
        prob_arr, attn_arr = self.session.run(None, inputs)
        latency_ms = (time.perf_counter() - t0) * 1000.0

        prob = float(prob_arr[0, 0])
        score = int(round(prob * 100))

        # Deterministic safety override: never let low ML prob suppress critical rules
        override_reason = None
        if any(getattr(r, "severity", "") == "CRITICAL" for r in triggered_rules):
            score = max(score, 85)
            override_reason = "critical_safety_rule_triggered"
        elif ttf_minutes == 0.0 and limiting_gas != "none":
            score = max(score, 80)
            override_reason = f"{limiting_gas}_above_threshold"

        level, _ = score_to_level(score)
        attn = attn_arr[0]
        q_idx, t_idx = np.unravel_index(np.argmax(attn), attn.shape)
        top_interaction = f"{self.QUERY_NAMES[q_idx]} x {self.TELEMETRY_NAMES[t_idx]}"

        return {
            "risk_score": score,
            "risk_level": level,
            "risk_probability": round(prob, 4),
            "ttf_minutes": ttf_minutes,
            "limiting_gas": limiting_gas,
            "top_interaction": top_interaction,
            "attention_weights": attn.tolist(),
            "safety_override": override_reason,
            "detector_type": "cross_attn_onnx",
            "forecast_status": forecast_status,
            "model_version": self.model_version,
            "inference_latency_ms": round(latency_ms, 3),
        }
