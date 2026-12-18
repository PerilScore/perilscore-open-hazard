#!/usr/bin/env python3
"""V4 output schema helpers."""
from __future__ import annotations

from datetime import date
from typing import List, Tuple

import pandas as pd

from shared.output_schema import PERIL_SCORE_MAP, RISK_BANDS, quantile_bands


PERILS = ["earthquake", "flood", "tornado", "wildfire", "hurricane", "crime", "hail"]

REQUIRED_V4_COLUMNS = [
    "h3_cell",
    "state",
    "county",
    "score",
    "score_percentile",
    "band",
    "confidence",
    "primary_driver",
    "driver_summary",
    "data_quality_flags",
    "data_sources",
    "source_manifest_id",
    "model_version",
    "version",
    "last_updated",
]


def finalize_v4_schema(df: pd.DataFrame, peril: str, model_version: str) -> pd.DataFrame:
    out = df.copy()
    peril_score = PERIL_SCORE_MAP[peril]
    if peril_score not in out.columns:
        out[peril_score] = (pd.to_numeric(out["score"], errors="coerce").fillna(0.0) / 10.0).round(2)
    out["score"] = (pd.to_numeric(out[peril_score], errors="coerce").fillna(0.0) * 10.0).clip(0, 100).round(1)
    out[f"{peril}_score_100"] = out["score"].round(0).astype("Int64")
    out["score_percentile"] = (
        pd.to_numeric(out["score"], errors="coerce").fillna(0.0).rank(method="average", pct=True) * 100.0
    ).round(1)
    out["band"] = quantile_bands(out["score"])
    out["version"] = "v4"
    out["model_version"] = model_version
    out["last_updated"] = date.today().isoformat()
    if "h3_id" not in out.columns:
        out["h3_id"] = out["h3_cell"]
    if "resolution" not in out.columns:
        out["resolution"] = 7
    return out


def validate_v4_output_schema(df: pd.DataFrame, peril: str) -> Tuple[bool, List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    if df is None or len(df) == 0:
        return False, ["DataFrame is empty"], warnings

    peril_score = PERIL_SCORE_MAP[peril]
    missing = [c for c in REQUIRED_V4_COLUMNS + [peril_score] if c not in df.columns]
    if missing:
        errors.append(f"missing V4 columns: {missing}")

    if "score" in df.columns:
        score = pd.to_numeric(df["score"], errors="coerce")
        if score.isna().any():
            errors.append("score contains NaN")
        if not score.dropna().between(0, 100).all():
            errors.append("score outside [0, 100]")
        if peril_score in df.columns:
            native = pd.to_numeric(df[peril_score], errors="coerce")
            mismatch = (score - native * 10.0).abs()
            if (mismatch > 0.11).any():
                errors.append(f"score is not derived from {peril_score}")

    if "confidence" in df.columns:
        confidence = pd.to_numeric(df["confidence"], errors="coerce")
        if confidence.isna().any():
            errors.append("confidence contains NaN")
        if not confidence.dropna().between(0, 100).all():
            errors.append("confidence outside [0, 100]")

    if "band" in df.columns:
        bad_bands = sorted(set(df["band"].dropna().astype(str)) - set(RISK_BANDS))
        if bad_bands:
            errors.append(f"invalid bands: {bad_bands}")

    for col in ["primary_driver", "driver_summary", "data_quality_flags", "data_sources", "source_manifest_id"]:
        if col in df.columns:
            if df[col].isna().any():
                errors.append(f"{col} contains NaN")
            if (df[col].astype(str).str.len() == 0).any():
                errors.append(f"{col} contains blank values")

    raw_driver_cols = [c for c in df.columns if c.startswith("raw_driver_")]
    if not raw_driver_cols:
        errors.append("no raw_driver_* columns present")
    else:
        for col in raw_driver_cols:
            s = pd.to_numeric(df[col], errors="coerce")
            if s.notna().sum() == 0:
                errors.append(f"{col} is entirely null/non-numeric")
            elif s.nunique(dropna=True) <= 1:
                warnings.append(f"{col} is constant")

    return len(errors) == 0, errors, warnings
