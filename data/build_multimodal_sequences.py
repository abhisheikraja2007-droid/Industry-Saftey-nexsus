from __future__ import annotations
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.feature_config import (
    EQUIPMENT_STATUS_MAP,
    FAULT_TYPE_MAP,
    FEATURE_NAMES,
    FEATURE_UNITS,
    FEATURE_VERSION,
    FORECAST_HORIZONS_MINUTES,
    NUM_FEATURES,
    PERMIT_TYPE_MAP,
    SEQ_LEN,
    TICK_SECONDS,
    TTF_HORIZON_MINUTES,
)

RAW_AI4I_PATH = ROOT_DIR / "data" / "raw" / "ai4i2020.csv"
PROCESSED_DIR = ROOT_DIR / "data" / "processed"

SEED = 42
TOTAL_SEQUENCES = 12000
HORIZON_TICKS_LIST = [int((m * 60) / TICK_SECONDS) for m in FORECAST_HORIZONS_MINUTES]  # [10, 30, 60]
HORIZON_TICKS = HORIZON_TICKS_LIST[1]  # 15m = 30 ticks
MAX_HORIZON_TICKS = max(HORIZON_TICKS_LIST)  # 60 ticks
EPISODE_LEN = SEQ_LEN + 1 + MAX_HORIZON_TICKS


def load_ai4i_distributions() -> Dict[str, object]:
    if not RAW_AI4I_PATH.exists():
        return {
            "source": "fallback_simulation",
            "temp_mean_c": 35.4,
            "temp_std_c": 2.0,
            "rpm_mean": 1538.0,
            "rpm_std": 179.0,
        }
    df = pd.read_csv(RAW_AI4I_PATH)
    process_temp_c = df["Process temperature [K]"].to_numpy(dtype=np.float64) - 273.15
    rpm = df["Rotational speed [rpm]"].to_numpy(dtype=np.float64)
    return {
        "source": "ai4i2020.csv",
        "rows": int(len(df)),
        "temp_mean_c": float(np.mean(process_temp_c)),
        "temp_std_c": float(np.std(process_temp_c)),
        "rpm_mean": float(np.mean(rpm)),
        "rpm_std": float(np.std(rpm)),
    }


