#!/usr/bin/env python3
"""V5 Parquet output contract and decoy detection.

V5 puts product-critical identity, scores, and explanations first and provenance
last.  Factor columns between those sections must contain meaningful product
data: all-null, constant, all-zero, duplicated, and incorrectly scaled decoys
are audit failures.  This module only validates and reorders in-memory frames;
it does not calculate scores or access the network.
"""

from __future__ import annotations

from itertools import combinations
from typing import Iterable

import pandas as pd


IDENTITY_COLUMNS = ["h3_cell", "h3_id", "resolution", "state", "county", "lat", "lon"]
SCORE_CORE_TEMPLATE = ["score", "{peril}_score", "band", "score_percentile"]
EXPLAINABILITY_COLUMNS = [
    "primary_driver", "driver_summary", "confidence", "data_quality_flags"
]
OPTIONAL_EXPLAINABILITY_COLUMNS = [
    "secondary_driver", "top_driver_share", "coverage_status"
]
PROVENANCE_COLUMNS = [
    "data_sources", "source_manifest_id", "version", "model_version", "last_updated"
]
OPTIONAL_PROVENANCE_COLUMNS = ["schema_version", "source_vintage"]

PERIL_SCORE_COLUMNS = {
    peril: f"{peril}_score"
    for peril in ("hurricane", "hail", "crime", "wildfire", "flood", "tornado", "earthquake", "nri")
}

# Static portion of the canonical leading contract.  Use canonical_prefix() for
# the peril-specific score column.
CANONICAL_PREFIX = IDENTITY_COLUMNS + ["score"]


