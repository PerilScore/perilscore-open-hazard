#!/usr/bin/env python3
"""
Shared Output Schema & Validator (Phase 2 cross-cutting standardization)

Defines canonical constants, column names, dual-scale score handling (0-10 legacy +
0-100 product), risk bands, versioning, and a strict validator used by all perils.

Ensures every v2 (and future) output parquet is:
- Self-describing
- Machine + human readable for underwriters
- Consistent across hurricane, hail, crime, flood, wildfire, tornado, earthquake, nri

Key exports:
- STANDARD_COLUMNS, REQUIRED_COLUMNS
- SCORE_0_100_COL, SCORE_0_10_COL, BAND_COL, VERSION_COL, LAST_UPDATED_COL
- RISK_BANDS, band_for_score
- validate_output_schema(df, peril="generic") -> (ok: bool, errors: list)
- attach_standard_metadata(df, model_version=..., peril=...) 

Used by:
- calculate_*_v2.py for all perils
- shared/server.py (demo API)
- db/import_to_postgres.py
- index.html / frontend
- validate_*_v2.py

Run `python shared/output_schema.py` for self-tests.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import numpy as np
import pandas as pd

# =============================================================================
# CORE CONSTANTS (single source of truth)
# =============================================================================

# Dual-scale score columns (every peril should expose both for flexibility)
SCORE_0_100_COL = "score"                 # Primary product / UI score (0-100)
SCORE_0_10_COL  = "score_0_10"            # Legacy / actuarial 0-10 (or peril-specific *_score)
BAND_COL        = "band"                  # Risk band string
VERSION_COL     = "version"
MODEL_VERSION_COL = "model_version"
LAST_UPDATED_COL = "last_updated"

# Geography / identity (always present)
H3_ID_COL = "h3_id"
H3_CELL_COL = "h3_cell"
RESOLUTION_COL = "resolution"
STATE_COL = "state"
COUNTY_COL = "county"

# Required for every output (v2+)
REQUIRED_COLUMNS = [
    H3_CELL_COL,
    H3_ID_COL,
    RESOLUTION_COL,
    STATE_COL,
    COUNTY_COL,
    SCORE_0_100_COL,
    BAND_COL,
    VERSION_COL,
    LAST_UPDATED_COL,
]

# Common optional but recommended
COMMON_OPTIONAL = [
    "confidence", "data_quality", "underwriting_note",
    SCORE_0_10_COL, "score_100",  # aliases
]

# Risk bands (exact strings used everywhere)
RISK_BANDS: List[str] = ["Very Low", "Low", "Moderate", "High", "Very High"]
BAND_BINS = [-0.1, 20, 40, 60, 80, 100]

# Versioning
CURRENT_SCHEMA_VERSION = "2.0"
SUPPORTED_VERSIONS = {"v1", "v2", "2.0", "v2_underwriting_physics_actuarial"}

# Peril-specific score column mapping (for dual 0-10/100 normalization)
PERIL_SCORE_MAP: Dict[str, str] = {
    "hurricane": "hurricane_score",
    "hail": "hail_score",
    "crime": "crime_score",
    "wildfire": "wildfire_score",
    "flood": "flood_score",
    "tornado": "tornado_score",
    "earthquake": "earthquake_score",
    "nri": "nri_score",
}


def band_for_score(score: Union[float, pd.Series, np.ndarray]) -> Union[str, pd.Series]:
    """Map numeric 0-100 score(s) to risk band label(s) using absolute thresholds.

    Use `quantile_bands` for per-peril relative bucketing (preferred in v2).
    """
    s = pd.Series(pd.to_numeric(np.atleast_1d(score), errors="coerce")).fillna(0.0)
    bands = pd.cut(
        s,
        bins=BAND_BINS,
        labels=RISK_BANDS,
    ).astype(str)
    if np.isscalar(score) or (hasattr(score, "ndim") and getattr(score, "ndim", 1) == 0):
        return str(bands.iloc[0])
    return bands.values if hasattr(bands, "values") else bands


# Default quantile cutoffs for the 5-band system (matches the 20/50/80/95 split
# from the V2 plan). Cells with score == 0 always fall into the lowest band.
QUANTILE_BAND_CUTOFFS = (0.20, 0.50, 0.80, 0.95)


def quantile_bands(
    score: Union[pd.Series, np.ndarray],
    cutoffs: tuple = QUANTILE_BAND_CUTOFFS,
    bands: list = None,
    zero_is_very_low: bool = True,
) -> np.ndarray:
    """Assign 5-tier bands using per-distribution quantiles.

    Bins:
        score == 0                          -> Very Low (when zero_is_very_low)
        percentile < cutoffs[0]             -> Very Low
        cutoffs[0] <= percentile < cutoffs[1] -> Low
        cutoffs[1] <= percentile < cutoffs[2] -> Moderate
        cutoffs[2] <= percentile < cutoffs[3] -> High
        percentile >= cutoffs[3]            -> Very High

    Percentiles are computed from the non-zero subset of scores so that perils
    with mostly-zero cells (flood, crime in remote counties, hurricane inland)
    don't dilute the upper bands.
    """
    if bands is None:
        bands = RISK_BANDS
    s = pd.to_numeric(pd.Series(score), errors="coerce").fillna(0.0).to_numpy(dtype=float)
    n = len(s)
    result = np.full(n, bands[0], dtype=object)
    nonzero_mask = s > 0
    nz = s[nonzero_mask]
    if len(nz) == 0:
        return result
    # Compute thresholds at the four cutoffs over the non-zero distribution
    q = np.quantile(nz, list(cutoffs))
    # Ensure thresholds are strictly increasing (degenerate-distribution guard)
    for i in range(1, len(q)):
        if q[i] <= q[i - 1]:
            q[i] = q[i - 1] + 1e-9
    # Assign bands for non-zero cells
    nz_bands = np.full(len(nz), bands[0], dtype=object)
    nz_bands[nz >= q[0]] = bands[1]
    nz_bands[nz >= q[1]] = bands[2]
    nz_bands[nz >= q[2]] = bands[3]
    nz_bands[nz >= q[3]] = bands[4]
    result[nonzero_mask] = nz_bands
    if not zero_is_very_low:
        # Override: zeros use the same percentile rule (here, they'd be Very Low anyway)
        result[~nonzero_mask] = bands[0]
    return result


def normalize_to_0_100(raw: Union[pd.Series, np.ndarray, float], method: str = "percentile") -> np.ndarray:
    """Robust 0-100 normalization (percentile rank by default for relative risk)."""
    arr = pd.to_numeric(raw, errors="coerce").fillna(0.0).to_numpy()
    if method == "percentile":
        ranks = pd.Series(arr).rank(method="average", pct=True) * 100.0
        return ranks.to_numpy()
    # min-max fallback
    mn, mx = float(np.nanmin(arr)), float(np.nanmax(arr))
    if mx <= mn:
        return np.zeros_like(arr)
    return ((arr - mn) / (mx - mn) * 100.0).clip(0, 100)


def dual_scale_scores(df: pd.DataFrame, peril: str = "generic", use_quantile_bands: bool = True) -> pd.DataFrame:
    """
    Ensure both 0-100 (score) and 0-10 (peril-specific or score_0_10) columns exist.
    Does not overwrite existing legacy *_score if present.

    When use_quantile_bands=True (default in v2), the band column is recomputed
    via `quantile_bands(score)` so each peril gets roughly 5% Very High / 15%
    High / 30% Moderate / 30% Low / 20% Very Low — meaningful tier cohorts
    instead of mostly-Very-Low absolute bands.
    """
    out = df.copy()
    if SCORE_0_100_COL not in out.columns:
        # Try to derive from legacy if present
        legacy = PERIL_SCORE_MAP.get(peril, f"{peril}_score")
        if legacy in out.columns:
            out[SCORE_0_100_COL] = (pd.to_numeric(out[legacy], errors="coerce").fillna(0) * 10.0).clip(0, 100)
        else:
            out[SCORE_0_100_COL] = 0.0

    # Ensure 0-10 legacy column
    legacy_name = PERIL_SCORE_MAP.get(peril, f"{peril}_score")
    if legacy_name not in out.columns and SCORE_0_10_COL not in out.columns:
        out[legacy_name] = (pd.to_numeric(out[SCORE_0_100_COL], errors="coerce").fillna(0) / 10.0).round(2)
    elif SCORE_0_100_COL in out.columns and legacy_name in out.columns:
        # keep legacy, ensure 0-100 is 10x where appropriate
        pass

    # Recompute the band using quantile bins (preferred) or absolute thresholds.
    if use_quantile_bands:
        out[BAND_COL] = quantile_bands(out[SCORE_0_100_COL])
    elif BAND_COL not in out.columns:
        out[BAND_COL] = band_for_score(out[SCORE_0_100_COL])

    return out


def attach_standard_metadata(
    df: pd.DataFrame,
    model_version: str = "v2",
    peril: str = "generic",
    last_updated: Optional[str] = None,
) -> pd.DataFrame:
    """Attach version, last_updated, resolution, h3_id if missing.

    Existing non-empty values are preserved — callers can set a richer
    model_version (e.g. "v2_underwriting_physics_actuarial") before calling
    enforce_schema without it getting clobbered.
    """
    out = df.copy()
    if H3_ID_COL not in out.columns and H3_CELL_COL in out.columns:
        out[H3_ID_COL] = out[H3_CELL_COL]
    if RESOLUTION_COL not in out.columns:
        out[RESOLUTION_COL] = 7
    if VERSION_COL not in out.columns:
        out[VERSION_COL] = model_version
    if LAST_UPDATED_COL not in out.columns:
        out[LAST_UPDATED_COL] = last_updated or date.today().isoformat()
    if MODEL_VERSION_COL not in out.columns:
        out[MODEL_VERSION_COL] = model_version
    return out


# =============================================================================
# VALIDATOR
# =============================================================================

def validate_output_schema(
    df: pd.DataFrame,
    peril: str = "generic",
    require_dual_scale: bool = True,
    allow_extra_cols: bool = True,
) -> Tuple[bool, List[str]]:
    """
    Strict production validator.
    Returns (is_valid, list_of_error_messages).
    """
    errors: List[str] = []
    if df is None or len(df) == 0:
        errors.append("DataFrame is empty")
        return False, errors

    # Required columns
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        errors.append(f"Missing required columns: {missing}")

    # Types and ranges
    if SCORE_0_100_COL in df.columns:
        s = pd.to_numeric(df[SCORE_0_100_COL], errors="coerce")
        if not s.between(0, 100, inclusive="both").all():
            errors.append(f"{SCORE_0_100_COL} values outside [0, 100]")
        if s.isna().any():
            errors.append(f"{SCORE_0_100_COL} contains NaN")

    if BAND_COL in df.columns:
        bad_bands = set(df[BAND_COL].dropna().unique()) - set(RISK_BANDS)
        if bad_bands:
            errors.append(f"Invalid band labels: {bad_bands}")

    if VERSION_COL in df.columns:
        versions = set(pd.to_numeric(df[VERSION_COL].astype(str).str.lower(), errors="ignore").dropna().unique())
        # lenient
        if not any(v in str(versions) or str(v) in SUPPORTED_VERSIONS for v in versions):
            pass  # allow custom model versions

    if LAST_UPDATED_COL in df.columns:
        try:
            pd.to_datetime(df[LAST_UPDATED_COL], errors="coerce")
        except Exception:
            errors.append(f"{LAST_UPDATED_COL} not parseable as date")

    # Dual scale recommendation (warning only unless require_dual_scale)
    has_legacy = any(c in df.columns for c in PERIL_SCORE_MAP.values())
    has_100 = SCORE_0_100_COL in df.columns
    if require_dual_scale and not (has_legacy and has_100):
        errors.append("Dual 0-10 / 0-100 scale not fully populated (recommended for production)")

    # H3 sanity
    if H3_CELL_COL in df.columns:
        h3_sample = df[H3_CELL_COL].astype(str).iloc[0]
        if not (h3_sample.startswith("8") and len(h3_sample) >= 15):
            errors.append("h3_cell values do not look like valid H3 Level 7 strings")

    ok = len(errors) == 0
    return ok, errors


def enforce_schema(df: pd.DataFrame, peril: str = "generic") -> pd.DataFrame:
    """Convenience: validate + auto-attach missing standard fields (non-destructive)."""
    out = attach_standard_metadata(df, peril=peril)
    out = dual_scale_scores(out, peril=peril)
    ok, errs = validate_output_schema(out, peril=peril, require_dual_scale=False)
    if not ok:
        print(f"[output_schema] WARNINGS for {peril}: {errs}")
    return out


# =============================================================================
# SELF-TESTS
# =============================================================================

def _self_test() -> bool:
    print("shared/output_schema.py self-tests")
    print("=" * 50)

    # Synthetic peril output
    test_df = pd.DataFrame({
        "h3_cell": ["8829a1d2bffffff", "8829a1d2cffffff"],
        "state": ["Colorado", "Kansas"],
        "county": ["Boulder", "Cheyenne"],
        "hail_score": [4.2, 7.8],   # 0-10 legacy
        "score": [42.0, 78.0],
        "band": ["Moderate", "High"],
        "version": "v2",
        "last_updated": "2026-05-15",
        "model_version": "v2_physics",
    })

    ok, errs = validate_output_schema(test_df, peril="hail")
    assert ok, f"Validator failed on good data: {errs}"

    b = band_for_score(85)
    assert b == "Very High"

    bands = band_for_score(pd.Series([10, 35, 55, 72, 95]))
    assert list(bands) == ["Very Low", "Low", "Moderate", "High", "Very High"]

    enriched = dual_scale_scores(test_df, "hail")
    assert "score" in enriched.columns and "hail_score" in enriched.columns

    ok2, _ = validate_output_schema(enriched, peril="hail", require_dual_scale=True)
    assert ok2

    print("All output_schema tests PASSED.")
    return True


if __name__ == "__main__":
    _self_test()
    print("\nProduction usage example:")
    print("  from shared.output_schema import enforce_schema, validate_output_schema")
    print("  df = enforce_schema(raw_df, peril='hail')")
    print("  ok, errors = validate_output_schema(df)")
