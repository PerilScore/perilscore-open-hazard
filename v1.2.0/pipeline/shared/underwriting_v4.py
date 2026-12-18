#!/usr/bin/env python3
"""S-tier underwriting/proxy-loss outputs for V4 hazard layers.

The hazard score remains separate and auditable. These outputs add line-specific
vulnerability/proxy-loss fields for underwriting triage only; they are not
claims-calibrated pricing indications.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Dict, List

import numpy as np
import pandas as pd


REPO_DIR = Path(__file__).resolve().parents[1]
PERILS = ["earthquake", "flood", "tornado", "wildfire", "hurricane", "crime", "hail"]
CALIBRATION_STATUS = "proxy_not_claim_calibrated"
MODEL_VERSION = "v4_underwriting_proxy_homeowners_commercial"


def _num(df: pd.DataFrame, col: str, default: float = 0.0) -> pd.Series:
    if col not in df.columns:
        return pd.Series(default, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").fillna(default).astype(float)


def _norm(series: pd.Series, upper_q: float = 0.99, inverse: bool = False) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce").replace([np.inf, -np.inf], np.nan).fillna(0.0)
    lo = float(s.quantile(0.01))
    hi = float(s.quantile(upper_q))
    if hi <= lo:
        out = pd.Series(0.0, index=s.index)
    else:
        out = ((s.clip(lo, hi) - lo) / (hi - lo)).clip(0, 1)
    return 1 - out if inverse else out


def _uncertainty(confidence: pd.Series) -> pd.Series:
    conf = pd.to_numeric(confidence, errors="coerce").fillna(0)
    return pd.Series(
        np.select(
            [(conf >= 80).to_numpy(dtype=bool), (conf >= 60).to_numpy(dtype=bool)],
            ["low", "medium"],
            default="high",
        ),
        index=confidence.index,
        dtype=object,
    )


def _base(df: pd.DataFrame, peril: str) -> pd.DataFrame:
    keep = [
        "h3_cell", "h3_id", "resolution", "state", "county", "lat", "lon",
        "score", "score_percentile", "band", "confidence",
        "primary_driver", "driver_summary", "data_quality_flags",
        "data_sources", "source_manifest_id", "model_version", "last_updated",
    ]
    out = df[[c for c in keep if c in df.columns]].copy()
    out = out.rename(
        columns={
            "score": "hazard_score",
            "band": "hazard_band",
            "model_version": "hazard_model_version",
            "last_updated": "hazard_last_updated",
        }
    )
    out["peril"] = peril
    out["calibration_status"] = CALIBRATION_STATUS
    out["claims_calibrated"] = False
    out["underwriting_model_version"] = MODEL_VERSION
    out["last_updated"] = date.today().isoformat()
    return out


def _line_scores(peril: str, df: pd.DataFrame) -> Dict[str, pd.Series]:
    hazard = _num(df, "score") / 100.0
    conf = _num(df, "confidence", 70) / 100.0

    if peril == "hurricane":
        wind = _norm(_num(df, "raw_driver_1_in_100_modeled_wind"))
        surge = _norm(_num(df, "storm_surge_proxy_score"))
        home = 100 * (0.55 * hazard + 0.30 * wind + 0.15 * surge)
        comm = 100 * (0.50 * hazard + 0.35 * wind + 0.15 * surge)
    elif peril == "flood":
        fema = _norm(_num(df, "raw_driver_fema_nfhl_zone"))
        compound = _norm(_num(df, "raw_driver_compound_flood_interaction"))
        coastal = _norm(_num(df, "raw_driver_coastal_flood_risk"))
        home = 100 * (0.50 * hazard + 0.25 * fema + 0.15 * compound + 0.10 * coastal)
        comm = 100 * (0.45 * hazard + 0.30 * fema + 0.15 * compound + 0.10 * coastal)
    elif peril == "wildfire":
        wui = _norm(_num(df, "raw_driver_wui_exposure"))
        fuel = _norm(_num(df, "raw_driver_landfire_flammability"))
        weather = _norm(_num(df, "raw_driver_fire_weather"))
        home = 100 * (0.45 * hazard + 0.25 * wui + 0.15 * fuel + 0.15 * weather)
        comm = 100 * (0.45 * hazard + 0.20 * wui + 0.20 * fuel + 0.15 * weather)
    elif peril == "hail":
        roof = _norm(_num(df, "raw_driver_roof_damage_probability"))
        size = _norm(_num(df, "raw_driver_1_in_100_hail_size"))
        home = 100 * (0.45 * hazard + 0.35 * roof + 0.20 * size)
        comm = 100 * (0.55 * hazard + 0.20 * roof + 0.25 * size)
    elif peril == "tornado":
        ef2 = _norm(_num(df, "raw_driver_ef2_annual_probability"))
        path = _norm(_num(df, "raw_driver_ef2_path_density"))
        home = 100 * (0.55 * hazard + 0.25 * ef2 + 0.20 * path)
        comm = 100 * (0.55 * hazard + 0.20 * ef2 + 0.25 * path)
    elif peril == "earthquake":
        pga = _norm(_num(df, "raw_driver_nshm_site_adjusted_pga"))
        design = _norm(_num(df, "raw_driver_design_pga"))
        home = 100 * (0.50 * hazard + 0.30 * pga + 0.20 * design)
        comm = 100 * (0.45 * hazard + 0.30 * pga + 0.25 * design)
    else:  # crime
        violent = _norm(_num(df, "raw_driver_violent_crime_rate"))
        property_rate = _norm(_num(df, "raw_driver_property_crime_rate"))
        cred = _norm(_num(df, "raw_driver_coverage_credibility"))
        home = 100 * (0.45 * hazard + 0.30 * property_rate + 0.15 * violent + 0.10 * cred)
        comm = 100 * (0.40 * hazard + 0.30 * violent + 0.20 * property_rate + 0.10 * cred)

    confidence_discount = (0.85 + 0.15 * conf).clip(0.85, 1.0)
    return {
        "homeowners": home.clip(0, 100) * confidence_discount,
        "commercial": comm.clip(0, 100) * confidence_discount,
    }


def _coverage_applicability(peril: str) -> str:
    return {
        "hurricane": "wind; coastal surge interaction is proxy-only",
        "flood": "flood; riverine/pluvial/coastal components separated where local data exists",
        "wildfire": "wildfire; property-specific defensible-space and protection data not included",
        "hail": "hail; roof-specific age/material not included",
        "tornado": "tornado; EF4+ retained review-only until credible",
        "earthquake": "earthquake; site/design proxies included, building-specific code compliance not included",
        "crime": "crime/theft/vandalism; coverage and participation credibility must be reviewed",
    }[peril]


def _mitigation_factors(peril: str) -> str:
    return {
        "hurricane": "opening protection; roof shape/attachment; wind-rated construction; elevation for coastal interaction",
        "flood": "first-floor elevation; flood vents; drainage; floodproofing; prior mitigation; NFIP/community data",
        "wildfire": "defensible space; ember-resistant vents; class A roof; fuel breaks; fire response access",
        "hail": "impact-resistant roof; roof age; roof geometry; covered parking; material class",
        "tornado": "roof-wall anchorage; safe room; construction type; design wind resistance",
        "earthquake": "seismic retrofit; soft-story mitigation; foundation anchorage; code era; liquefaction screening",
        "crime": "security systems; lighting; access control; occupancy; local patrol/protection; tenant controls",
    }[peril]


def _limitations(peril: str, flags: pd.Series) -> pd.Series:
    base = (
        "proxy_not_claim_calibrated; no proprietary exposure/claims; no property-specific construction, occupancy, "
        "limits, deductibles, or replacement cost; not a filed pricing indication"
    )
    extra = {
        "flood": "; flood terrain/HAND/impervious are local-data gated; review terrain flags for any incomplete cells",
        "tornado": "; EF4+ retained as review-only because local field is not credible for scoring",
        "crime": "; agency/county participation and fallback granularity must be reviewed",
        "wildfire": "; protection class, hydrant/fire-station response, parcel vegetation, and defensible space absent",
        "hurricane": "; surge is proxy-only and should be replaced with local surge/coastal flood layers",
        "earthquake": "; AK/HI/CONUS path and liquefaction/landslide proxies require expansion",
        "hail": "; roof age/material/class are proxy assumptions unless supplied by policy data",
    }[peril]
    def _one(f: str) -> str:
        text = base + extra
        if peril == "flood" and not any(token in f for token in ["hand_ft_not_populated", "impervious_pct_not_populated", "elevation_ft_not_populated", "dist_to_water_km_not_populated"]):
            text = base + "; flood terrain/HAND/impervious local artifacts populated at audit threshold"
        return text + (f"; hazard_flags={f}" if f and f != "ok" else "")

    return flags.fillna("").astype(str).map(_one)


def build_underwriting_peril(peril: str) -> pd.DataFrame:
    path = REPO_DIR / peril / "output" / f"h3_{peril}_scores_v4_level7.parquet"
    if not path.exists():
        raise FileNotFoundError(f"Missing {path}; build V4 hazard scores first")
    df = pd.read_parquet(path)
    out = _base(df, peril)
    scores = _line_scores(peril, df)
    out["vulnerability_score_homeowners"] = scores["homeowners"].round(1)
    out["vulnerability_score_commercial"] = scores["commercial"].round(1)
    out["loss_potential_proxy"] = (
        0.50 * _num(out, "hazard_score")
        + 0.30 * out["vulnerability_score_homeowners"]
        + 0.20 * out["vulnerability_score_commercial"]
    ).clip(0, 100).round(1)
    out["coverage_applicability"] = _coverage_applicability(peril)
    out["uncertainty_band"] = _uncertainty(out["confidence"])
    out["mitigation_factors"] = _mitigation_factors(peril)
    out["limitations"] = _limitations(peril, out.get("data_quality_flags", pd.Series("", index=out.index)))
    out["calibration_sources"] = "V4 local hazard drivers; public/proxy vulnerability assumptions; no proprietary claims"

    front = [
        "h3_cell", "h3_id", "resolution", "state", "county", "lat", "lon", "peril",
        "hazard_score", "score_percentile", "hazard_band",
        "vulnerability_score_homeowners", "vulnerability_score_commercial",
        "loss_potential_proxy", "coverage_applicability", "uncertainty_band",
        "confidence", "primary_driver", "driver_summary", "mitigation_factors",
        "limitations", "calibration_status", "claims_calibrated",
        "calibration_sources", "source_manifest_id", "hazard_model_version",
        "underwriting_model_version", "last_updated",
    ]
    return out[[c for c in front if c in out.columns]]


def build_and_write_underwriting_peril(peril: str) -> Path:
    out = build_underwriting_peril(peril)
    path = REPO_DIR / peril / "output" / f"h3_{peril}_underwriting_v4_level7.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    out.to_parquet(path, index=False)
    return path
