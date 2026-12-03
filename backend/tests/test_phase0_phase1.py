from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT_DIR))
sys.path.insert(0, str(ROOT_DIR / "backend"))

from ai_models.feature_config import FEATURE_NAMES, NUM_FEATURES, SEQ_LEN


def test_dataset_artifacts():
    proc = ROOT_DIR / "data" / "processed"
    train = np.load(proc / "train_sequences.npz")
    val = np.load(proc / "val_sequences.npz")
    test = np.load(proc / "test_sequences.npz")
    assert train["X"].shape == (8400, SEQ_LEN, NUM_FEATURES)
    assert val["X"].shape == (1800, SEQ_LEN, NUM_FEATURES)
    assert test["X"].shape == (1800, SEQ_LEN, NUM_FEATURES)
    assert train["X"].dtype == np.float32
    assert np.isnan(train["X"]).sum() == 0
    assert np.isinf(train["X"]).sum() == 0
    assert np.all(train["hazard_labels"] == 0)
    assert np.any(val["hazard_labels"] == 1)
    assert np.any(test["hazard_labels"] == 1)


def test_feature_buffer_cold_start_and_validation():
    from services.feature_buffer import ZoneFeatureBuffer

    async def _run():
        buf = ZoneFeatureBuffer(redis_url="redis://nonexistent:6379/0")
        await buf.clear_zone("Zone-Test")
        res = await buf.ingest_sensor_reading({"zone": "Zone-Test", "sensor_type": "gas_ch4", "value": -5.0})
        assert res["status"] == "rejected"
        await buf.ingest_sensor_reading({"zone": "Zone-Test", "sensor_type": "gas_ch4", "value": 4.5})
        arr, meta = await buf.get_window_array("Zone-Test")
        assert arr.shape == (SEQ_LEN, NUM_FEATURES)
        assert arr.dtype == np.float32
        assert meta["padded"] is True
        assert meta["actual_length"] == 1

    asyncio.run(_run())


def test_mtad_gat_onnx_and_scenarios():
    from ai_models.anomaly_detector import MTADGATDetector

    det = MTADGATDetector()
    assert det.load() is True

    test_npz = np.load(ROOT_DIR / "data" / "processed" / "test_sequences.npz")
    x_raw = test_npz["X"]
    fault_lbl = test_npz["fault_type_labels"]

    normal_idx = int(np.where(fault_lbl == 0)[0][0])
    fan_idx = int(np.where(fault_lbl == 1)[0][0])
    bearing_idx = int(np.where(fault_lbl == 2)[0][0])
    h2s_idx = int(np.where(fault_lbl == 3)[0][0])

    res_norm = det.predict_window(x_raw[normal_idx])
    res_fan = det.predict_window(x_raw[fan_idx])
    res_bearing = det.predict_window(x_raw[bearing_idx])
    res_h2s = det.predict_window(x_raw[h2s_idx])

    assert res_fan["is_anomaly"] is True
    assert res_bearing["is_anomaly"] is True
    assert res_h2s["is_anomaly"] is True
    assert res_fan["primary_driver"] in FEATURE_NAMES
    assert res_norm["inference_latency_ms"] >= 0.0

    bad_window = x_raw[normal_idx].copy()
    bad_window[0, 0] = np.nan
    with pytest.raises(ValueError):
        det.predict_window(bad_window)
