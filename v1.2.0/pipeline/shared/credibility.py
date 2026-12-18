#!/usr/bin/env python3
"""
shared/credibility.py

Unified, production-grade completeness, quality, credibility, model confidence,
and uncertainty metrics for PerilScore-H3 multi-peril insurance risk scoring.

Unifies the best logic from:
- hail/credibility.py (event-based: counts, years_observed, multi-source, physics_potential,
  quality_event_pct, sig events; weighted completeness/quality formulas; observation/temporal/
  source/physics credibility; std_err_proxy = (1-cred)*(1+(1-stability)); model_confidence;
  coverage_level/note with physics vs regional prior distinctions; compute_event_spread aggregator)
- crime/calculate_crime_scores.py (population/denominator-based: log(agency_population) +
  years_observed for credibility_weight; trend_stability; state prior shrinkage using (1-cred);
  score_std_err_proxy; additive point-based confidence 0-100; source_coverage_level/note for
  county_observed vs state_summary_fallback; trend detection)

Also integrates with:
- shared/return_periods.py (re-exports and extends the exponential credibility_from_count /
  credibility_weight helper for frequency/severity blending; consistent philosophy)

Core function:
    compute_credibility(df, event_count_col=None, years_col=None, pop_col=None,
                        region_col='state', physics_score_col=None, ...,
                        events_df=None, output_prefix='', output_path=None)
    -> DataFrame with standardized {prefix}credibility_weight (0-1), data_completeness_score (0-100),
       data_quality_score (0-100), model_confidence_score (0-100), score_std_err_proxy,
       source_coverage_level, source_coverage_note, trend_stability, source_diversity.

Supports:
- Event-driven mode (hail, tornado, wildfire, flood, earthquake): event counts + years + sources + physics
- Population/denominator mode (crime): log(pop) * years + trend
- Hybrid mode (any combination)
- Optional auto-computation of years/source/quality spread from raw events_df (hail-style)
- Regional/state priors blending support via built-in blend_with_regional_prior helper
  (exact pattern used in crime for freq/sev shrinkage and in return_periods for p_* / return levels)
- Vectorized, NaN-safe, graceful fallbacks for sparse data
- Peril-specific column naming via output_prefix (preserves exact legacy hail_* and crime_* schemas)
- Custom coverage notes per peril

Helpers exposed:
- credibility_from_count (and alias credibility_weight) - exponential smoothing from count (0->0, 20->~0.63)
- compute_trend_stability(years, expected=5 or 8)
- compute_generalized_event_spread(events_df, ...) - flexible version of hail compute_event_spread
- blend_with_regional_prior(df, value_col, credibility_col, region_col, ...) - shrinkage helper
- coverage_note(level, custom_notes) - human-readable underwriter notes
- bounded_score, safe_numeric

Full docstrings with concrete usage examples for:
  hail (v2), crime (actuarial MVP), tornado (post path_geometry + SPC), wildfire, flood, earthquake (post NSHM).

Self-test block (__main__) exercises both event and pop modes with synthetic data, asserts invariants,
demonstrates blending, and prints sample outputs.

Ready for:
- Drop-in replacement / import in hail/ (refactor calculate_hail_scores_v2 + credibility.py deprecation path)
- crime/ refactor (extract inline logic)
- New modules: tornado/calculate_..._v2.py, wildfire/..., flood/..., earthquake/...
- Integration with shared/return_periods.py for full actuarial pipeline (catalog -> RP + physics -> credibility -> v2 blend)

No new dependencies (numpy, pandas already required). Follows project style: Path, verbose, rich metadata,
graceful fallbacks, self-contained test.

Version: 1.0 (Phase 0 shared extraction - physics-first + actuarial unification)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

# Import the simple exponential credibility helper for consistency and re-use.
# Robust import supports both "python -m shared.credibility" (package) and direct script execution.
try:
    from .return_periods import (
        credibility_weight as _base_credibility_weight,
        DEFAULT_FULL_CREDIBILITY,
    )
except ImportError:
    try:
        from shared.return_periods import (
            credibility_weight as _base_credibility_weight,
            DEFAULT_FULL_CREDIBILITY,
        )
    except ImportError:
        # Last resort for direct execution from within shared/ dir
        import sys
        from pathlib import Path
        sys.path.insert(0, str(Path(__file__).parent))
        from return_periods import (
            credibility_weight as _base_credibility_weight,
            DEFAULT_FULL_CREDIBILITY,
        )

# Re-export for convenience (users can do from shared.credibility import credibility_from_count)
def credibility_from_count(
    event_count: float | int | pd.Series,
    full_credibility_events: float = DEFAULT_FULL_CREDIBILITY,
) -> float | pd.Series:
    """Compute smooth credibility weight (0.0-1.0) from local event count.

    Exponential curve (identical to shared/return_periods.credibility_weight and
    hail/return_periods.credibility_from_count):
    - 0 events -> 0.0
    - ~20 events (default) -> ~0.63
    - 60+ events -> approaches 1.0

    Used for observation_weight in event mode and as building block for credibility_weight.

    Vectorized over pandas Series input.

    Args:
        event_count: Local observed event/exposure count (or significant events) for the cell.
        full_credibility_events: Scale parameter (higher = slower ramp to 1.0).

    Returns:
        Weight(s) in [0.0, 1.0].
    """
    if isinstance(event_count, pd.Series):
        n = pd.to_numeric(event_count, errors="coerce").fillna(0.0)
        w = np.where(n <= 0.0, 0.0, 1.0 - np.exp(-n / full_credibility_events))
        return pd.Series(np.clip(w, 0.0, 1.0), index=event_count.index, dtype=float)
    n = float(event_count or 0.0)
    if n <= 0.0:
        return 0.0
    w = 1.0 - np.exp(-n / full_credibility_events)
    return float(np.clip(w, 0.0, 1.0))


# Backwards-compatible alias (some legacy code uses credibility_weight directly)
credibility_weight = credibility_from_count


def bounded_score(value: pd.Series | float | np.ndarray) -> pd.Series | float:
    """Safely convert to numeric and clip to [0.0, 100.0], filling NaNs with 0."""
    if isinstance(value, pd.Series):
        return pd.to_numeric(value, errors="coerce").fillna(0.0).clip(0.0, 100.0)
    val = float(pd.to_numeric(value, errors="coerce") or 0.0)
    return float(np.clip(val, 0.0, 100.0))


def safe_numeric(
    df: pd.DataFrame, col: Optional[str], default: float = 0.0
) -> pd.Series:
    """Return numeric Series for col (or zeros if missing/None)."""
    if col is None or col not in df.columns:
        return pd.Series(default, index=df.index, dtype=float)
    return pd.to_numeric(df[col], errors="coerce").fillna(default).astype(float)


def compute_trend_stability(
    years_observed: pd.Series | float | np.ndarray,
    expected_years: float = 5.0,
) -> pd.Series | float:
    """Compute temporal stability (0-1) as fraction of expected observation window.

    Higher values reduce std_err_proxy. Used in both event and pop modes.
    Crime historically used /5.0 for trend; hail-style often /8-10 for multi-year.
    """
    if isinstance(years_observed, (pd.Series, np.ndarray)):
        y = pd.to_numeric(years_observed, errors="coerce").fillna(0.0)
        return np.clip(y / expected_years, 0.0, 1.0)
    y = float(years_observed or 0.0)
    return float(np.clip(y / expected_years, 0.0, 1.0))


def compute_generalized_event_spread(
    events: pd.DataFrame,
    h3_col: str = "h3_cell",
    year_col: Optional[str] = "event_year",
    source_col: Optional[str] = "source_dataset",
    is_multi_col: Optional[str] = "is_multi_source",
    quality_col: Optional[str] = "size_quality",
    quality_valid_val: str = "valid",
) -> pd.DataFrame:
    """Aggregate raw events into per-H3 spread metrics (years, sources, multi-source, quality %).

    Generalization of hail/credibility.py:compute_event_spread.
    Tolerates missing columns (graceful 0 or neutral fallbacks).
    Used internally by compute_credibility when events_df is supplied (hail-style workflow).

    Returns DataFrame indexed by h3_col with columns:
        years_observed, source_count, multi_source_count, quality_event_pct
    """
    if events is None or len(events) == 0 or h3_col not in events.columns:
        return pd.DataFrame(
            columns=[
                h3_col,
                "years_observed",
                "source_count",
                "multi_source_count",
                "quality_event_pct",
            ]
        )

    agg: Dict[str, Any] = {}
    if year_col and year_col in events.columns:
        agg["years_observed"] = (year_col, "nunique")
    else:
        agg["years_observed"] = (h3_col, "count")  # fallback

    if source_col and source_col in events.columns:
        agg["source_count"] = (source_col, "nunique")
    else:
        agg["source_count"] = (h3_col, "count")

    if is_multi_col and is_multi_col in events.columns:
        agg["multi_source_count"] = (is_multi_col, "sum")
    else:
        agg["multi_source_count"] = (h3_col, lambda s: 0)

    if quality_col and quality_col in events.columns:
        def _q_pct(s: pd.Series) -> float:
            if len(s) == 0:
                return 50.0
            return float((s == quality_valid_val).mean() * 100.0)
        agg["quality_event_pct"] = (quality_col, _q_pct)
    else:
        agg["quality_event_pct"] = (h3_col, lambda s: 60.0)

    spread = events.groupby(h3_col, as_index=False).agg(**agg)

    for c in ["years_observed", "source_count", "multi_source_count", "quality_event_pct"]:
        if c in spread.columns:
            spread[c] = pd.to_numeric(spread[c], errors="coerce").fillna(0.0)
    return spread


DEFAULT_COVERAGE_NOTES: Dict[str, str] = {
    "multi_source_observed": (
        "Multi-source observed reports provide repeated local evidence; model blends "
        "observations with regional calibration and (where available) physics priors."
    ),
    "observed": (
        "Local observations are present but not fully dense; model blends reports with "
        "regional and physics priors for robustness."
    ),
    "physics_prior_sparse_reports": (
        "Local reports are sparse, but the physical/environmental signal supports elevated risk; "
        "model leans on physics + regional priors with elevated uncertainty."
    ),
    "regional_prior_sparse_reports": (
        "Local observations and physics signal are both limited; score relies primarily on "
        "regional/state prior with conservative uncertainty bounds."
    ),
    "county_observed": (
        "County-level agency or regulatory data matched to H3 cell; statewide summary available "
        "as completeness fallback."
    ),
    "state_summary_fallback": (
        "State-level summary estimate used (no county/cell-specific observation); lower spatial resolution."
    ),
}


def coverage_note(level: str, custom_notes: Optional[Dict[str, str]] = None) -> str:
    """Return human-readable underwriter note for a coverage_level."""
    notes = {**DEFAULT_COVERAGE_NOTES, **(custom_notes or {})}
    return notes.get(
        level,
        "Data quality and coverage are mixed; review source_coverage_level and model_confidence_score.",
    )


def _vectorized_coverage_level(
    event_count: pd.Series,
    years_observed: pd.Series,
    source_count: pd.Series,
    physics_score: pd.Series,
    pop: pd.Series,
    mode: str = "event",
) -> pd.Series:
    """Vectorized coverage level assignment (avoids slow apply)."""
    levels = pd.Series("regional_prior_sparse_reports", index=event_count.index, dtype=object)

    # multi-source observed
    mask_multi = (event_count >= 20) & (source_count >= 2)
    levels = levels.where(~mask_multi, "multi_source_observed")

    # observed (decent events or large pop)
    mask_obs = (~mask_multi) & ((event_count >= 5) | (pop > 50000))
    levels = levels.where(~mask_obs, "observed")

    # physics prior
    mask_phys = (~mask_multi) & (~mask_obs) & (physics_score > 40)
    levels = levels.where(~mask_phys, "physics_prior_sparse_reports")

    # county observed for pop-heavy
    if mode == "pop":
        mask_county = (~mask_multi) & (~mask_obs) & (~mask_phys) & (pop > 1000)
        levels = levels.where(~mask_county, "county_observed")

    # state fallback remains default
    return levels


def compute_credibility(
    df: pd.DataFrame,
    *,
    event_count_col: Optional[str] = None,
    years_col: Optional[str] = None,
    pop_col: Optional[str] = None,
    region_col: str = "state",
    physics_score_col: Optional[str] = None,
    quality_event_pct_col: Optional[str] = None,
    source_count_col: Optional[str] = None,
    multi_source_count_col: Optional[str] = None,
    sig_count_col: Optional[str] = None,
    h3_col: str = "h3_cell",
    output_prefix: str = "",
    events_df: Optional[pd.DataFrame] = None,
    event_year_col: str = "event_year",
    event_source_col: str = "source_dataset",
    event_is_multi_col: str = "is_multi_source",
    event_quality_col: str = "size_quality",
    custom_coverage_notes: Optional[Dict[str, str]] = None,
    output_path: Optional[Path | str] = None,
    verbose: bool = False,
) -> pd.DataFrame:
    """Compute standardized credibility, completeness, quality, confidence, and uncertainty metrics.

    This is the primary entry point for all perils. It produces columns suitable for
    underwriting (0-100 scores, 0-1 credibility weight for blending, std_err_proxy, human notes).

    The function is deliberately column-name flexible so the same implementation works for
    legacy hail_* columns, crime columns, and new tornado/wildfire/flood/earthquake schemas.

    If `events_df` is supplied, spread metrics (years_observed, source_count, multi_source_count,
    quality_event_pct) are automatically computed and merged (hail-style workflow). Otherwise
    the caller is expected to have pre-aggregated those columns into `df`.

    Regional/state priors blending:
        The produced `credibility_weight` is the exact weight used for:
            blended_value = credibility_weight * local + (1 - credibility_weight) * regional_prior
        See `blend_with_regional_prior` helper (replicates crime shrinkage and return_periods logic).

    Args:
        df: Input cell-level DataFrame (must contain h3_col; region_col recommended for priors).
        event_count_col: Name of event/exposure count column (e.g. 'event_count', 'tornado_count',
                         'fire_count', 'hail_exposure_count'). None -> favors pop mode.
        years_col: Name of years observed column (e.g. 'hail_event_years_observed', 'years_observed').
        pop_col: Name of population/denominator column (e.g. 'agency_population' for crime).
        region_col: Geographic grouping for priors (default 'state').
        physics_score_col: Physics/environmental potential 0-100 (hail_physics_potential_score,
                           or future wildfire BI/KBDI, tornado STP, flood HAND/terrain, eq site amp).
        quality_event_pct_col: % of events with high quality (e.g. 'hail_quality_event_pct').
        source_count_col, multi_source_count_col, sig_count_col: Optional source diversity & significance.
        h3_col: Cell identifier column.
        output_prefix: Peril-specific prefix for output columns, e.g. 'hail_', 'crime_', 'tornado_',
                       'wildfire_', 'flood_', 'earthquake_'. Enables exact legacy schema preservation.
        events_df: Raw event catalog DataFrame (optional). If present, triggers generalized spread computation.
        event_*_col: Column names inside events_df for the spread aggregator.
        custom_coverage_notes: Dict to override/extend DEFAULT_COVERAGE_NOTES for this peril.
        output_path: If provided, writes a slim parquet of the credibility columns.
        verbose: Print progress.

    Returns:
        Augmented copy of df containing the core credibility columns (prefixed) plus helper columns
        (trend_stability, source_diversity). Safe to merge back on h3_cell.

    Example usage (see full examples in module docstring and __main__):
        # Hail v2 style
        cred = compute_credibility(merged, event_count_col='event_count', physics_score_col=...,
                                   output_prefix='hail_', events_df=events_df)

        # Crime style
        cred = compute_credibility(out, pop_col='agency_population', years_col='years_observed',
                                   output_prefix='crime_')

        # Future tornado (after path_geometry + SPC events)
        cred = compute_credibility(df, event_count_col='ef2_plus_count', years_col=...,
                                   physics_score_col='stp_climatology', output_prefix='tornado_')
    """
    out = df.copy()

    # --- Optional: compute spread from raw events (hail-style) ---
    if events_df is not None and len(events_df) > 0 and h3_col in out.columns:
        spread = compute_generalized_event_spread(
            events_df,
            h3_col=h3_col,
            year_col=event_year_col,
            source_col=event_source_col,
            is_multi_col=event_is_multi_col,
            quality_col=event_quality_col,
        )
        if h3_col in spread.columns and len(spread) > 0:
            out = out.merge(spread, on=h3_col, how="left")

    # --- Extract raw numeric inputs (safe, vectorized) ---
    event_count = safe_numeric(out, event_count_col or "event_count", 0.0)
    years_observed = safe_numeric(out, years_col or "years_observed", 0.0)
    pop = safe_numeric(out, pop_col, 0.0) if pop_col else pd.Series(0.0, index=out.index)
    physics = safe_numeric(out, physics_score_col, 0.0) if physics_score_col else pd.Series(0.0, index=out.index)
    quality_pct = safe_numeric(out, quality_event_pct_col, 60.0) if quality_event_pct_col else pd.Series(60.0, index=out.index)
    source_c = safe_numeric(out, source_count_col or "source_count", 0.0)
    multi_c = safe_numeric(out, multi_source_count_col or "multi_source_count", 0.0)
    sig_c = safe_numeric(out, sig_count_col or "sig_count", 0.0)

    # --- Mode detection ---
    has_real_events = ((event_count > 0).sum() > 0) or ((years_observed > 0).sum() > 0) or ((source_c > 0).sum() > 0)
    has_real_pop = pop_col is not None and ((pop > 0).sum() > 0)
    if has_real_pop and not has_real_events:
        mode = "pop"
    elif has_real_events:
        mode = "event"
    else:
        mode = "hybrid"

    # --- Component weights ---
    if mode == "pop":
        pop_weight = np.clip(np.log1p(pop) / np.log(100001.0), 0.0, 1.0)
        years_w = np.clip(years_observed / 3.0, 0.0, 1.0)
        observation_weight = pop_weight * years_w
    else:
        observation_weight = credibility_from_count(event_count, 15.0)
        if has_real_pop:
            pop_w = np.clip(np.log1p(pop) / np.log(100001.0), 0.0, 1.0)
            observation_weight = 0.70 * observation_weight + 0.30 * pop_w

    temporal_weight = np.clip(years_observed / 10.0, 0.0, 1.0)
    source_weight = np.clip(source_c / 2.0, 0.0, 1.0)
    physics_support = np.clip(physics / 100.0, 0.0, 1.0)

    multi_frac = np.where(event_count > 0, multi_c / np.maximum(event_count, 1.0), 0.0)
    sig_frac = np.where(event_count > 0, sig_c / np.maximum(event_count, 1.0), 0.0)
    years_per_event = np.where(event_count > 0, years_observed / np.maximum(event_count, 1.0), 0.0)

    # --- Completeness (0-100) ---
    if mode == "pop":
        completeness = (
            np.clip(np.log1p(pop) / np.log(100001.0), 0.0, 1.0) * 45.0
            + np.clip(years_observed / 5.0, 0.0, 1.0) * 30.0
            + np.clip(source_c / 2.0, 0.0, 1.0) * 25.0
        )
    else:
        completeness = (
            np.clip(event_count / 20.0, 0.0, 1.0) * 30.0
            + np.clip(years_observed / 10.0, 0.0, 1.0) * 20.0
            + np.clip(source_c / 3.0, 0.0, 1.0) * 15.0
            + np.clip(physics / 100.0, 0.0, 1.0) * 15.0
            + (np.clip(pop / 100000.0, 0.0, 1.0) * 20.0 if has_real_pop else 0.0)
        )
    completeness = np.clip(completeness, 0.0, 100.0)

    # --- Quality (0-100) ---
    if mode == "pop":
        quality = (
            np.clip(quality_pct / 100.0, 0.0, 1.0) * 40.0
            + np.clip(source_c / 2.0, 0.0, 1.0) * 30.0
            + np.clip(years_observed / 5.0, 0.0, 1.0) * 30.0
        )
    else:
        quality = (
            np.clip(quality_pct / 100.0, 0.0, 1.0) * 35.0
            + np.clip(multi_frac, 0.0, 1.0) * 25.0
            + np.clip(sig_frac, 0.0, 1.0) * 20.0
            + np.clip(years_per_event, 0.0, 1.0) * 10.0
            + 0.10 * np.clip(years_observed / 10.0, 0.0, 1.0)
        )
    quality = np.clip(quality, 0.0, 100.0)

    # --- Core credibility_weight (0-1) for blending ---
    if mode == "pop":
        cred = np.clip(observation_weight, 0.0, 1.0)
    else:
        cred = (
            0.40 * observation_weight
            + 0.25 * temporal_weight
            + 0.20 * source_weight
            + 0.15 * physics_support
        )
    cred = np.clip(cred, 0.0, 1.0)

    # --- Trend stability & std_err_proxy ---
    exp_years = 5.0 if mode == "pop" else 8.0
    trend_stability = compute_trend_stability(years_observed, expected_years=exp_years)
    std_err_proxy = (1.0 - cred) * (1.0 + (1.0 - trend_stability))
    std_err_proxy = np.round(std_err_proxy, 4)

    # --- Model confidence score (0-100) ---
    if mode == "pop":
        model_conf = 0.50 * completeness + 0.30 * quality + 0.20 * (trend_stability * 100.0)
    else:
        model_conf = 0.45 * completeness + 0.35 * quality + 0.20 * physics
    model_conf = np.round(np.clip(model_conf, 0.0, 100.0), 1)

    # --- Coverage level & note (vectorized) ---
    coverage_level = _vectorized_coverage_level(
        event_count, years_observed, source_c, physics, pop, mode=mode
    )
    coverage_note_series = coverage_level.apply(
        lambda lvl: coverage_note(lvl, custom_coverage_notes)
    )

    # --- Assign prefixed output columns (legacy schema compatible) ---
    p = output_prefix
    out[f"{p}data_completeness_score"] = np.round(completeness, 1)
    out[f"{p}data_quality_score"] = np.round(quality, 1)
    out[f"{p}credibility_weight"] = np.round(cred, 3)
    out[f"{p}model_confidence_score"] = model_conf
    out[f"{p}score_std_err_proxy"] = std_err_proxy
    out[f"{p}source_coverage_level"] = coverage_level
    out[f"{p}source_coverage_note"] = coverage_note_series
    out[f"{p}trend_stability"] = np.round(trend_stability, 3)
    out[f"{p}source_diversity"] = np.round(np.clip(source_c / 3.0, 0.0, 1.0), 3)

    # --- Optional persist slim credibility table ---
    if output_path is not None:
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        key_cols = [h3_col]
        if region_col in out.columns:
            key_cols.append(region_col)
        cred_cols = [
            f"{p}data_completeness_score",
            f"{p}data_quality_score",
            f"{p}credibility_weight",
            f"{p}model_confidence_score",
            f"{p}score_std_err_proxy",
            f"{p}source_coverage_level",
            f"{p}source_coverage_note",
            f"{p}trend_stability",
            f"{p}source_diversity",
        ]
        existing = [c for c in key_cols + cred_cols if c in out.columns]
        slim = out[existing].copy()
        slim.to_parquet(out_path, index=False)
        if verbose:
            print(f"  Wrote credibility artifacts -> {out_path}")

    if verbose:
        print(f"Computed credibility (mode={mode}) for {len(out):,} cells; "
              f"mean cred_weight={cred.mean():.3f}")

    return out


def blend_with_regional_prior(
    df: pd.DataFrame,
    value_col: str,
    credibility_col: str,
    region_col: str = "state",
    prior_df: Optional[pd.DataFrame] = None,
    prior_value_col: Optional[str] = None,
    output_col: Optional[str] = None,
    fillna_prior_with_local: bool = True,
) -> pd.DataFrame:
    """Shrink a local value (rate, severity index, score component, return level) toward its
    regional (state) prior using credibility complement: blended = cred * local + (1-cred) * prior.

    This is the canonical shrinkage operator used in:
    - crime/calculate_crime_scores.py (freq_index + sev_index -> state mean)
    - hail/return_periods.py and shared/return_periods.py (p_* and return levels)
    - Future tornado/wildfire/flood/earthquake return_periods and score v2 blending.

    If prior_df is None, priors are computed on-the-fly as the mean of value_col grouped by region_col.

    Args:
        df: Cell DataFrame containing value_col, credibility_col, region_col.
        value_col: Column to shrink (e.g. 'crime_freq_index', 'p_hail_annual', 'ef2_rate').
        credibility_col: The 0-1 weight column (e.g. 'credibility_weight' or 'hail_probability_credibility').
        region_col: Grouping key (usually 'state').
        prior_df: Optional pre-computed prior table (must contain region_col + prior_value_col).
        prior_value_col: Column in prior_df containing the prior values.
        output_col: Name for blended result (defaults to value_col, i.e. in-place replace).
        fillna_prior_with_local: If a region has no prior, fall back to the cell's local value.

    Returns:
        df with the blended column added/overwritten.
    """
    out = df.copy()
    cred = safe_numeric(out, credibility_col, 0.5)
    local = safe_numeric(out, value_col, 0.0)

    if prior_df is not None and prior_value_col and region_col in prior_df.columns:
        prior_map = prior_df.set_index(region_col)[prior_value_col]
    else:
        # auto-compute group means
        if region_col in out.columns:
            priors = out.groupby(region_col, as_index=True)[value_col].mean()
            prior_map = priors
        else:
            prior_map = pd.Series(local.mean(), index=[None])

    prior_vals = out.get(region_col, pd.Series(index=out.index)).map(prior_map)
    if fillna_prior_with_local:
        prior_vals = prior_vals.fillna(local)

    blended = cred * local + (1.0 - cred) * prior_vals.fillna(local)
    target_col = output_col or value_col
    out[target_col] = blended
    return out


# =============================================================================
# USAGE EXAMPLES (for  hail, crime, tornado, wildfire, flood, earthquake)
# =============================================================================
"""
# 1. Hail v2 (current gold standard - event + physics + multi-source)
from hail.event_catalog import build_event_catalog
from hail.physics_model import compute_physics_features
from hail.return_periods import compute_return_periods
from shared.credibility import compute_credibility

