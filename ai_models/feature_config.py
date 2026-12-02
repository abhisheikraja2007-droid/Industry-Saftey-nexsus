from __future__ import annotations
from typing import Dict, List, Tuple

FEATURE_VERSION = "1.0.0"
SEQ_LEN = 30
NUM_FEATURES = 10
TICK_SECONDS = 30
TTF_HORIZON_MINUTES = 15

FEATURE_NAMES: List[str] = [
    "gas_ch4",
    "gas_co",
    "gas_h2s",
    "temperature",
    "fan_rpm",
    "vibration",
    "d_ch4",
    "d_co",
    "hour_sin",
    "weekday_cos",
]

FEATURE_UNITS: Dict[str, str] = {
    "gas_ch4": "% LEL",
    "gas_co": "ppm",
    "gas_h2s": "ppm",
    "temperature": "C",
    "fan_rpm": "RPM",
    "vibration": "mm/s RMS",
    "d_ch4": "% LEL / tick",
    "d_co": "ppm / tick",
    "hour_sin": "dimensionless",
    "weekday_cos": "dimensionless",
}

FEATURE_BOUNDS: Dict[str, Tuple[float, float]] = {
    "gas_ch4": (0.0, 100.0),
    "gas_co": (0.0, 1000.0),
    "gas_h2s": (0.0, 500.0),
    "temperature": (-20.0, 200.0),
    "fan_rpm": (0.0, 5000.0),
    "vibration": (0.0, 50.0),
    "d_ch4": (-50.0, 50.0),
    "d_co": (-200.0, 200.0),
    "hour_sin": (-1.0, 1.0),
    "weekday_cos": (-1.0, 1.0),
}

PERMIT_TYPE_MAP: Dict[str, int] = {
    "general": 0,
    "hot_work": 1,
    "confined_space": 2,
    "electrical": 3,
}

EQUIPMENT_STATUS_MAP: Dict[str, int] = {
    "normal": 0,
    "maintenance": 1,
    "degraded": 2,
    "shutdown": 3,
}

FAULT_TYPE_MAP: Dict[str, int] = {
    "normal": 0,
    "exhaust_fan_stall": 1,
    "bearing_degradation": 2,
    "h2s_leak": 3,
    "sensor_noise_anomaly": 4,
}

PHYSICAL_DEPENDENCY_GRAPH: Dict[str, List[str]] = {
    "fan_rpm": ["gas_ch4", "gas_co"],
    "vibration": ["temperature"],
    "gas_ch4": ["d_ch4"],
    "gas_co": ["d_co"],
    "gas_h2s": ["gas_h2s"],
}

# Phase 2: PatchTST & TTF constants
GAS_FEATURE_INDICES: List[int] = [0, 1, 2]
GAS_FEATURE_NAMES: List[str] = ["gas_ch4", "gas_co", "gas_h2s"]
FORECAST_HORIZONS_MINUTES: List[int] = [5, 15, 30]
QUANTILE_LEVELS: List[float] = [0.1, 0.5, 0.9]
DEFAULT_GAS_THRESHOLDS: Dict[str, float] = {
    "gas_ch4": 10.0,
    "gas_co": 35.0,
    "gas_h2s": 10.0,
}

# Phase 3: Cross-Attention Risk Fusion categories
PERMIT_CATEGORIES: Dict[str, int] = {"NONE": 0, "HOT_WORK": 1, "CONFINED_SPACE": 2, "ELECTRICAL": 3}
EQUIP_CATEGORIES: Dict[str, int] = {"NORMAL": 0, "DEGRADED": 1, "FAULT": 2, "OFFLINE": 3}
SHIFT_FATIGUE_CATEGORIES: Dict[str, int] = {"0_4H": 0, "4_8H": 1, "GT_8H": 2}
PPE_CATEGORIES: Dict[str, int] = {"COMPLIANT": 0, "MINOR": 1, "CRITICAL_ZONE_VIOLATION": 2}
RISK_BANDS: List[Tuple[int, int, str, str]] = [
    (0, 24, "SAFE", "#22c55e"),
    (25, 49, "WARNING", "#eab308"),
    (50, 79, "HIGH", "#f97316"),
    (80, 100, "CRITICAL", "#ef4444"),
]