def simulate_episode(
    rng: np.random.Generator,
    fault_type: str,
    ai4i_stats: Dict[str, object],
    start_ts: datetime,
) -> Tuple[np.ndarray, np.ndarray, int, int, Dict[str, int]]:
    t = np.arange(EPISODE_LEN, dtype=np.float32)
    timestamps = [start_ts + timedelta(seconds=int(i * TICK_SECONDS)) for i in range(EPISODE_LEN)]
    hours = np.array([ts.hour + ts.minute / 60.0 for ts in timestamps], dtype=np.float32)
    weekdays = np.array([ts.weekday() for ts in timestamps], dtype=np.float32)

    diurnal = np.sin(2.0 * np.pi * hours / 24.0)
    ch4 = np.clip(4.5 + 0.8 * diurnal + rng.normal(0.0, 0.35, EPISODE_LEN), 0.1, 100.0)
    co = np.clip(8.0 + 1.5 * diurnal + rng.normal(0.0, 0.8, EPISODE_LEN), 0.1, 1000.0)
    h2s = np.clip(0.8 + 0.15 * diurnal + rng.normal(0.0, 0.12, EPISODE_LEN), 0.0, 500.0)
    temp = np.clip(
        float(ai4i_stats["temp_mean_c"]) + 1.5 * diurnal + rng.normal(0.0, 0.6, EPISODE_LEN),
        -20.0,
        200.0,
    )
    fan_rpm = np.clip(
        float(ai4i_stats["rpm_mean"]) + rng.normal(0.0, 35.0, EPISODE_LEN),
        0.0,
        5000.0,
    )
    vibration = np.clip(1.8 + 0.2 * np.abs(diurnal) + rng.normal(0.0, 0.15, EPISODE_LEN), 0.05, 50.0)

    permit_type = int(rng.choice(list(PERMIT_TYPE_MAP.values()), p=[0.6, 0.2, 0.1, 0.1]))
    equip_status = EQUIPMENT_STATUS_MAP["normal"]
    shift_hours = int(rng.integers(1, 9))
    ppe_violations = 0
    hazard_label = 0

    onset = int(rng.integers(8, 18))

    if fault_type == "exhaust_fan_stall":
        hazard_label = 1
        equip_status = EQUIPMENT_STATUS_MAP["degraded"]
        for i in range(onset, EPISODE_LEN):
            dt = i - onset + 1
            fan_rpm[i] = max(120.0, fan_rpm[i] * np.exp(-0.22 * dt) + rng.normal(0.0, 15.0))
            ch4[i] = min(95.0, ch4[i] + 22.0 * (1.0 - np.exp(-0.12 * dt)))
            co[i] = min(400.0, co[i] + 18.0 * (1.0 - np.exp(-0.10 * dt)))
    elif fault_type == "bearing_degradation":
        hazard_label = 1
        equip_status = EQUIPMENT_STATUS_MAP["degraded"]
        for i in range(onset, EPISODE_LEN):
            dt = i - onset + 1
            vibration[i] = min(25.0, vibration[i] + 0.45 * dt + rng.normal(0.0, 0.2))
            temp[i] = min(140.0, temp[i] + 0.85 * dt + rng.normal(0.0, 0.3))
    elif fault_type == "h2s_leak":
        hazard_label = 1
        for i in range(onset, EPISODE_LEN):
            dt = i - onset + 1
            h2s[i] = min(120.0, h2s[i] + 16.0 * (1.0 - np.exp(-0.16 * dt)) + rng.normal(0.0, 0.25))
    elif fault_type == "sensor_noise_anomaly":
        hazard_label = 1
        spike_idx = int(rng.integers(onset, SEQ_LEN))
        ch4[spike_idx : spike_idx + 2] = np.clip(ch4[spike_idx : spike_idx + 2] + 35.0, 0.0, 100.0)
        if spike_idx + 3 < EPISODE_LEN:
            co[spike_idx + 2 : spike_idx + 4] = 0.0

    d_ch4 = np.zeros(EPISODE_LEN, dtype=np.float32)
    d_co = np.zeros(EPISODE_LEN, dtype=np.float32)
    d_ch4[1:] = ch4[1:] - ch4[:-1]
    d_co[1:] = co[1:] - co[:-1]

    hour_sin = np.sin(2.0 * np.pi * hours / 24.0).astype(np.float32)
    weekday_cos = np.cos(2.0 * np.pi * weekdays / 7.0).astype(np.float32)

    features = np.stack(
        [ch4, co, h2s, temp, fan_rpm, vibration, d_ch4, d_co, hour_sin, weekday_cos],
        axis=-1,
    ).astype(np.float32)

    x_seq = features[: SEQ_LEN + 1]
    y_horizons = np.stack(
        [features[SEQ_LEN + h, :3] for h in HORIZON_TICKS_LIST],
        axis=1,
    ).astype(np.float32)  # (3 gases, 3 horizons)
    y_ttf = y_horizons[:, 1].astype(np.float32)
    context = {
        "permit_type": permit_type,
        "equipment_status": equip_status,
        "shift_hours": shift_hours,
        "ppe_violations": ppe_violations,
    }
    return x_seq, y_ttf, y_horizons, hazard_label, FAULT_TYPE_MAP[fault_type], context


def build_split(
    rng: np.random.Generator,
    n_sequences: int,
    fault_probs: Dict[str, float],
    ai4i_stats: Dict[str, object],
    base_ts: datetime,
) -> Dict[str, np.ndarray]:
    fault_names = list(fault_probs.keys())
    probs = np.array([fault_probs[k] for k in fault_names], dtype=np.float64)
    probs /= probs.sum()

    X_list: List[np.ndarray] = []
    X_next_list: List[np.ndarray] = []
    Y_ttf_list: List[np.ndarray] = []
    Y_horizons_list: List[np.ndarray] = []
    hazard_list: List[int] = []
    fault_list: List[int] = []
    permit_list: List[int] = []
    equip_list: List[int] = []
    shift_list: List[int] = []
    ppe_list: List[int] = []

    for idx in range(n_sequences):
        ftype = str(rng.choice(fault_names, p=probs))
        ep_ts = base_ts + timedelta(minutes=idx * 20)
        x_full, y_ttf, y_horizons, h_lbl, f_lbl, ctx = simulate_episode(rng, ftype, ai4i_stats, ep_ts)
        X_list.append(x_full[:SEQ_LEN])
        X_next_list.append(x_full[SEQ_LEN])
        Y_ttf_list.append(y_ttf)
        Y_horizons_list.append(y_horizons)
        hazard_list.append(h_lbl)
        fault_list.append(f_lbl)
        permit_list.append(ctx["permit_type"])
        equip_list.append(ctx["equipment_status"])
        shift_list.append(ctx["shift_hours"])
        ppe_list.append(ctx["ppe_violations"])

    return {
        "X": np.stack(X_list, axis=0).astype(np.float32),
        "X_next": np.stack(X_next_list, axis=0).astype(np.float32),
        "Y_TTF": np.stack(Y_ttf_list, axis=0).astype(np.float32),
        "Y_gas_horizons": np.stack(Y_horizons_list, axis=0).astype(np.float32),
        "hazard_labels": np.array(hazard_list, dtype=np.int64),
        "fault_type_labels": np.array(fault_list, dtype=np.int64),
        "permit_type": np.array(permit_list, dtype=np.int64),
        "equipment_status": np.array(equip_list, dtype=np.int64),
        "shift_hours": np.array(shift_list, dtype=np.int64),
        "ppe_violations": np.array(ppe_list, dtype=np.int64),
    }