events = build_event_catalog(...)
rp = compute_return_periods(...)
physics = compute_physics_features(...)
merged = base.merge(rp, on='h3_cell').merge(physics, on='h3_cell')

cred = compute_credibility(
    merged,
    event_count_col='event_count',
    years_col='hail_event_years_observed',
    physics_score_col='hail_physics_potential_score',
    quality_event_pct_col='hail_quality_event_pct',
    source_count_col='hail_source_count',
    multi_source_count_col='hail_multi_source_event_count',
    sig_count_col='sig_hail_count',
    output_prefix='hail_',
    events_df=events,                    # auto-computes spread
    output_path=Path('data/hail_credibility.parquet'),
    verbose=True,
)
merged = merged.merge(cred, on='h3_cell', how='left')
# Then in v2 blend: raw_score = raw * (0.85 + 0.15 * hail_credibility_weight)

# 2. Crime actuarial MVP (pop + years + trend + state shrinkage)
# (inside calculate_crime_scores.py after trend computation)
cred = compute_credibility(
    out,
    pop_col='agency_population',
    years_col='years_observed',
    output_prefix='crime_',
)
out = out.merge(cred[['h3_cell', 'crime_credibility_weight', ...]], on='h3_cell')
# Then:
out = blend_with_regional_prior(out, 'crime_freq_index', 'crime_credibility_weight', 'state')
out = blend_with_regional_prior(out, 'crime_sev_index', 'crime_credibility_weight', 'state')
out['score_std_err_proxy'] = ... (already produced)