def slim_product_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Remove columns that are never part of a V5 product artifact.

    Raw driver mirrors and review-only fields remain useful in build/debug
    frames, but duplicate physical inputs or expose intentionally non-product
    diagnostics. Legacy score columns likewise belong only to compatibility
    outputs.
    """
    drop = [
        column
        for column in df.columns
        if column.startswith(("raw_driver_", "review_only_"))
        or column.endswith("_legacy")
    ]
    out = df.drop(columns=drop).copy()
    # Optional factors/context fields with no observations are not product
    # information. Omit them rather than shipping unavailable data as decoys.
    protected = set(
        IDENTITY_COLUMNS
        + ["score"]
        + list(PERIL_SCORE_COLUMNS.values())
        + EXPLAINABILITY_COLUMNS
        + PROVENANCE_COLUMNS
    )
    all_null_optional = [
        column
        for column in out.columns
        if column not in protected and out[column].isna().all()
    ]
    if all_null_optional:
        out = out.drop(columns=all_null_optional)
    out["version"] = "v5"
    return out


def is_product_frame(df: pd.DataFrame) -> bool:
    """Return whether a frame has the basic shape of a slim V5 product."""
    forbidden = any(
        column.startswith(("raw_driver_", "review_only_"))
        or column.endswith("_legacy")
        for column in df.columns
    )
    return not forbidden and "version" in df and df["version"].eq("v5").all()


def peril_score_column(peril: str) -> str:
    """Return the legacy 0-10 score column for a peril or explicit column name."""
    normalized = str(peril).strip().lower()
    if normalized.endswith("_score"):
        return normalized
    return PERIL_SCORE_COLUMNS.get(normalized, f"{normalized}_score")


def canonical_prefix(peril: str) -> list[str]:
    """Return identity, score core, and explainability in V5 order."""
    core = ["score", peril_score_column(peril), "band", "score_percentile"]
    return IDENTITY_COLUMNS + core + EXPLAINABILITY_COLUMNS + OPTIONAL_EXPLAINABILITY_COLUMNS


def _unique_existing(columns: Iterable[str], available: pd.Index, seen: set[str]) -> list[str]:
    result = []
    for column in columns:
        if column in available and column not in seen:
            result.append(column)
            seen.add(column)
    return result


def order_v5_columns(
    df: pd.DataFrame,
    peril: str,
    factor_cols: list[str] | None = None,
    secondary_cols: list[str] | None = None,
    grain_cols: list[str] | None = None,
) -> pd.DataFrame:
    """Return a copy ordered as identity/core/explanation/details/provenance.

    Unclassified columns are retained before the provenance tail.  Missing
    canonical columns are not synthesized.
    """
    seen: set[str] = set()
    ordered: list[str] = []
    groups = (
        canonical_prefix(peril),
        grain_cols or [],
        factor_cols or [],
        secondary_cols or [],
    )
    for group in groups:
        ordered.extend(_unique_existing(group, df.columns, seen))
    provenance = PROVENANCE_COLUMNS + OPTIONAL_PROVENANCE_COLUMNS
    provenance_set = set(provenance)
    ordered.extend(c for c in df.columns if c not in seen and c not in provenance_set)
    seen.update(ordered)
    ordered.extend(_unique_existing(provenance, df.columns, seen))
    return df.loc[:, ordered].copy()


def _numeric_finite(series: pd.Series) -> pd.Series:
    numeric = pd.to_numeric(series, errors="coerce")
    return numeric[numeric.notna()]


def validate_v5_output_schema(df: pd.DataFrame, peril: str) -> tuple[bool, list[str], list[str]]:
    """Validate required V5 identity, dual score scales, and resolution."""
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(df, pd.DataFrame):
        return False, ["output is not a pandas DataFrame"], warnings
    if df.empty:
        errors.append("output DataFrame is empty")

    score_10 = peril_score_column(peril)
    for column in IDENTITY_COLUMNS + ["score", score_10]:
        if column not in df.columns:
            errors.append(f"missing required column: {column}")

    for column, low, high in (("score", 0, 100), (score_10, 0, 10)):
        if column in df.columns:
            values = _numeric_finite(df[column])
            if df[column].notna().any() and values.empty:
                errors.append(f"{column} contains no numeric values")
            elif not values.empty and ((values < low) | (values > high)).any():
                errors.append(f"{column} must be within [{low}, {high}]")
            if df[column].isna().any():
                warnings.append(f"{column} contains {int(df[column].isna().sum())} null values")

    if "resolution" in df.columns:
        values = _numeric_finite(df["resolution"])
        if values.empty or (values != 7).any() or df["resolution"].isna().any():
            errors.append("resolution must be 7 for every row")
    return not errors, errors, warnings


def enforce_no_decoy_factors(
    df: pd.DataFrame, factor_cols: list[str] | None = None
) -> list[str]:
    """Reject numeric product factors with no meaningful finite variation."""
    explicit = set(factor_cols or [])
    candidates = explicit | {
        c for c in df.columns if c.startswith(("raw_driver_", "driver_component_"))
    }
    errors: list[str] = []
    for column in sorted(candidates):
        if column not in df.columns:
            errors.append(f"factor column not found: {column}")
            continue
        if df[column].isna().all():
            errors.append(f"decoy factor {column}: all values are null/non-finite")
            continue
        if not pd.api.types.is_numeric_dtype(df[column]):
            continue
        finite = _numeric_finite(df[column])
        if finite.empty:
            errors.append(f"decoy factor {column}: all values are null/non-finite")
        elif (finite == 0).all():
            errors.append(f"decoy factor {column}: all finite values are zero")
        elif finite.nunique(dropna=True) <= 1:
            errors.append(f"decoy factor {column}: finite values are constant")
    return errors


def detect_scale_bugs(
    df: pd.DataFrame, weights: dict[str, float] | None = None
) -> list[str]:
    """Detect component columns implausibly small relative to their weights."""
    weights = weights or {}
    errors: list[str] = []
    prefix = "driver_component_"
    for column in (c for c in df.columns if c.startswith(prefix)):
        finite = _numeric_finite(df[column])
        if finite.empty:
            continue
        suffix = column[len(prefix):]
        weight = float(weights.get(suffix, 0.1))
        maximum = float(finite.max())
        if maximum < 0.25 * weight:
            errors.append(
                f"scale bug {column}: max {maximum:g} is below 25% of weight {weight:g}"
            )
    return errors


def detect_constant_primary_driver(df: pd.DataFrame) -> list[str]:
    """Reject a primary driver that is constant across a multi-row artifact."""
    if len(df) > 1 and "primary_driver" in df.columns:
        if df["primary_driver"].nunique(dropna=False) == 1:
            return ["primary_driver is constant across all rows"]
    return []


def detect_duplicate_column_pairs(
    df: pd.DataFrame, rtol: float = 0, atol: float = 0, *, mode: str = "full"
) -> list[str]:
    """Find equal numeric decoy twins, not every co-linear product metric.

    Pairwise comparison is restricted to factor-like columns so identity/geo/score
    ladder fields (score vs percentile, lat vs an unrelated factor) are not flagged.
    """
    skip_exact = set(
        IDENTITY_COLUMNS
        + EXPLAINABILITY_COLUMNS
        + OPTIONAL_EXPLAINABILITY_COLUMNS
        + PROVENANCE_COLUMNS
        + OPTIONAL_PROVENANCE_COLUMNS
        + ["score", "band", "score_percentile", "confidence"]
        + list(PERIL_SCORE_COLUMNS.values())
        + [f"{p}_score_100" for p in PERIL_SCORE_COLUMNS]
    )
    # score ladder / dual-scale pairs are intentional, never decoy twins
    intentional_pair_tokens = {"score", "score_percentile", "band"}

    def _is_factor_like(name: str) -> bool:
        if name in skip_exact:
            return False
        if name.startswith(("raw_driver_", "driver_component_", "review_only_")):
            return True
        # physical hazard fields and rates
        return name not in skip_exact

    numeric = [
        c
        for c in df.columns
        if pd.api.types.is_numeric_dtype(df[c]) and _is_factor_like(c)
    ]
    errors: list[str] = []
    for left, right in combinations(numeric, 2):
        if mode == "product" and (
            left.startswith("raw_driver_") or right.startswith("raw_driver_")
        ):
            continue
        a = pd.to_numeric(df[left], errors="coerce")
        b = pd.to_numeric(df[right], errors="coerce")
        same_nulls = a.isna().equals(b.isna())
        valid = a.notna() & b.notna()
        if not same_nulls or not valid.any():
            continue
        # Require real variation so constant/empty pairs are handled by decoy checks
        if int(a[valid].nunique()) <= 1 and int(b[valid].nunique()) <= 1:
            continue
        if bool(((a[valid] - b[valid]).abs() <= atol + rtol * b[valid].abs()).all()):
            errors.append(f"duplicate numeric columns: {left} and {right}")
    return errors


def audit_dataframe(
    df: pd.DataFrame,
    peril: str,
    weights: dict[str, float] | None = None,
    *,
    mode: str = "full",
    factor_cols: list[str] | None = None,
) -> dict:
    """Aggregate the V5 schema and known V4 decoy checks."""
    if mode not in {"product", "debug", "full"}:
        raise ValueError(f"invalid audit mode: {mode}")
    _, errors, warnings = validate_v5_output_schema(df, peril)
    if mode == "product":
        errors.extend(
            f"product output contains forbidden column: {column}"
            for column in df.columns
            if column.startswith(("raw_driver_", "review_only_")) or column.endswith("_legacy")
        )
    errors.extend(enforce_no_decoy_factors(df, factor_cols))
    errors.extend(detect_scale_bugs(df, weights))
    errors.extend(detect_constant_primary_driver(df))
    errors.extend(detect_duplicate_column_pairs(df, mode=mode))
    # Keep reports readable when overlapping checks identify the same message.
    errors = list(dict.fromkeys(errors))
    warnings = list(dict.fromkeys(warnings))
    return {
        "peril": peril,
        "status": "fail" if errors else "pass",
        "errors": errors,
        "warnings": warnings,
        "rows": len(df),
        "columns": len(df.columns),
    }


def _self_test() -> None:
    valid = pd.DataFrame({
        "h3_cell": ["872a", "872b"], "h3_id": ["872a", "872b"],
        "resolution": [7, 7], "state": ["TX", "OK"], "county": ["A", "B"],
        "lat": [30.0, 35.0], "lon": [-97.0, -96.0], "score": [20.0, 80.0],
        "tornado_score": [2.0, 8.0], "primary_driver": ["hail", "wind"],
    })
    assert validate_v5_output_schema(valid, "tornado")[0]
    assert audit_dataframe(valid, "tornado")["status"] == "pass"
    broken = valid.assign(raw_driver_ef4=[0.0, 0.0], primary_driver="wind")
    assert enforce_no_decoy_factors(broken)
    assert detect_constant_primary_driver(broken)
    assert detect_scale_bugs(valid.assign(driver_component_wind=[0.001, 0.002]), {"wind": 0.24})
    print("v5_output_schema self-tests passed")


if __name__ == "__main__":
    _self_test()