def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    ai4i_stats = load_ai4i_distributions()

    n_train = int(TOTAL_SEQUENCES * 0.70)
    n_val = int(TOTAL_SEQUENCES * 0.15)
    n_test = TOTAL_SEQUENCES - n_train - n_val

    base_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
    train_data = build_split(rng, n_train, {"normal": 1.0}, ai4i_stats, base_ts)
    val_data = build_split(
        rng,
        n_val,
        {
            "normal": 0.70,
            "exhaust_fan_stall": 0.10,
            "bearing_degradation": 0.08,
            "h2s_leak": 0.07,
            "sensor_noise_anomaly": 0.05,
        },
        ai4i_stats,
        base_ts + timedelta(days=120),
    )
    test_data = build_split(
        rng,
        n_test,
        {
            "normal": 0.65,
            "exhaust_fan_stall": 0.12,
            "bearing_degradation": 0.09,
            "h2s_leak": 0.08,
            "sensor_noise_anomaly": 0.06,
        },
        ai4i_stats,
        base_ts + timedelta(days=200),
    )

    mean = train_data["X"].mean(axis=(0, 1)).astype(np.float32)
    std = np.maximum(train_data["X"].std(axis=(0, 1)), 1e-6).astype(np.float32)

    for split in (train_data, val_data, test_data):
        split["X_norm"] = ((split["X"] - mean) / std).astype(np.float32)
        split["X_next_norm"] = ((split["X_next"] - mean) / std).astype(np.float32)

    np.savez_compressed(PROCESSED_DIR / "train_sequences.npz", **train_data)
    np.savez_compressed(PROCESSED_DIR / "val_sequences.npz", **val_data)
    np.savez_compressed(PROCESSED_DIR / "test_sequences.npz", **test_data)
    np.savez_compressed(
        PROCESSED_DIR / "normalization_stats.npz",
        mean=mean,
        std=std,
        feature_names=np.array(FEATURE_NAMES),
        feature_version=np.array([FEATURE_VERSION]),
        tick_seconds=np.array([TICK_SECONDS], dtype=np.int64),
    )

    metadata = {
        "feature_version": FEATURE_VERSION,
        "seq_len": SEQ_LEN,
        "num_features": NUM_FEATURES,
        "tick_seconds": TICK_SECONDS,
        "ttf_horizon_minutes": TTF_HORIZON_MINUTES,
        "feature_names": FEATURE_NAMES,
        "feature_units": FEATURE_UNITS,
        "ai4i_stats": ai4i_stats,
        "splits": {
            "train": int(n_train),
            "val": int(n_val),
            "test": int(n_test),
        },
        "category_mappings": {
            "permit_type": PERMIT_TYPE_MAP,
            "equipment_status": EQUIPMENT_STATUS_MAP,
            "fault_type": FAULT_TYPE_MAP,
        },
    }
    (PROCESSED_DIR / "dataset_metadata.json").write_text(json.dumps(metadata, indent=2))

    print(f"Train: {train_data['X'].shape}, Val: {val_data['X'].shape}, Test: {test_data['X'].shape}")
    print(f"NaNs: {np.isnan(train_data['X']).sum()}, Infs: {np.isinf(train_data['X']).sum()}")
    print(f"Mean: {np.round(mean, 3)}")
    print(f"Std:  {np.round(std, 3)}")


if __name__ == "__main__":
    main()