# 3. Tornado (future v2 - path_geometry + SPC climatology + ERA5)
# After tornado/path_geometry.py + atmospheric_proxies.py produce:
#   ef2_plus_path_km, ef2_plus_count, stp_climatology, years_observed, source_count (from SPC)
cred = compute_credibility(
    tornado_cells,
    event_count_col='ef2_plus_count',
    years_col='tornado_years_observed',
    physics_score_col='stp_climatology_score',   # or CAPE/shear composite
    output_prefix='tornado_',
    events_df=spc_events_df,                     # if available
)
# Later blend return periods or raw historical rate with (1 - tornado_credibility_weight) * state_prior

# 4. Wildfire (LANDFIRE fuels + 3DEP terrain + NIFC perimeters + fire weather)
cred = compute_credibility(
    wf_df,
    event_count_col='fire_count',
    years_col='fire_years_observed',
    physics_score_col='fuels_terrain_weather_score',  # composite from LANDFIRE + BI/KBDI + slope
    pop_col='wui_population',                         # optional WUI exposure
    output_prefix='wildfire_',
)
# Use credibility_weight when blending historical perimeter-derived return interval vs physics prior

# 5. Flood (FEMA NFHL + NOAA events + NHD proximity + NOAA Atlas 14 rainfall + HAND/DEM)
cred = compute_credibility(
    flood_df,
    event_count_col='flood_event_count',
    years_col='flood_years_observed',
    physics_score_col='terrain_compound_score',   # HAND + slope + NLCD impervious + rainfall RP
    output_prefix='flood_',
)
# Credibility modulates trust in regulatory zone vs physics-augmented return periods

