from __future__ import annotations
import json
import logging
import math
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import redis.asyncio as aioredis

from ai_models.feature_config import FEATURE_BOUNDS, FEATURE_NAMES, NUM_FEATURES, SEQ_LEN

logger = logging.getLogger(__name__)

REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
WINDOW_TTL_SECONDS = int(os.getenv("WINDOW_TTL_SECONDS", "3600"))
MAX_ALIGNMENT_DELAY_SECONDS = float(os.getenv("MAX_ALIGNMENT_DELAY_SECONDS", "60.0"))
STALE_THRESHOLD_SECONDS = float(os.getenv("STALE_THRESHOLD_SECONDS", "120.0"))

_PUSH_LUA_SCRIPT = """
redis.call('RPUSH', KEYS[1], ARGV[1])
redis.call('LTRIM', KEYS[1], -tonumber(ARGV[2]), -1)
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
return redis.call('LLEN', KEYS[1])
"""


@dataclass
class ZoneSnapshotState:
    sensors: Dict[str, float] = field(default_factory=dict)
    sensor_ts: Dict[str, float] = field(default_factory=dict)
    equipment: Dict[str, float] = field(default_factory=dict)
    equipment_ts: Dict[str, float] = field(default_factory=dict)
    prev_ch4: Optional[float] = None
    prev_co: Optional[float] = None
    last_push_ts: float = 0.0
    last_payload_hash: Optional[str] = None


