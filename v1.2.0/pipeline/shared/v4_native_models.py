#!/usr/bin/env python3
"""Native V4 peril models built from registered local feature artifacts."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Dict, Iterable, List, Optional

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from shared.data_registry import (
    DataRegistryError,
    manifest_ids,
    no_runtime_downloads,
    require_local_artifacts,
    source_names,
)
from shared.output_schema import PERIL_SCORE_MAP
from shared.v4_output_schema import finalize_v4_schema
from shared.v5_output_schema import audit_dataframe, order_v5_columns, slim_product_columns


REPO_DIR = Path(__file__).resolve().parents[1]
BASE_COLS = ["h3_cell", "h3_id", "resolution", "state", "county", "lat", "lon", "confidence", "data_quality_flags"]
CRIME_GRAIN_COLUMNS = [
    "source_coverage_level", "score_grain", "assignment_method", "trend_supported",
]
CRIME_PRODUCT_COLUMNS = CRIME_GRAIN_COLUMNS + [
    "offense_rate_per_100k", "violent_rate_per_100k", "property_rate_per_100k",
    "homicide_rate_per_100k",
]


@dataclass(frozen=True)
class Driver:
    name: str
    column: str
    weight: float
    method: str = "norm"
    scale: Optional[float] = None
    inverse: bool = False
    upper_q: float = 0.99
    component_cap: Optional[float] = None


@dataclass(frozen=True)
class PerilModel:
    peril: str
    model_version: str
    feature_role: str
    drivers: List[Driver]
    fixed_flags: List[str]
    documented_dominant_drivers: List[str] = None
    review_columns: List[str] = None


V4_MODELS: Dict[str, PerilModel] = {
    "hurricane": PerilModel(
        peril="hurricane",
        model_version="v5_local_wind_return_periods_explainability_wave2",
        feature_role="local_h3_feature_table",
        fixed_flags=["distance_to_coast_audit_only", "surge_proxy_not_loss_calibrated"],
        documented_dominant_drivers=["1-in-100 modeled wind"],
        drivers=[
            Driver("1-in-100 modeled wind", "wind_1in100_kt", 0.36),
            Driver("major hurricane annual probability", "p_cat3_annual", 0.22, method="prob", scale=0.03),
            Driver("hurricane annual probability", "p_cat1_annual", 0.16, method="prob", scale=0.08),
            Driver("storm exposure count", "storm_exposure_count", 0.12, method="log_norm"),
            Driver("landfall history", "landfall_count", 0.08, method="log_norm"),
            Driver("maximum modeled wind", "max_modeled_wind_kt", 0.06),
        ],
    ),
    "flood": PerilModel(
        peril="flood",
        model_version="v5_local_atlas14_nfhl_compound_terrain_scoring_explainability_wave2",
        feature_role="local_h3_feature_table",
        fixed_flags=["loss_calibration_absent"],
        drivers=[
            Driver("FEMA NFHL zone", "fema_numeric_score", 0.18, method="prob", scale=10),
            Driver("riverine flood risk", "riverine_score", 0.16, method="prob", scale=10),
            Driver("pluvial rainfall risk", "pluvial_score", 0.13, method="prob", scale=10),
            Driver("24-hour Atlas 14 rainfall", "rain_24hr_1in100_in", 0.08),
            Driver("coastal flood risk", "coastal_score", 0.08, method="prob", scale=10),
            Driver("compound flood interaction", "compound_flood_score", 0.06, method="prob", scale=10),
            Driver("NOAA flood history", "flood_event_count", 0.02, method="log_norm"),
            Driver("coastal proximity audit", "dist_to_coast_km", 0.01, inverse=True),
            Driver("height above nearest drainage", "hand_ft", 0.10, inverse=True),
            Driver("distance to water", "dist_to_water_km", 0.08, inverse=True),
            Driver("elevation", "elevation_ft", 0.04, inverse=True),
            Driver("impervious surface", "impervious_pct", 0.06),
        ],
    ),
    "crime": PerilModel(
        peril="crime",
        model_version="v5_fbi_cde_participation_credibility_wave1",
        feature_role="local_h3_feature_table",
        fixed_flags=["county_rate_model_not_loss_calibrated"],
        documented_dominant_drivers=["violent crime rate"],
        review_columns=[
            "credibility_weight_pre_participation",
            "cde_participation_year",
            "cde_participation_pct",
            "cde_reporting_months",
            "cde_reporting_population_pct",
            "cde_participation_weight",
            "cde_participation_grain",
            "cde_inventory_id",
            "cde_participation_note",
            "source_year_snapshot",
            "source_coverage_level",
            "source_coverage_note",
        ],
        drivers=[
            Driver("violent crime rate", "violent_rate_per_100k", 0.32, method="log_norm"),
            Driver("property crime rate", "property_rate_per_100k", 0.20, method="log_norm"),
            Driver("total offense rate", "offense_rate_per_100k", 0.18, method="log_norm"),
            Driver("severity index", "crime_sev_index", 0.14),
            Driver("frequency index", "crime_freq_index", 0.10),
            Driver("coverage credibility", "credibility_weight", 0.06, method="prob", scale=1),
        ],
    ),
    "hail": PerilModel(
        peril="hail",
        model_version="v5_spc_noaa_physics_explainability_wave2",
        feature_role="local_h3_feature_table",
        fixed_flags=["roof_fragility_assumes_reference_roof"],
        documented_dominant_drivers=["2-inch hail probability"],
        drivers=[
            Driver("2-inch hail probability", "p_2in_annual", 0.27, method="prob", scale=0.05, component_cap=0.85),
            Driver("2.75-inch hail probability", "p_2_75in_annual", 0.21, method="prob", scale=0.02),
            Driver("1-in-100 hail size", "hail_1in100_in", 0.25),
            Driver("physics potential", "hail_physics_potential_score", 0.19, method="prob", scale=100),
            Driver("source credibility", "hail_credibility_weight", 0.08, method="prob", scale=1),
        ],
    ),
    "tornado": PerilModel(
        peril="tornado",
        model_version="v5_spc_path_ef2_return_periods_ef4_sparse_review_wave1",
        feature_role="local_h3_feature_table",
        fixed_flags=["ef4_plus_review_only_insufficient_credibility"],
        review_columns=["ef4_plus_path_km"],
        drivers=[
            Driver("EF2+ annual probability", "ef2_plus_annual_prob", 0.30, method="prob", scale=0.02),
            Driver("EF2+ path density", "ef2_plus_path_km", 0.20, method="log_norm"),
            Driver("SPC climatology", "spc_climatology_score", 0.16, method="prob", scale=100),
            Driver("significant tornado parameter", "stp_climatology_score", 0.16, method="prob", scale=100),
            Driver("path density", "path_density_per_sqkm", 0.12, method="log_norm"),
            Driver("max observed EF", "max_ef_observed", 0.06, method="prob", scale=5),
        ],
    ),
    "wildfire": PerilModel(
        peril="wildfire",
        model_version="v5_landfire_wui_terrain_fireweather_wave1",
        feature_role="local_h3_feature_table",
        fixed_flags=["historical_perimeters_supporting_not_primary"],
        drivers=[
            Driver("LANDFIRE flammability", "flammability_index", 0.26, method="prob", scale=1),
            Driver("fire weather", "fire_weather_factor", 0.24, method="prob", scale=1),
            Driver("terrain fire factor", "terrain_fire_factor", 0.18, method="prob", scale=1),
            Driver("WUI exposure", "wui_flag", 0.12, method="prob", scale=1),
            Driver("slope", "slope_deg", 0.09),
            Driver("burning index max", "bi_max_summer", 0.07),
            Driver("historical fire proximity", "dist_to_fire_km", 0.04, inverse=True, component_cap=0.5),
        ],
    ),
    "earthquake": PerilModel(
        peril="earthquake",
        model_version="v5_nshm_site_adjusted_design_pga_explainability_wave2",
        feature_role="local_h3_feature_table",
        fixed_flags=["ak_hi_path_review_required_if_null_nshm"],
        drivers=[
            Driver("NSHM site-adjusted PGA", "pga_site_adjusted_g", 0.38, method="prob", scale=1.2),
            Driver("2pct/50yr PGA", "pga_2pct_50yr_g", 0.24, method="prob", scale=1.2),
            Driver("design PGA", "design_pga_g", 0.18, method="prob", scale=1.2),
            Driver("fault proximity", "dist_nearest_qfault_km", 0.08, inverse=True),
            Driver("fault slip rate", "nearest_fault_slip_rate_mm_yr", 0.06, method="log_norm"),
            Driver("historical seismicity", "earthquakes_m4_plus", 0.06, method="log_norm"),
        ],
    ),
}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _num(df: pd.DataFrame, col: str) -> pd.Series:
    if col not in df.columns:
        return pd.Series(np.nan, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").astype(float)


def _normalize(series: pd.Series, *, inverse: bool = False, upper_q: float = 0.99) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan)
    if s.notna().sum() == 0:
        return pd.Series(0.0, index=s.index)
    else:
        filled = s.fillna(0.0)
        lo = float(filled.quantile(0.01))
        hi = float(filled.quantile(upper_q))
        if hi <= lo:
            out = pd.Series(0.0, index=s.index)
        else:
            out = ((filled.clip(lo, hi) - lo) / (hi - lo)).clip(0.0, 1.0)
    return 1.0 - out if inverse else out


def _component(df: pd.DataFrame, driver: Driver) -> pd.Series:
    raw = _num(df, driver.column)
    if driver.method == "prob":
        scale = driver.scale or 1.0
        out = (raw.fillna(0.0) / scale).clip(0.0, 1.0)
    elif driver.method == "log_norm":
        out = _normalize(np.log1p(raw.clip(lower=0).fillna(0.0)), inverse=driver.inverse, upper_q=driver.upper_q)
    else:
        out = _normalize(raw, inverse=driver.inverse, upper_q=driver.upper_q)
    out = out.fillna(0.0).clip(0.0, 1.0)
    if driver.component_cap is not None:
        out = out.clip(upper=driver.component_cap)
    return out


def _normalize_driver(df: pd.DataFrame, driver: Driver) -> pd.Series:
    """Compatibility entry point for unit-level driver normalization checks."""
    return _component(df, driver)


def _read_manifest_table(manifest: Dict[str, object], columns: Optional[Iterable[str]] = None) -> pd.DataFrame:
    path = REPO_DIR / str(manifest["processed_path"])
    if columns is not None and path.suffix == ".parquet":
        available = set(pq.read_schema(path).names)
        keep = [c for c in columns if c in available]
        return pd.read_parquet(path, columns=keep)
    return pd.read_parquet(path)


def _required_feature_columns(peril: str, model: PerilModel) -> List[str]:
    """Columns needed from the registered feature artifact for scoring/product depth."""
    product_columns = CRIME_PRODUCT_COLUMNS if peril == "crime" else []
    return list(dict.fromkeys(
        BASE_COLS + [d.column for d in model.drivers] + (model.review_columns or []) + product_columns
    ))


def _load_features(peril: str, model: PerilModel, manifests: List[Dict[str, object]]) -> pd.DataFrame:
    main = [m for m in manifests if m.get("v4_role") == model.feature_role]
    if not main:
        raise DataRegistryError(f"{peril} has no manifest with v4_role={model.feature_role}")

    needed = _required_feature_columns(peril, model)
    df = _read_manifest_table(main[0], needed)
    for manifest in manifests:
        if manifest is main[0] or manifest.get("v4_join_key") != "h3_cell":
            continue
        override_cols = [c for c in manifest.get("v4_override_columns", []) if c in manifest.get("expected_schema", [])]
        cols = ["h3_cell"] + [
            c
            for c in manifest.get("expected_schema", [])
            if c != "h3_cell" and (c not in df.columns or c in override_cols)
        ]
        extra = _read_manifest_table(manifest, cols)
        overlap = [c for c in override_cols if c in df.columns and c in extra.columns]
        if overlap:
            extra = extra.rename(columns={c: f"{c}__join" for c in overlap})
        df = df.merge(extra, on="h3_cell", how="left")
        for col in overlap:
            join_col = f"{col}__join"
            df[col] = df[join_col].combine_first(df[col])
            df = df.drop(columns=[join_col])
    return df


def _join_flags(*values: Iterable[object], index: pd.Index) -> pd.Series:
    fixed: List[str] = []
    series_values: List[pd.Series] = []
    for value in values:
        if isinstance(value, pd.Series):
            series_values.append(value.fillna("").astype(str))
        elif isinstance(value, (list, tuple, set)):
            fixed.extend(str(v) for v in value if str(v))
        elif value:
            fixed.append(str(value))
    out = []
    for i in index:
        flags: List[str] = []
        for token in fixed:
            if token and token != "ok" and token not in flags:
                flags.append(token)
        for s in series_values:
            for token in str(s.loc[i]).split(";"):
                token = token.strip()
                if token and token != "ok" and token not in flags:
                    flags.append(token)
        out.append(";".join(flags) if flags else "ok")
    return pd.Series(out, index=index, dtype=object)


def _apply_crime_grain_contract(out: pd.DataFrame) -> pd.DataFrame:
    """Add honest source-grain fields used by the V5 crime product."""
    coverage = out.get(
        "source_coverage_level",
        pd.Series("unknown", index=out.index, dtype=object),
    ).fillna("unknown").astype(str)
    out["score_grain"] = coverage
    out["assignment_method"] = coverage.map(
        {
            "county_observed": "county_areal",
            "state_summary_fallback": "state_uniform",
        }
    ).fillna("unknown")
    if "trend_supported" not in out.columns:
        out["trend_supported"] = False
    return out


def _cap_crime_confidence_by_grain(out: pd.DataFrame) -> pd.Series:
    """Return confidence with state-uniform crime fallback capped at 70."""
    confidence = pd.to_numeric(out["confidence"], errors="coerce").clip(0, 100)
    coverage = out.get(
        "source_coverage_level",
        pd.Series("unknown", index=out.index, dtype=object),
    ).astype(str)
    return confidence.where(
        ~coverage.eq("state_summary_fallback"),
        confidence.clip(upper=70),
    ).round().astype("Int64")


def _select_primary_drivers(peril: str, components: pd.DataFrame) -> pd.DataFrame:
    """Select underwriting explanations from weighted (not raw) components."""
    if components.empty or len(components.columns) == 0:
        raise ValueError("at least one weighted driver component is required")
    values = components.fillna(0.0).clip(lower=0.0)
    ranked = np.argsort(-values.to_numpy(), axis=1, kind="stable")
    names = np.asarray(values.columns, dtype=object)
    primary = pd.Series(names[ranked[:, 0]], index=values.index, dtype=object)
    secondary = pd.Series(
        names[ranked[:, 1]] if len(names) > 1 else "none", index=values.index, dtype=object
    )
    total = values.sum(axis=1)
    top_share = values.max(axis=1).div(total.where(total > 1e-12)).fillna(0.0)
    flags = pd.Series("", index=values.index, dtype=object)

    no_signal = total <= 1e-12
    primary.loc[no_signal] = "no material driver signal"
    secondary.loc[no_signal] = "none"

    if peril == "hurricane" and "1-in-100 modeled wind" in values:
        wind = "1-in-100 modeled wind"
        alternatives = values.drop(columns=[wind])
        alt_name = alternatives.idxmax(axis=1)
        alt_value = alternatives.max(axis=1)
        wind_value = values[wind]
        wind_wins = primary.eq(wind)
        competitive = wind_wins & alt_value.gt(1e-12) & alt_value.ge(0.55 * wind_value)
        primary.loc[competitive] = alt_name.loc[competitive]
        secondary.loc[competitive] = wind
        structural = wind_wins & alt_value.le(1e-12) & wind_value.gt(1e-12)
        flags.loc[structural] += "wind_structurally_dominant;"

        # If ordinary competition still leaves an artifact-wide wind label,
        # use frequency evidence where it is present rather than a constant
        # severity explanation.
        if len(primary) > 1 and primary.nunique(dropna=False) == 1 and primary.eq(wind).all():
            frequency_names = [
                name for name in (
                    "major hurricane annual probability", "hurricane annual probability",
                    "storm exposure count", "landfall history",
                ) if name in values
            ]
            if frequency_names:
                frequency = values[frequency_names]
                has_frequency = frequency.max(axis=1).gt(1e-12)
                primary.loc[has_frequency] = frequency.idxmax(axis=1).loc[has_frequency]
                secondary.loc[has_frequency] = wind

    if peril == "flood":
        terrain = {"height above nearest drainage", "distance to water"}
        terrain_wins = primary.isin(terrain)
        terrain_value = values.max(axis=1)
        for preferred in ("FEMA NFHL zone", "riverine flood risk", "pluvial rainfall risk"):
            if preferred not in values:
                continue
            choose = terrain_wins & values[preferred].gt(1e-12) & values[preferred].ge(0.5 * terrain_value)
            secondary.loc[choose] = primary.loc[choose]
            primary.loc[choose] = preferred
            terrain_wins.loc[choose] = False

    if peril == "earthquake":
        pga_names = [name for name in values if "PGA" in name]
        pga_weak = values[pga_names].max(axis=1).le(1e-12) if pga_names else pd.Series(True, index=values.index)
        fault_wins = primary.astype(str).str.startswith("fault")
        flags.loc[pga_weak & fault_wins] += "pga_signal_weak;"

    selected_value = pd.Series(
        [values.at[i, name] if name in values.columns else 0.0 for i, name in primary.items()],
        index=values.index,
    )
    selected_share = selected_value.div(total.where(total > 1e-12)).fillna(0.0)
    return pd.DataFrame({
        "primary_driver": primary,
        "secondary_driver": secondary,
        "top_driver_share": selected_share.clip(0.0, 1.0),
        "selection_flags": flags,
    })


def build_v4_peril(peril: str, *, check_checksum: bool = True) -> pd.DataFrame:
    if peril not in V4_MODELS:
        raise KeyError(f"Unknown V4 peril '{peril}'. Expected one of {sorted(V4_MODELS)}")
    model = V4_MODELS[peril]
    with no_runtime_downloads():
        manifests, checks = require_local_artifacts(
            peril,
            REPO_DIR,
            roles=[model.feature_role, "local_join_feature_table"],
            check_checksum=check_checksum,
            check_schema=peril != "crime",
        )
        features = _load_features(peril, model, manifests)

    out = features.copy()
    if peril == "tornado" and "max_ef_observed" in out.columns:
        out["max_ef_observed"] = _num(out, "max_ef_observed").mask(lambda s: s < 0)
    weighted_components: Dict[str, pd.Series] = {}
    missing_driver_flags: List[str] = []
    for driver in model.drivers:
        slug = _slug(driver.name)
        raw = _num(out, driver.column)
        out[f"raw_driver_{slug}"] = raw
        component = _component(out, driver)
        out[f"driver_component_{slug}"] = (component * driver.weight).round(6)
        weighted_components[driver.name] = component * driver.weight
        if driver.column not in features.columns or raw.notna().sum() == 0:
            missing_driver_flags.append(f"missing_driver_{driver.column}")
        elif raw.nunique(dropna=True) <= 1:
            missing_driver_flags.append(f"constant_driver_{driver.column}")

    if peril == "flood":
        for terrain_col in ["hand_ft", "impervious_pct", "elevation_ft", "dist_to_water_km"]:
            populated = _num(out, terrain_col).notna().mean() if terrain_col in out.columns else 0.0
            if populated < 0.95:
                missing_driver_flags.append(f"{terrain_col}_not_populated")

    for col in model.review_columns or []:
        raw = _num(out, col)
        # Flood terrain columns already have clear product names; cloning them
        # under review_only_* creates identical decoy factors.
        if col in out.columns and peril not in {"flood", "crime"}:
            out[f"review_only_{col}"] = raw

    component_df = pd.DataFrame(weighted_components)
    total_weight = sum(d.weight for d in model.drivers)
    native = (component_df.sum(axis=1) / total_weight * 10.0).clip(0.0, 10.0).round(2)
    peril_score = PERIL_SCORE_MAP[peril]
    if peril_score in out.columns:
        out[f"{peril_score}_legacy"] = out[peril_score]
    out[peril_score] = native

    selection = _select_primary_drivers(peril, component_df)
    out[["primary_driver", "secondary_driver", "top_driver_share"]] = selection[
        ["primary_driver", "secondary_driver", "top_driver_share"]
    ]
    out["top_driver_share"] = out["top_driver_share"].round(4)
    out["driver_summary"] = [
        f"{primary} leads ({share:.0%} of weighted drivers); secondary {secondary}"
        for primary, share, secondary in zip(
            out["primary_driver"], out["top_driver_share"], out["secondary_driver"]
        )
    ]

    base_conf = pd.to_numeric(out.get("confidence", pd.Series(75, index=out.index)), errors="coerce").fillna(75)
    if peril == "crime":
        out = _apply_crime_grain_contract(out)
    if peril == "hail":
        legacy_zero = out.get("data_quality_flags", pd.Series("", index=out.index)).fillna("").astype(str).str.contains(
            "legacy_hail_score_was_zero", regex=False
        )
        repaired = legacy_zero & native.gt(0) & base_conf.le(0)
        native_conf = pd.to_numeric(out.get("hail_model_confidence_score"), errors="coerce") if "hail_model_confidence_score" in out else pd.Series(np.nan, index=out.index)
        base_conf.loc[repaired] = native_conf.loc[repaired].fillna(60).clip(lower=60)
    penalty = 5 * len(missing_driver_flags)
    registry_warnings = [warning for check in checks for warning in check.warnings]
    if registry_warnings:
        penalty += 5
    penalty = min(penalty, 20)
    out["confidence"] = (base_conf - penalty).clip(0, 100).round(0).astype("Int64")
    if peril == "crime":
        out["confidence"] = _cap_crime_confidence_by_grain(out)
    row_flags = pd.Series("", index=out.index, dtype=object)
    if peril == "earthquake":
        missing_design = _num(out, "design_pga_g").isna()
        missing_2pct = _num(out, "pga_2pct_50yr_g").isna()
        row_flags.loc[missing_design] += "missing_design_pga;"
        row_flags.loc[missing_2pct] += "missing_2pct_50yr_pga;"
    out["data_quality_flags"] = _join_flags(
        out.get("data_quality_flags", pd.Series("", index=out.index)),
        row_flags,
        selection["selection_flags"],
        model.fixed_flags,
        missing_driver_flags,
        registry_warnings,
        index=out.index,
    )
    out["data_sources"] = source_names(manifests)
    out["source_manifest_id"] = manifest_ids(manifests)

    out = finalize_v4_schema(out, peril, model.model_version)
    front = [
        "h3_cell", "h3_id", "resolution", "state", "county", "lat", "lon",
        "score", "score_percentile", "band", peril_score, f"{peril}_score_100",
        "confidence", "primary_driver", "secondary_driver", "top_driver_share", "driver_summary", "data_quality_flags",
        "data_sources", "source_manifest_id", "version", "model_version", "last_updated",
    ]
    driver_cols = [c for c in out.columns if c.startswith("raw_driver_") or c.startswith("driver_component_")]
    remainder = [c for c in out.columns if c not in front + driver_cols and not c.endswith("_legacy")]
    legacy = [c for c in out.columns if c.endswith("_legacy")]
    out = out[[c for c in front + driver_cols + remainder + legacy if c in out.columns]]
    grain_cols = CRIME_GRAIN_COLUMNS if peril == "crime" else None
    out = order_v5_columns(out, peril, factor_cols=driver_cols, grain_cols=grain_cols)
    audit = audit_dataframe(out, peril, {_slug(d.name): d.weight for d in model.drivers})
    if audit["errors"]:
        import warnings
        warnings.warn(f"V5 decoy audit warnings for {peril}: {audit['errors']}", RuntimeWarning)
    return out


def build_and_write_v4_peril(peril: str, *, check_checksum: bool = True) -> Path:
    out = build_v4_peril(peril, check_checksum=check_checksum)
    output_path = REPO_DIR / peril / "output" / f"h3_{peril}_scores_v4_level7.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(output_path, index=False)
    return output_path


def slim_v5_product_frame(df: pd.DataFrame, peril: str) -> pd.DataFrame:
    """Return the canonical product view of a full in-memory V5 build."""
    model = V4_MODELS[peril]
    components = [c for c in df.columns if c.startswith("driver_component_")]
    physical_factors = [d.column for d in model.drivers if d.column in df.columns]
    return order_v5_columns(
        slim_product_columns(df),
        peril,
        factor_cols=components + physical_factors,
        grain_cols=CRIME_GRAIN_COLUMNS if peril == "crime" else None,
    )


def build_and_write_v5_peril(
    peril: str, *, check_checksum: bool = True, write_debug: bool = False
) -> Path:
    """Write a slim V5 product and, when requested, the full debug frame."""
    full = build_v4_peril(peril, check_checksum=check_checksum)
    out = slim_v5_product_frame(full, peril)
    output_path = REPO_DIR / peril / "output" / f"h3_{peril}_scores_v5_level7.parquet"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(output_path, index=False)
    if write_debug:
        debug = full.copy()
        debug["version"] = "v5"
        debug_path = REPO_DIR / peril / "output" / f"h3_{peril}_scores_v5_debug_level7.parquet"
        debug.to_parquet(debug_path, index=False)
    return output_path