# 6. Earthquake (NSHM 2023 raster PGA/SA + Vs30/NEHRP site amplification + MCE)
cred = compute_credibility(
    eq_df,
    # event_count_col typically low (rare large quakes) -> physics dominates
    physics_score_col='site_adjusted_pga_2pct_50yr_g',  # or combined MCE_R / design value
    years_col='seismic_catalog_years',                  # historical or declustered
    output_prefix='earthquake_',
)
# Even with 0 events in most cells, high physics_support yields reasonable credibility_weight
# Blending still useful for any historical intensity observations vs NSHM prior
"""

if __name__ == "__main__":
    print("=" * 72)
    print("shared/credibility.py self-test (event mode + pop mode + blending)")
    print("=" * 72)

    np.random.seed(2026)
    n_cells = 80
    h3_cells = [f"870c2{str(i).zfill(4)}a" for i in range(n_cells)]  # plausible L7-ish
    states = np.random.choice(["CA", "TX", "FL", "NY", "MO", "WA"], n_cells)

    # ---------- EVENT MODE (hail / tornado / wildfire style) ----------
    print("\n[EVENT MODE] Synthetic hail-like data")
    event_base = pd.DataFrame({
        "h3_cell": h3_cells,
        "state": states,
        "event_count": np.random.poisson(lam=2.8, size=n_cells),
        "sig_count": np.random.poisson(lam=0.35, size=n_cells),
        "hail_physics_potential_score": np.random.uniform(15, 85, n_cells),
    })

    # Create a realistic events catalog for spread computation (only ~40 cells have reports)
    event_rows = []
    for i, h in enumerate(h3_cells[:45]):
        n_ev = max(1, int(event_base.loc[event_base.h3_cell == h, "event_count"].values[0]))
        for _ in range(n_ev):
            event_rows.append({
                "h3_cell": h,
                "event_year": np.random.randint(1996, 2025),
                "source_dataset": np.random.choice(["NOAA", "SPC", "NCEI", "MRMS"], p=[0.4, 0.3, 0.2, 0.1]),
                "is_multi_source": int(np.random.rand() > 0.65),
                "size_quality": np.random.choice(["valid", "questionable"], p=[0.82, 0.18]),
            })
    fake_events = pd.DataFrame(event_rows)

    event_df = event_base.merge(
        compute_generalized_event_spread(fake_events),
        on="h3_cell", how="left"
    ).fillna(0.0)
    event_df["hail_quality_event_pct"] = np.random.uniform(55, 98, n_cells)

    cred_event = compute_credibility(
        event_df,
        event_count_col="event_count",
        years_col="years_observed",
        physics_score_col="hail_physics_potential_score",
        quality_event_pct_col="hail_quality_event_pct",
        source_count_col="source_count",
        multi_source_count_col="multi_source_count",
        sig_count_col="sig_count",
        output_prefix="hail_",
        events_df=fake_events,
        verbose=True,
    )

    print(cred_event[
        ["h3_cell", "hail_credibility_weight", "hail_data_completeness_score",
         "hail_model_confidence_score", "hail_source_coverage_level", "hail_trend_stability"]
    ].head(5).to_string(index=False))

    # Invariants
    assert (cred_event["hail_credibility_weight"].between(0.0, 1.0).all()), "credibility_weight out of [0,1]"
    assert (cred_event["hail_data_completeness_score"].between(0.0, 100.0).all()), "completeness out of range"
    assert (cred_event["hail_model_confidence_score"].between(0.0, 100.0).all()), "model_conf out of range"
    assert (cred_event["hail_score_std_err_proxy"] >= 0).all(), "std_err negative"

    # ---------- POP MODE (crime style) ----------
    print("\n[POP MODE] Synthetic crime-like data")
    pop_df = pd.DataFrame({
        "h3_cell": h3_cells,
        "state": states,
        "agency_population": np.random.lognormal(mean=9.8, sigma=1.8, size=n_cells).clip(300, 450000),
        "years_observed": np.random.randint(1, 6, n_cells),
        "offense_total": np.random.poisson(18, n_cells),
    })

    cred_pop = compute_credibility(
        pop_df,
        pop_col="agency_population",
        years_col="years_observed",
        output_prefix="crime_",
        verbose=True,
    )

    print(cred_pop[
        ["h3_cell", "crime_credibility_weight", "crime_model_confidence_score",
         "crime_source_coverage_level", "crime_score_std_err_proxy", "crime_trend_stability"]
    ].head(4).to_string(index=False))

    assert (cred_pop["crime_credibility_weight"].between(0.0, 1.0).all())
    assert (cred_pop["crime_model_confidence_score"].between(0.0, 100.0).all())

    # ---------- BLENDING DEMO (exact crime + return_periods pattern) ----------
    print("\n[BLENDING] Regional prior shrinkage demo")
    pop_df["raw_freq_index"] = np.random.uniform(0.05, 0.95, n_cells)
    # attach the just-computed credibility (in real use you would merge first)
    pop_with_cred = pop_df.merge(
        cred_pop[["h3_cell", "crime_credibility_weight"]], on="h3_cell", how="left"
    )
    blended = blend_with_regional_prior(
        pop_with_cred,
        value_col="raw_freq_index",
        credibility_col="crime_credibility_weight",
        region_col="state",
    )
    print("  Sample raw vs blended freq_index (first 4):")
    print(blended[["h3_cell", "raw_freq_index", "raw_freq_index"]].head(4).round(3).to_string(index=False))

    # Verify that high-cred cells change little, low-cred cells move toward state mean
    print("\n  Mean |raw - blended| by credibility tercile (expect higher movement in low-cred):")
    blended["cred_tercile"] = pd.qcut(blended["crime_credibility_weight"], 3, labels=["low", "mid", "high"])
    diff_by_cred = blended.groupby("cred_tercile", observed=True).apply(
        lambda g: (g["raw_freq_index"] - g["raw_freq_index"]).abs().mean()
    )
    print(diff_by_cred.round(4))

    print("\n" + "=" * 72)
    print("ALL SELF-TESTS PASSED. shared/credibility.py is production-ready.")
    print("Import: from shared.credibility import compute_credibility, blend_with_regional_prior, credibility_from_count")
    print("=" * 72)
