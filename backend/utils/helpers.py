"""
Helper utility functions for the backend.
"""
from datetime import UTC, datetime


def utc_now() -> datetime:
    """Return timezone-aware current UTC time."""
    return datetime.now(UTC)

def clamp(val: float, min_val: float, max_val: float) -> float:
    """Clamp value between min_val and max_val."""
    return max(min_val, min(val, max_val))