class ZoneFeatureBuffer:
    def __init__(self, redis_url: Optional[str] = None, max_len: int = SEQ_LEN):
        self.redis_url = redis_url or REDIS_URL
        self.max_len = max_len
        self._redis: Optional[aioredis.Redis] = None
        self._zone_state: Dict[str, ZoneSnapshotState] = {}
        self._local_fallback: Dict[str, List[List[float]]] = {}

    async def _get_redis(self) -> Optional[aioredis.Redis]:
        if self._redis is None:
            try:
                self._redis = aioredis.from_url(
                    self.redis_url,
                    encoding="utf-8",
                    decode_responses=True,
                    socket_connect_timeout=1.5,
                    socket_timeout=1.5,
                )
            except Exception as exc:
                logger.warning("Redis client init failed: %s", exc)
                return None
        return self._redis

    @staticmethod
    def _window_key(zone: str) -> str:
        return f"safety:window:{zone}"

    @staticmethod
    def _parse_ts(ts_val: Any) -> float:
        if isinstance(ts_val, (int, float)):
            return float(ts_val)
        if isinstance(ts_val, str) and ts_val:
            try:
                return datetime.fromisoformat(ts_val.replace("Z", "+00:00")).timestamp()
            except ValueError:
                pass
        return time.time()

    @staticmethod
    def _validate_value(name: str, value: float) -> Optional[float]:
        if not math.isfinite(value):
            return None
        lo, hi = FEATURE_BOUNDS.get(name, (-1e9, 1e9))
        if value < lo or value > hi:
            return None
        return float(value)

    async def ingest_sensor_reading(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        zone = str(payload.get("zone", "unknown"))
        sensor_type = str(payload.get("sensor_type", ""))
        if sensor_type == "temp":
            sensor_type = "temperature"
        try:
            raw_val = float(payload.get("value", float("nan")))
        except (TypeError, ValueError):
            return {"status": "rejected", "reason": "non_numeric_value"}

        val = self._validate_value(sensor_type, raw_val)
        if val is None:
            return {"status": "rejected", "reason": f"invalid_value:{sensor_type}"}

        ts = self._parse_ts(payload.get("timestamp"))
        state = self._zone_state.setdefault(zone, ZoneSnapshotState())
        prev_ts = state.sensor_ts.get(sensor_type, 0.0)
        if ts < prev_ts:
            return {"status": "ignored", "reason": "out_of_order"}

        state.sensors[sensor_type] = val
        state.sensor_ts[sensor_type] = ts
        snapshot, meta = self.build_snapshot(zone, ts)
        if snapshot is not None:
            await self.push_snapshot(zone, snapshot)
        return {"status": "ok", "zone": zone, "meta": meta}

    async def ingest_equipment_status(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        zone = str(payload.get("zone", "unknown"))
        ts = self._parse_ts(payload.get("timestamp"))
        state = self._zone_state.setdefault(zone, ZoneSnapshotState())

        for key, target in (("rpm", "fan_rpm"), ("fan_rpm", "fan_rpm"), ("vibration", "vibration"), ("temperature", "temperature")):
            if key in payload and payload[key] is not None:
                try:
                    val = self._validate_value(target, float(payload[key]))
                    if val is not None:
                        state.equipment[target] = val
                        state.equipment_ts[target] = ts
                except (TypeError, ValueError):
                    continue
        return {"status": "ok", "zone": zone}

    def build_snapshot(self, zone: str, ts: Optional[float] = None) -> Tuple[Optional[List[float]], Dict[str, Any]]:
        now_ts = ts or time.time()
        state = self._zone_state.setdefault(zone, ZoneSnapshotState())

        missing: List[str] = []
        stale: List[str] = []

        def _get(name: str, default: float) -> float:
            if name in state.sensors:
                age = now_ts - state.sensor_ts.get(name, now_ts)
                if age > STALE_THRESHOLD_SECONDS:
                    stale.append(name)
                return state.sensors[name]
            if name in state.equipment:
                age = now_ts - state.equipment_ts.get(name, now_ts)
                if age > MAX_ALIGNMENT_DELAY_SECONDS:
                    stale.append(name)
                return state.equipment[name]
            missing.append(name)
            return default

        ch4 = _get("gas_ch4", 0.0)
        co = _get("gas_co", 0.0)
        h2s = _get("gas_h2s", 0.0)
        temp = _get("temperature", 25.0)
        fan_rpm = _get("fan_rpm", 1500.0)
        vibration = _get("vibration", 1.8)

        d_ch4 = 0.0 if state.prev_ch4 is None else ch4 - state.prev_ch4
        d_co = 0.0 if state.prev_co is None else co - state.prev_co
        state.prev_ch4 = ch4
        state.prev_co = co

        dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        hour_sin = math.sin(2.0 * math.pi * (dt.hour + dt.minute / 60.0) / 24.0)
        weekday_cos = math.cos(2.0 * math.pi * dt.weekday() / 7.0)

        vec = [
            float(ch4),
            float(co),
            float(h2s),
            float(temp),
            float(fan_rpm),
            float(vibration),
            float(d_ch4),
            float(d_co),
            float(hour_sin),
            float(weekday_cos),
        ]
        meta = {
            "missing_sensors": missing,
            "stale_sensors": stale,
            "missing_count": len(missing),
            "timestamp": now_ts,
        }
        return vec, meta

    async def push_snapshot(self, zone: str, snapshot: List[float]) -> int:
        payload = json.dumps(snapshot)
        r = await self._get_redis()
        if r is not None:
            try:
                length = await r.eval(
                    _PUSH_LUA_SCRIPT,
                    1,
                    self._window_key(zone),
                    payload,
                    self.max_len,
                    WINDOW_TTL_SECONDS,
                )
                return int(length)
            except Exception as exc:
                logger.warning("Redis push failed for %s, using local fallback: %s", zone, exc)

        buf = self._local_fallback.setdefault(zone, [])
        buf.append(snapshot)
        if len(buf) > self.max_len:
            del buf[:-self.max_len]
        return len(buf)

    async def get_window(self, zone: str) -> Tuple[List[List[float]], Dict[str, Any]]:
        rows: List[List[float]] = []
        r = await self._get_redis()
        if r is not None:
            try:
                raw_items = await r.lrange(self._window_key(zone), -self.max_len, -1)
                rows = [json.loads(item) for item in raw_items]
            except Exception as exc:
                logger.warning("Redis lrange failed for %s: %s", zone, exc)
                rows = list(self._local_fallback.get(zone, []))
        else:
            rows = list(self._local_fallback.get(zone, []))

        actual_len = len(rows)
        padded = False
        if 0 < actual_len < self.max_len:
            rows = [rows[0]] * (self.max_len - actual_len) + rows
            padded = True
        elif actual_len == 0:
            rows = [[0.0] * NUM_FEATURES for _ in range(self.max_len)]
            padded = True

        return rows, {"actual_length": actual_len, "padded": padded, "ready": actual_len >= self.max_len}

    async def get_window_array(self, zone: str) -> Tuple[np.ndarray, Dict[str, Any]]:
        rows, meta = await self.get_window(zone)
        arr = np.asarray(rows, dtype=np.float32)
        if arr.shape != (self.max_len, NUM_FEATURES):
            arr = np.zeros((self.max_len, NUM_FEATURES), dtype=np.float32)
        return arr, meta

    async def get_buffer_length(self, zone: str) -> int:
        r = await self._get_redis()
        if r is not None:
            try:
                return int(await r.llen(self._window_key(zone)))
            except Exception:
                pass
        return len(self._local_fallback.get(zone, []))

    async def is_ready(self, zone: str) -> bool:
        return (await self.get_buffer_length(zone)) >= self.max_len

    async def clear_zone(self, zone: str) -> None:
        self._zone_state.pop(zone, None)
        self._local_fallback.pop(zone, None)
        r = await self._get_redis()
        if r is not None:
            try:
                await r.delete(self._window_key(zone))
            except Exception:
                pass


_feature_buffer: Optional[ZoneFeatureBuffer] = None


def get_feature_buffer() -> ZoneFeatureBuffer:
    global _feature_buffer
    if _feature_buffer is None:
        _feature_buffer = ZoneFeatureBuffer()
    return _feature_buffer
