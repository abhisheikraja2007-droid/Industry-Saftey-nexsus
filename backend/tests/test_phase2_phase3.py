from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.forecaster import PatchTSTForecaster
from ai_models.risk_scorer import CrossAttnRiskScorer
from ai_models.train_risk_fusion import fine_tune_from_feedback


def test_patchtst_forecaster_and_ttf_scenarios():
    f = PatchTSTForecaster()
    assert f.load() is True

    test_npz = np.load(ROOT_DIR / "data" / "processed" / "test_sequences.npz")
    x_raw = test_npz["X"]
    fault_lbl = test_npz["fault_type_labels"]

    normal_idx = int(np.where(fault_lbl == 0)[0][0])
    res_norm = f.predict(x_raw[normal_idx])
    assert res_norm["forecast_quantiles"].shape == (3, 3, 3)
    assert res_norm["forecast_status"] == "beyond_forecast_horizon"

    # Already unsafe CH4 >= 10.0
    unsafe_w = x_raw[normal_idx].copy()
    unsafe_w[-1, 0] = 12.5
    res_unsafe = f.predict(unsafe_w)
    assert res_unsafe["ttf_minutes"] == 0.0
    assert res_unsafe["limiting_gas"] == "gas_ch4"
    assert res_unsafe["forecast_status"] == "already_above_threshold"

    # Analytical fallback
    f_fb = PatchTSTForecaster(onnx_path=Path("nonexistent.onnx"))
    assert f_fb.load() is False
    res_fb = f_fb.predict(x_raw[normal_idx])
    assert res_fb["forecast_status"] == "analytical_fallback"


def test_cross_attn_risk_scorer_and_hitl():
    scorer = CrossAttnRiskScorer()
    assert scorer.load() is True

    # Compound critical methane event: HOT_WORK(1), DEGRADED(1), 4_8H(1), COMPLIANT(0)
    res_crit = scorer.score(
        ctx_cats=[1, 1, 1, 0],
        driver_idx=0,
        anom_feats=[0.92, 1.0],
        gas_feats=[0.25, 0.8, 0.2, 0.1, 1.0],
        equip_feats=[0.3, 1.0, 0.5, 1.0],
        rule_feats=[1.0, 1.0, 1.2, 0.0],
        ttf_minutes=4.0,
        limiting_gas="gas_ch4",
        forecast_status="crossing_within_5m",
    )
    assert 0 <= res_crit["risk_score"] <= 100
    assert res_crit["risk_score"] >= 80
    assert res_crit["risk_level"] == "CRITICAL"
    assert " x " in res_crit["top_interaction"]

    # Benign hot work
    res_benign = scorer.score(
        ctx_cats=[1, 0, 0, 0],
        driver_idx=0,
        anom_feats=[0.05, 0.0],
        gas_feats=[1.0 / 120.0, 0.15, 0.1, 0.05, 0.0],
        equip_feats=[1.0, 0.0, 0.2, 0.0],
        rule_feats=[0.0, 0.0, 0.2, 0.0],
    )
    assert res_benign["risk_score"] < res_crit["risk_score"]

    # HITL safeguards
    assert fine_tune_from_feedback([{"false_positive": True}] * 10)["status"] == "skipped"
    assert fine_tune_from_feedback([{"false_positive": True}] * 50)["status"] == "skipped"
    valid_fb = [{"false_positive": True}] * 25 + [{"false_positive": False}] * 25
    assert fine_tune_from_feedback(valid_fb)["status"] == "ready_for_head_finetune"
