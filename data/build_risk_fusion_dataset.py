from __future__ import annotations
import json
import sys
from pathlib import Path
from typing import Dict

import numpy as np

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from ai_models.anomaly_detector import MTADGATDetector
from ai_models.feature_config import FEATURE_NAMES
from ai_models.forecaster import PatchTSTForecaster

PROCESSED_DIR = ROOT_DIR / "data" / "processed"


def process_split(
    split_name: str,
    npz_path: Path,
    mtad: MTADGATDetector,
    forecaster: PatchTSTForecaster,
) -> Dict[str, np.ndarray]:
    data = np.load(npz_path)
    x_raw = data["X"]
    n = len(x_raw)

    permit = np.clip(data["permit_type"], 0, 3).astype(np.int64)
    equip = np.clip(data["equipment_status"], 0, 3).astype(np.int64)
    shift_h = data["shift_hours"]
    shift_bucket = np.where(shift_h <= 4, 0, np.where(shift_h <= 8, 1, 2)).astype(np.int64)
    ppe_v = data["ppe_violations"]
    ppe_cat = np.where(ppe_v == 0, 0, np.where(ppe_v == 1, 1, 2)).astype(np.int64)
    ctx_cats = np.stack([permit, equip, shift_bucket, ppe_cat], axis=1)

    driver_idx = np.zeros(n, dtype=np.int64)
    anom_feats = np.zeros((n, 2), dtype=np.float32)
    gas_feats = np.zeros((n, 5), dtype=np.float32)
    equip_feats = np.zeros((n, 4), dtype=np.float32)
    rule_feats = np.zeros((n, 4), dtype=np.float32)

    for i in range(n):
        w = x_raw[i]
        m_res = mtad.predict_window(w)
        f_res = forecaster.predict(w)

        drv = m_res["primary_driver"]
        driver_idx[i] = FEATURE_NAMES.index(drv) if drv in FEATURE_NAMES else 10
        anom_feats[i] = [m_res["score"], float(m_res["is_anomaly"])]

        ttf = float(f_res["ttf_minutes"])
        urgency = 1.0 / max(ttf, 1.0)
        c_last = w[-1]
        gas_feats[i] = [
            urgency,
            c_last[0] / 25.0,
            c_last[1] / 50.0,
            c_last[2] / 10.0,
            float(f_res["forecast_status"] != "beyond_forecast_horizon"),
        ]
        equip_feats[i] = [
            c_last[4] / 1500.0,
            float(c_last[4] < 800.0),
            c_last[5] / 7.5,
            float(equip[i] >= 2),
        ]
        gas_prox = max(c_last[0] / 10.0, c_last[1] / 35.0, c_last[2] / 10.0)
        rule_feats[i] = [
            float(data["hazard_labels"][i]),
            float((permit[i] == 1 and c_last[0] > 8.0) or (c_last[4] < 800.0 and c_last[0] > 8.0)),
            min(gas_prox, 2.0),
            float(ppe_cat[i] == 2),
        ]

    # Compound risk label: physical hazard + operational interaction
    y_compound = (
        (data["hazard_labels"] == 1)
        | ((permit == 1) & (x_raw[:, -1, 0] > 10.0))
        | (ppe_cat == 2)
    ).astype(np.float32)

    return {
        "ctx_cats": ctx_cats,
        "driver_idx": driver_idx,
        "anom_feats": anom_feats,
        "gas_feats": gas_feats,
        "equip_feats": equip_feats,
        "rule_feats": rule_feats,
        "y": y_compound,
        "fault_type_labels": data["fault_type_labels"],
    }


def main() -> None:
    mtad = MTADGATDetector()
    assert mtad.load(), "MTADGATDetector must be trained/exported first"
    forecaster = PatchTSTForecaster()
    assert forecaster.load(), "PatchTSTForecaster must be trained/exported first"

    meta = {}
    for split in ("train", "val", "test"):
        out = process_split(split, PROCESSED_DIR / f"{split}_sequences.npz", mtad, forecaster)
        np.savez_compressed(PROCESSED_DIR / f"risk_fusion_{split}.npz", **out)
        pos_rate = float(np.mean(out["y"]))
        meta[split] = {"count": int(len(out["y"])), "positive_rate": round(pos_rate, 4)}
        print(f"Saved risk_fusion_{split}.npz | count={len(out['y'])} | pos_rate={pos_rate:.4f}")

    meta["upstream_models"] = {"mtad": mtad.model_version, "patchtst": forecaster.model_version}
    (PROCESSED_DIR / "risk_fusion_metadata.json").write_text(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
