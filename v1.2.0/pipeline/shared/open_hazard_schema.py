"""Compatibility shim. New code imports ``open_hazard.layers`` directly.

The symbols below stay importable from this module so existing callers do not
change. Do not add layer facts here.
"""

from __future__ import annotations

from typing import Iterable, Mapping

from open_hazard.layers import LAYER_SPECS, check_frame, required_columns
from open_hazard.layers._common import (
    COMMON_COLUMNS,
    FORBIDDEN_SUBSTRINGS,
    forbidden_column_reason,
)

__all__ = [
    "COMMON_COLUMNS",
    "FORBIDDEN_SUBSTRINGS",
    "FRACTION_COLUMNS",
    "LAYER_SPECS",
    "PGA_RELATIVE_TOLERANCE",
    "assert_manifest_keys",
    "check_frame",
    "forbidden_column_reason",
    "forbidden_names",
    "gap_within_tolerance",
    "relative_gap",
    "required_columns",
    "validate_pga_order",
]

FRACTION_COLUMNS = ("sfha_fraction", "zone_ae_fraction", "zone_ve_fraction")
PGA_RELATIVE_TOLERANCE = 0.15


def validate_pga_order(los_angeles_pga: float, plains_pga: float) -> list[str]:
    """Los Angeles 10%-in-50-year PGA must exceed the Great Plains control."""
    try:
        la = float(los_angeles_pga)
        plains = float(plains_pga)
    except (TypeError, ValueError):
        return ["Los Angeles and Great Plains PGA must be finite numbers"]
    if la != la or plains != plains:
        return ["Los Angeles and Great Plains PGA must be finite numbers"]
    if not la > plains:
        return [
            f"Los Angeles PGA {la} is not greater than the Great Plains control {plains}"
        ]
    return []


def relative_gap(child_mean: float, legacy: float) -> float | None:
    """Absolute relative difference. None when the legacy value cannot anchor it."""
    try:
        child = float(child_mean)
        old = float(legacy)
    except (TypeError, ValueError):
        return None
    if child != child or old != old or old == 0:
        return None
    return abs(child - old) / abs(old)


def gap_within_tolerance(
    child_mean: float, legacy: float, tolerance: float = PGA_RELATIVE_TOLERANCE
) -> bool:
    gap = relative_gap(child_mean, legacy)
    return gap is not None and gap <= tolerance


def forbidden_names(columns: Iterable[str]) -> list[str]:
    return [name for name in columns if forbidden_column_reason(str(name))]


def assert_manifest_keys(entry: Mapping) -> list[str]:
    missing = [
        key
        for key in ("peril", "path", "rows", "resolution", "sha256", "source_vintage")
        if key not in entry or entry[key] in ("", None)
    ]
    if missing:
        return [f"manifest entry missing {missing}"]
    return []
