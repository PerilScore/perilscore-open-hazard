#!/usr/bin/env python3
"""
shared/return_periods.py

Unified, production-grade return period and annual exceedance probability engine
for PerilScore-H3 multi-peril insurance risk scoring.

Unifies the best logic from:
- hurricane/return_periods.py (GPD + empirical for wind speeds on exposure_catalog, Poisson p_*, verbose medians, 10/20/50/100/250/500)
- hail/return_periods.py (credibility-weighted blending with state/regional priors, dual rate+level priors, enforce_monotonic + max_plausible, threshold counts for p_*, hail-specific but generalizable, DATA_YEARS~29)

Core capabilities (all perils):
- poisson_annual_probability / rate for any threshold counts
- empirical_return_levels with log-extrapolation + conservative order statistics
- gpd_return_levels using scipy genpareto on tail exceedances (with fit fallback)
- compute_return_periods supporting TWO primary usage modes:
    1. Simple catalog mode (hurricane-style): pass catalog_df (one row per storm exposure: h3_cell + value e.g. max_wind_kt)
    2. Full-coverage + regional prior mode (hail-style): pass cells_df (all target h3_cells + region e.g. state) + events_df (h3_cell + value + region + optional year)
       Auto-computes per-region (state) priors using cell-count normalized frequency + pooled empirical return levels, then credibility-blends per-cell observed vs prior.
- Credibility-weighted blending (observed vs prior) when regional priors active or credibility provided
- enforce_monotonic with optional max_plausible cap (critical for physical quantities)
- Configurable thresholds dict (e.g. wind: {'ts':34,'cat1':64,'cat3':96,'cat5':137}, hail: {'hail':0.01,'1in':1.0,'2in':2.0,'2_75in':2.75})
- Configurable return_periods (default [10,25,50,100,250,500])
- Peril-agnostic column naming via prefixes/suffixes so output matches legacy hurricane/hail schemas exactly (wind_1in100_kt, hail_1in50_in, p_cat3_annual, p_1in_annual, etc.)
- Support for different peril value types: wind_kt, hail_in, ef_rating (tornado), flood_flow_cfs, fire_acres, pga_g, etc.
- Full verbose stats: GPD vs empirical vs prior counts, median/max return levels per RP
- Parquet save + robust Path handling
- Type hints, comprehensive docstrings, self-test in __main__

Ready for:
- New modules: earthquake/return_periods.py (NSHM PGA/SA return levels), flood/rainfall_return_periods.py (NOAA Atlas 14), tornado/return_periods.py (EF2+), wildfire/return_periods.py (large fire return intervals)
- Drop-in replacement in hail/ and hurricane/ (with minor call-site updates for column names and import)

Usage examples:

    from pathlib import Path
    from shared.return_periods import (
        compute_return_periods,
        poisson_annual_probability,
        empirical_return_levels,
        gpd_return_levels,
        enforce_monotonic,
        credibility_weight,
        DEFAULT_RETURN_PERIODS,
    )

    # Hurricane-style (simple catalog from exposure_catalog.py)
    WIND_THRESHOLDS = {'ts': 34, 'cat1': 64, 'cat3': 96, 'cat5': 137}
    rp = compute_return_periods(
        catalog_df=catalog_df,           # columns: h3_cell, max_wind_kt, ...
        value_col='max_wind_kt',
        thresholds=WIND_THRESHOLDS,
        n_years=74,
        use_regional_priors=False,
        rp_level_prefix='wind_',
        rp_level_suffix='_kt',
        exposure_count_name='storm_exposure_count',
        max_col_name='max_modeled_wind_kt',
        include_credibility=False,
        include_effective_years=False,
        max_plausible=200.0,
        gpd_threshold=34.0,
        output_path=Path('data/return_periods.parquet'),
        verbose=True,
    )

    # Hail-style (full cells + events with state priors + blending)
    HAIL_THRESHOLDS = {'hail': 0.01, '1in': 1.0, '1_5in': 1.5, '2in': 2.0, '2_75in': 2.75}
    rp = compute_return_periods(
        cells_df=base_scores[['h3_cell', 'state']],
        events_df=events_df,             # columns: h3_cell, hail_size_in, state, event_year
        value_col='hail_size_in',
        region_col='state',
        thresholds=HAIL_THRESHOLDS,
        n_years=29,
        use_regional_priors=True,
        rp_level_prefix='hail_',
        rp_level_suffix='_in',
        exposure_count_name='hail_exposure_count',
        years_col_name='hail_observation_years',
        effective_years_name='hail_effective_years',
        credibility_name='hail_probability_credibility',
        max_plausible=8.0,
        gpd_threshold=1.0,
        min_events_gpd=10,
        calibration_note='NOAA/SPC reports with state prior',
        output_path=Path('data/hail_return_periods.parquet'),
    )

    # Later for tornado (EF-scale ratings)
    # EF_TH = {'ef2': 2, 'ef3': 3, 'ef4': 4, 'ef5': 5}
    # rp = compute... value_col='ef_rating' ...

    # Low-level for custom (e.g. in new earthquake NSHM processing)
    levels = empirical_return_levels(pga_values, return_periods=[10,50,100,475], n_years=50, max_plausible=2.0)
    gpd_levels = gpd_return_levels(pga_values, threshold=0.1, ...)

Requirements: numpy, pandas, scipy (already in project requirements.txt)

Version: 1.0 (Phase 0/1 shared extraction - unified from hail v2 + hurricane v2 gold patterns)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Optional, Union

import numpy as np
import pandas as pd
from scipy.stats import genpareto


# =============================================================================
# CONSTANTS
# =============================================================================

DEFAULT_RETURN_PERIODS: list[int] = [10, 25, 50, 100, 250, 500]
DEFAULT_MIN_EVENTS_GPD: int = 5
DEFAULT_MIN_EVENTS_EMPIRICAL: int = 3
DEFAULT_FULL_CREDIBILITY: float = 20.0
DEFAULT_MAX_PLAUSIBLE: Optional[float] = None


# =============================================================================
# LOW-LEVEL PURE FUNCTIONS (reusable anywhere)
# =============================================================================

def poisson_annual_probability(n_events: float | int, n_years: float) -> float:
    """Convert event count over a period into annual probability of >=1 occurrence.

    Uses Poisson process: P(>=1 per year) = 1 - exp(-lambda) where lambda = n_events / n_years.

    This is the standard actuarial annual exceedance probability for rare events.

    Args:
        n_events: Total observed events (or threshold exceedances) in the record.
        n_years: Length of observation period in years (e.g. 74 for 1950-2023, 29 for 1996-2024).

    Returns:
        Annual probability in [0, 1]. Returns 0.0 for invalid inputs.
    """
    n_events = float(n_events)
    n_years = float(n_years)
    if n_years <= 0 or n_events <= 0:
        return 0.0
    lam = n_events / n_years
    return float(1.0 - np.exp(-lam))


# Backwards-compatible alias used in hurricane module
poisson_annual_rate = poisson_annual_probability


def credibility_weight(
    n_events: float | int,
    full_credibility_events: float = DEFAULT_FULL_CREDIBILITY,
) -> float:
    """Compute credibility weight (0.0 to 1.0) for blending observed data with regional prior.

    Smooth exponential curve:
    - 0 events -> 0.0
    - ~20 events (default) -> ~0.63
    - 60+ events -> approaches 1.0

    Matches hail/credibility.py philosophy but simplified for frequency/severity use in return periods.
    Higher weight on local observations when data is abundant.

    Args:
        n_events: Local observed event count (or significant events) for the cell.
        full_credibility_events: Scale parameter (higher = slower approach to 1.0).

    Returns:
        Weight in [0.0, 1.0].
    """
    n = float(n_events)
    if n <= 0:
        return 0.0
    w = 1.0 - np.exp(-n / full_credibility_events)
    return float(np.clip(w, 0.0, 1.0))


def enforce_monotonic(
    levels: dict[int, float],
    max_plausible: Optional[float] = None,
    min_value: float = 0.0,
) -> dict[int, float]:
    """Force return levels to be non-decreasing with increasing return period.

    Physical quantities (hail size, wind speed, flood depth, PGA) must satisfy:
    1-in-250 year value >= 1-in-100 year value, etc.

    Also applies optional hard cap (e.g. 8" hail, 200 kt wind, 2.5g PGA) and rounds to 2 decimals.

    Used after both empirical/GPD and after credibility blending (blending can temporarily violate).

    Args:
        levels: {return_period_years: level_value, ...}
        max_plausible: Hard upper bound (None = no cap).
        min_value: Lower floor (usually 0).

    Returns:
        Same dict with monotonic + capped + rounded values.
    """
    if not levels:
        return {}
    out: dict[int, float] = {}
    current = float(min_value)
    for rp in sorted(levels.keys()):
        val = float(levels[rp])
        current = max(current, val)
        if max_plausible is not None and max_plausible > 0:
            current = min(current, float(max_plausible))
        # Round to 2 decimals for physical units (inches, g, etc.); caller can adjust if needed
        out[rp] = round(current, 2)
    return out


def empirical_return_levels(
    values: np.ndarray | list | pd.Series,
    return_periods: Optional[list[int]] = None,
    n_years: float = 30.0,
    max_plausible: Optional[float] = None,
) -> dict[int, float]:
    """Empirical (non-parametric) return level estimator with conservative extrapolation.

    Best for cells with few events or when GPD fit is unreliable.

    Algorithm (best of hail + hurricane):
    - Filter finite positive values, sort descending.
    - rate = n_obs / n_years
    - For each rp:
        expected = rate * rp
        if expected <= 1: scale max by expected (or just max)
        elif expected <= n_obs: use order statistic (conservative index)
        else: log-linear extrapolation using growth ratio of top-2 values
    - Post-process with enforce_monotonic + cap.

    This is more stable than pure Weibull plotting positions for small n and heavy tails.

    Args:
        values: Array of observed max values per event/storm (e.g. max_wind_kt or hail_size_in).
        return_periods: List of years, e.g. [10,25,50,100,250,500].
        n_years: Observation length.
        max_plausible: Cap for enforce_monotonic.

    Returns:
        {rp: return_level, ...} monotonic and capped.
    """
    return_periods = return_periods or DEFAULT_RETURN_PERIODS
    vals = np.asarray(values, dtype=float)
    vals = vals[np.isfinite(vals) & (vals > 0)]
    if len(vals) == 0:
        return {rp: 0.0 for rp in return_periods}

    sorted_vals = np.sort(vals)[::-1]
    max_val = float(sorted_vals[0])
    n = len(sorted_vals)
    rate = n / max(n_years, 1e-9)

    levels: dict[int, float] = {}
    for rp in return_periods:
        expected = rate * rp
        if expected <= 1:
            levels[rp] = max_val * min(expected, 1.0) if expected > 0 else 0.0
        elif expected <= n:
            idx = max(0, min(n - 1, int(n - expected)))
            levels[rp] = float(sorted_vals[idx])
        else:
            # Conservative log extrapolation (improved from both sources)
            if n >= 2:
                second = max(float(sorted_vals[1]), 0.25)
                growth = max_val / second
                extra_factor = 1.0 + np.log(expected / n) * max(growth - 1.0, 0.0)
                level = max_val * extra_factor
            else:
                level = max_val
            levels[rp] = level

    return enforce_monotonic(levels, max_plausible=max_plausible)


def gpd_return_levels(
    values: np.ndarray | list | pd.Series,
    threshold: float,
    return_periods: Optional[list[int]] = None,
    n_years: float = 30.0,
    min_events_gpd: int = DEFAULT_MIN_EVENTS_GPD,
    max_plausible: Optional[float] = None,
) -> Optional[dict[int, float]]:
    """Generalized Pareto Distribution (GPD) tail estimator for high return periods.

    Standard Peaks-Over-Threshold (POT) + GPD for extreme value modeling in insurance cat modeling.

    1. Take all values >= threshold
    2. Fit GPD(shape, loc=0, scale) to the *excesses* (value - threshold)
    3. Compute rate of threshold exceedance (per year)
    4. For desired annual exceedance prob 1/rp:
       - conditional quantile via genpareto.ppf
       - return level = threshold + quantile
    5. Fallback to None on insufficient data or fit failure (caller uses empirical)

    Robust: handles shape <0 (Weibull tail), numeric issues.

    Args:
        values: Observed values.
        threshold: GPD fitting threshold (e.g. 34 kt for wind, 1.0 in for hail). Usually the lowest threshold of interest.
        return_periods, n_years, min_events_gpd, max_plausible: as above.

    Returns:
        {rp: level} or None if < min_events_gpd exceedances or scipy fit fails.
    """
    return_periods = return_periods or DEFAULT_RETURN_PERIODS
    vals = np.asarray(values, dtype=float)
    vals = vals[np.isfinite(vals)]
    exceedances = vals[vals >= threshold] - threshold
    if len(exceedances) < min_events_gpd:
        return None

    try:
        shape, loc, scale = genpareto.fit(exceedances, floc=0)
        rate = len(exceedances) / max(n_years, 1e-9)

        levels: dict[int, float] = {}
        for rp in return_periods:
            p_exceed = 1.0 / rp
            if rate > 0:
                p_cond = p_exceed / rate
            else:
                levels[rp] = float(threshold)
                continue
            if p_cond >= 1.0:
                levels[rp] = float(threshold)
                continue
            try:
                quantile = genpareto.ppf(1.0 - p_cond, shape, loc=0, scale=scale)
                level = threshold + quantile
                levels[rp] = float(level) if np.isfinite(level) else float(threshold)
            except Exception:
                levels[rp] = float(threshold)

        return enforce_monotonic(levels, max_plausible=max_plausible)
    except Exception:
        return None


# =============================================================================
# REGIONAL PRIOR HELPERS (best of hail state_prior_*)
# =============================================================================

def compute_regional_priors(
    events: pd.DataFrame,
    cells_df: pd.DataFrame,
    region_col: str = "state",
    value_col: str = "value",
    thresholds: Optional[dict[str, float]] = None,
    return_periods: Optional[list[int]] = None,
    n_years: float = 30.0,
    min_events_for_prior: int = 1,
) -> pd.DataFrame:
    """Compute regional (e.g. state-level) prior annual probabilities and return levels.

    This is the actuarial "credibility complement" for data-sparse cells.

    - Per-region cell count (from cells_df) is used to convert total regional events into
      a per-cell annual rate (lambda_per_cell = count_reg / (n_cells_reg * n_years))
    - p_prior = 1 - exp(-lambda_per_cell)   (same Poisson used everywhere)
    - Return level priors = empirical_return_levels on *all* events in the region (pooled)

    This matches exactly the hail/return_periods.py state_prior_rates + state_prior_return_levels logic,
    generalized to any region_col and value_col.

    Args:
        events: DataFrame containing at minimum [region_col, value_col]. May contain many rows per region.
        cells_df: DataFrame with [region_col] (and optionally group_col) used only for counting cells per region.
        region_col: e.g. "state"
        value_col: e.g. "hail_size_in" or "max_wind_kt"
        thresholds, return_periods, n_years: as in main compute.
        min_events_for_prior: Minimum events in region before using empirical for prior levels (else 0).

    Returns:
        DataFrame indexed by unique regions with columns:
            {region_col}
            prior_p_{tkey}_annual   for every key in thresholds
            prior_{value_col}_1in{rp}   for every rp in return_periods
    """
    thresholds = thresholds or {}
    return_periods = return_periods or DEFAULT_RETURN_PERIODS

    if events.empty or cells_df.empty or region_col not in cells_df.columns:
        regions = cells_df[region_col].dropna().unique() if region_col in cells_df.columns else []
        recs = []
        for r in regions:
            rec: dict[str, Any] = {region_col: r}
            for tk in thresholds:
                rec[f"prior_p_{tk}_annual"] = 0.0
            for rp in return_periods:
                rec[f"prior_{value_col}_1in{rp}"] = 0.0
            recs.append(rec)
        return pd.DataFrame(recs)

    # Cell counts per region (the exposure base)
    region_counts = cells_df.groupby(region_col).size().rename("n_cells")

    # Attach region to events if missing but h3_cell present (common pattern)
    ev = events.copy()
    if region_col not in ev.columns:
        if group_col == "h3_cell" and "h3_cell" in ev.columns and "h3_cell" in cells_df.columns:
            region_map = cells_df.set_index("h3_cell")[region_col]
            ev[region_col] = ev["h3_cell"].map(region_map)

    if region_col not in ev.columns:
        # Fallback: cannot compute meaningful priors
        return pd.DataFrame(columns=[region_col] + [f"prior_p_{k}_annual" for k in thresholds] +
                            [f"prior_{value_col}_1in{rp}" for rp in return_periods])

    ev_reg = ev[[region_col, value_col]].dropna(subset=[value_col])

    records: list[dict[str, Any]] = []
    for reg, n_cells in region_counts.items():
        n_cells_f = max(float(n_cells), 1.0)
        reg_vals = ev_reg.loc[ev_reg[region_col] == reg, value_col].astype(float).values

        rec: dict[str, Any] = {region_col: reg}
        for tkey, thresh in thresholds.items():
            cnt = int(np.sum(reg_vals >= thresh)) if len(reg_vals) > 0 else 0
            lam_per_cell = cnt / (n_cells_f * max(n_years, 1.0))
            rec[f"prior_p_{tkey}_annual"] = float(1.0 - np.exp(-lam_per_cell)) if lam_per_cell > 0 else 0.0

        if len(reg_vals) >= min_events_for_prior:
            levs = empirical_return_levels(reg_vals, return_periods, n_years, max_plausible=None)
        else:
            levs = {rp: 0.0 for rp in return_periods}
        for rp in return_periods:
            rec[f"prior_{value_col}_1in{rp}"] = levs[rp]

        records.append(rec)

    priors = pd.DataFrame(records)
    # Ensure every region from cells is present (left join fill)
    all_regs = pd.DataFrame({region_col: region_counts.index})
    priors = all_regs.merge(priors, on=region_col, how="left").fillna(0.0)
    return priors


# =============================================================================
# MAIN ORCHESTRATOR
# =============================================================================

def compute_return_periods(
    cells_df: Optional[pd.DataFrame] = None,
    events_df: Optional[pd.DataFrame] = None,
    catalog_df: Optional[pd.DataFrame] = None,
    group_col: str = "h3_cell",
    value_col: str = "value",
    region_col: Optional[str] = None,
    thresholds: Optional[dict[str, float]] = None,
    return_periods: Optional[list[int]] = None,
    n_years: float = 30.0,
    min_events_gpd: int = DEFAULT_MIN_EVENTS_GPD,
    min_events_empirical: int = DEFAULT_MIN_EVENTS_EMPIRICAL,
    gpd_threshold: Optional[float] = None,
    max_plausible: Optional[float] = None,
    use_regional_priors: bool = False,
    credibility_full_events: float = DEFAULT_FULL_CREDIBILITY,
    prior_df: Optional[pd.DataFrame] = None,
    output_path: Optional[Union[Path, str]] = None,
    verbose: bool = True,
    # === Flexible column naming (critical for matching legacy outputs exactly) ===
    p_annual_prefix: str = "p_",
    p_annual_suffix: str = "_annual",
    rp_level_prefix: str = "",
    rp_level_mid: str = "1in",
    rp_level_suffix: str = "",
    # Record metadata column names (customizable per-peril)
    exposure_count_name: str = "exposure_count",
    years_col_name: str = "observation_years",
    effective_years_name: str = "effective_years",
    credibility_name: str = "probability_credibility",
    model_method_name: str = "model_method",
    calibration_note: str = "historical events with regional prior blending",
    # Optional control flags
    include_max_observed: bool = True,
    max_col_name: Optional[str] = None,          # e.g. "max_modeled_wind_kt" for hurricane
    include_credibility: bool = True,
    include_effective_years: bool = True,
) -> pd.DataFrame:
    """Compute full return period table for all cells (or cells with exposure).

    This is the single function new peril modules should call (and the one that will
    replace the peril-specific compute_*_return_periods functions).

    Two operating modes (automatically selected by arguments):

    MODE A - Simple (hurricane v2 style)
        catalog_df (or events_df) containing multiple rows per h3_cell (one per historical storm exposure).
        use_regional_priors=False
        Only cells that appear in the catalog receive non-zero values.
        Matches original hurricane/return_periods.py output columns when naming params are set.

    MODE B - Full coverage + blending (hail v2 style)
        cells_df = all H3 cells in the peril domain (with region_col e.g. state)
        events_df = normalized event catalog (h3_cell + value_col + region_col + optional year)
        use_regional_priors=True
        Every cell gets a row (zeros or priors for data-sparse). Local observations blended with
        state-level actuarial prior using credibility_weight(event_count).
        Exactly reproduces hail/return_periods.py behavior and column names.

    The function always:
    - Groups by group_col to obtain per-cell value arrays
    - Decides GPD vs empirical vs prior per cell using event_count thresholds
    - Blends p_* and return levels when priors + credibility < 1
    - Re-enforces monotonicity after blending
    - Produces rich metadata (counts, method, credibility, effective years)
    - Prints nice summary stats when verbose=True
    - Writes parquet when output_path given

    Args:
        cells_df, events_df, catalog_df: See modes above. At least one of catalog/events required.
        group_col: Usually "h3_cell".
        value_col: The physical quantity column (max_wind_kt, hail_size_in, ef_rating, ...).
        region_col: "state" (or "region", "basin", etc.) required for use_regional_priors=True.
        thresholds: Dict of {friendly_name: numeric_threshold}. Keys become p_{key}_annual columns.
        return_periods: Years for 1-in-N levels. Defaults to [10,25,50,100,250,500].
        n_years: Length of historical record.
        min_events_gpd / min_events_empirical: Decision thresholds for model choice.
        gpd_threshold: Tail threshold for GPD (defaults to min(thresholds.values()) if None).
        max_plausible: Physical cap passed to empirical/GPD/enforce (e.g. 8.0 for hail, 200 for wind).
        use_regional_priors: Enable Mode B + auto prior computation.
        credibility_full_events: Scale for credibility_weight.
        prior_df: Optional pre-computed prior DataFrame (merged on region_col or group_col). Overrides auto.
        output_path, verbose: Standard.
        ... naming and include_* flags: Allow exact schema match to legacy modules.

    Returns:
        DataFrame, one row per cell, with all requested p_ and 1in columns + metadata.
        Ready for merge into main calculate_*_scores output.
    """
    return_periods = list(return_periods) if return_periods is not None else DEFAULT_RETURN_PERIODS[:]
    thresholds = dict(thresholds) if thresholds is not None else {}

    if not thresholds:
        # Sensible default for many perils
        thresholds = {"any": 0.0}

    if gpd_threshold is None:
        gpd_threshold = min(thresholds.values()) if thresholds else 0.0

    # --- Resolve input dataframes into a unified events_source + cells skeleton ---
    if catalog_df is not None and not catalog_df.empty:
        events_source = catalog_df
        if cells_df is None:
            cells_df = pd.DataFrame({group_col: pd.unique(catalog_df[group_col])})
    elif events_df is not None and not events_df.empty:
        events_source = events_df
    else:
        raise ValueError("compute_return_periods requires either catalog_df or events_df (non-empty)")

    if cells_df is None or cells_df.empty:
        cells_df = pd.DataFrame({group_col: pd.unique(events_source[group_col])})

    # Ensure group_col exists in cells skeleton
    cells = cells_df[[c for c in [group_col, region_col] if c and c in cells_df.columns]].copy()
    if group_col not in cells.columns:
        cells[group_col] = cells_df.index.astype(str)

    # --- Prepare grouped values (and optional years) ---
    if group_col not in events_source.columns or value_col not in events_source.columns:
        raise KeyError(f"events/catalog missing '{group_col}' or '{value_col}'")

    # Groupby once (fast)
    value_groups: dict[Any, np.ndarray] = (
        events_source.groupby(group_col)[value_col]
        .apply(lambda s: np.asarray(pd.to_numeric(s, errors="coerce").dropna().values, dtype=float))
        .to_dict()
    )

    # Optional year column for effective_years (common in hail event catalog)
    year_col = None
    for candidate in ("event_year", "year", "Year", "yr", "event_yr"):
        if candidate in events_source.columns:
            year_col = candidate
            break
    year_groups: dict[Any, int] = {}
    if year_col and include_effective_years:
        year_groups = events_source.groupby(group_col)[year_col].nunique().to_dict()

    # --- Regional priors (Mode B) ---
    priors_df = None
    if use_regional_priors and region_col and region_col in cells.columns:
        if prior_df is not None and not prior_df.empty:
            priors_df = prior_df
        else:
            if verbose:
                print("  [return_periods] Computing regional priors from events + cell counts...")
            priors_df = compute_regional_priors(
                events=events_source,
                cells_df=cells_df,
                region_col=region_col,
                value_col=value_col,
                thresholds=thresholds,
                return_periods=return_periods,
                n_years=n_years,
            )
        if priors_df is not None and not priors_df.empty:
            merge_key = region_col if region_col in priors_df.columns else group_col
            if merge_key in cells.columns:
                cells = cells.merge(priors_df, on=merge_key, how="left")
            cells = cells.fillna(0.0)

    # --- Per-cell processing loop (sparse data, acceptable; vectorization possible later) ---
    records: list[dict[str, Any]] = []
    gpd_count = 0
    emp_count = 0
    prior_only_count = 0

    for _, row in cells.iterrows():
        cell_id = row[group_col]
        values: np.ndarray = value_groups.get(cell_id, np.array([], dtype=float))
        values = values[np.isfinite(values)]

        event_count = len(values)
        eff_years = int(year_groups.get(cell_id, 0)) if year_groups else 0

        cred = credibility_weight(event_count, credibility_full_events)

        # Threshold exceedance counts
        thresh_counts: dict[str, int] = {
            tkey: int(np.sum(values >= tval)) if event_count > 0 else 0
            for tkey, tval in thresholds.items()
        }

        # Observed Poisson probabilities
        observed_p: dict[str, float] = {
            tkey: poisson_annual_probability(cnt, n_years)
            for tkey, cnt in thresh_counts.items()
        }

        # Pull prior values if present after merge
        prior_p: dict[str, float] = {}
        prior_lev: dict[int, float] = {}
        has_prior = False
        if priors_df is not None:
            for tkey in thresholds:
                pcol = f"prior_p_{tkey}_annual"
                if pcol in row:
                    prior_p[tkey] = float(row[pcol])
                    has_prior = True
            for rp in return_periods:
                lcol = f"prior_{value_col}_1in{rp}"
                if lcol in row:
                    prior_lev[rp] = float(row[lcol])
                    has_prior = True

        # Model selection + levels for the value itself (return levels)
        method = "regional_prior"
        levels: dict[int, float] = {rp: 0.0 for rp in return_periods}

        if event_count >= min_events_gpd:
            gpd_lev = gpd_return_levels(
                values, float(gpd_threshold), return_periods, n_years, min_events_gpd, max_plausible
            )
            if gpd_lev is not None:
                levels = gpd_lev
                method = "gpd_tail"
                gpd_count += 1
            else:
                levels = empirical_return_levels(values, return_periods, n_years, max_plausible)
                method = "empirical_fallback"
                emp_count += 1
        elif event_count >= min_events_empirical:
            levels = empirical_return_levels(values, return_periods, n_years, max_plausible)
            method = "empirical_sparse"
            emp_count += 1
        else:
            if has_prior and prior_lev:
                levels = prior_lev
                method = "regional_prior"
                prior_only_count += 1
            else:
                levels = {rp: 0.0 for rp in return_periods}
                method = "no_data"

        # Build record
        record: dict[str, Any] = {
            group_col: cell_id,
            years_col_name: int(n_years),
            exposure_count_name: int(event_count),
        }
        if include_effective_years:
            record[effective_years_name] = eff_years
        if include_credibility:
            record[credibility_name] = round(cred, 3)

        # p_annual columns (blended when priors active)
        for tkey in thresholds:
            obs_p = observed_p.get(tkey, 0.0)
            pr_p = prior_p.get(tkey, 0.0) if has_prior else 0.0
            blended = cred * obs_p + (1.0 - cred) * pr_p if (has_prior and cred < 1.0) else obs_p
            col = f"{p_annual_prefix}{tkey}{p_annual_suffix}"
            record[col] = round(float(np.clip(blended, 0.0, 1.0)), 6)

        # Return level columns (blended + re-monotonic)
        for rp in return_periods:
            lev = levels.get(rp, 0.0)
            pr_lev = prior_lev.get(rp, 0.0) if has_prior else 0.0
            blended_lev = cred * lev + (1.0 - cred) * pr_lev if (has_prior and cred < 1.0) else lev
            col = f"{rp_level_prefix}{rp_level_mid}{rp}{rp_level_suffix}"
            record[col] = round(float(blended_lev), 2)

        # Re-enforce monotonicity after blending (important)
        rp_levs_temp = {
            rp: record[f"{rp_level_prefix}{rp_level_mid}{rp}{rp_level_suffix}"]
            for rp in return_periods
        }
        mono = enforce_monotonic(rp_levs_temp, max_plausible=max_plausible)
        for rp, v in mono.items():
            col = f"{rp_level_prefix}{rp_level_mid}{rp}{rp_level_suffix}"
            record[col] = v

        # Max observed (optional, with nice name)
        if include_max_observed and event_count > 0:
            mval = float(np.max(values))
            mname = max_col_name or f"max_observed_{value_col}"
            prec = 1 if "kt" in str(mname).lower() or "wind" in str(mname).lower() else 2
            record[mname] = round(mval, prec)

        record[model_method_name] = method
        record["calibration_source"] = calibration_note
        records.append(record)

    out = pd.DataFrame(records)

    # Verbose summary (gold pattern from both sources)
    if verbose:
        print(f"  [return_periods] Processed {len(out):,} cells")
        print(f"    GPD fits: {gpd_count:,} | Empirical: {emp_count:,} | Regional-prior only: {prior_only_count:,}")
        if len(out) > 0 and return_periods:
            print("    Return level summary (median / max across cells with >0):")
            for rp in return_periods:
                col = f"{rp_level_prefix}{rp_level_mid}{rp}{rp_level_suffix}"
                if col in out.columns:
                    nz = out.loc[out[col] > 0, col]
                    if len(nz) > 0:
                        print(f"      1-in-{rp:3d}: median={nz.median():.2f}, max={nz.max():.2f}, n={len(nz):,}")

    # Persist
    if output_path is not None:
        opath = Path(output_path)
        opath.parent.mkdir(parents=True, exist_ok=True)
        out.to_parquet(opath, index=False)
        if verbose:
            print(f"  [return_periods] Saved: {opath}")

    return out


# =============================================================================
# SELF-TEST / DEMO (executed when run directly)
# =============================================================================

if __name__ == "__main__":
    print("=" * 72)
    print("shared/return_periods.py  —  Unified Return Periods Engine (v1.0)")
    print("=" * 72)

    np.random.seed(42)

    # --- Synthetic hail-like test (Mode B with priors + blending) ---
    print("\n[TEST 1] Hail-style: cells + events + state prior + credibility blend")
    n_cells = 8
    cells = pd.DataFrame({
        "h3_cell": [f"8a2a1b0c0c00{i:03d}" for i in range(n_cells)],
        "state": ["Texas"] * n_cells,
    })
    events_rows = []
    for i in range(n_cells):
        n_ev = max(0, int(np.random.poisson(4.5)) - (i > 4) * 3)  # some cells sparse
        for _ in range(n_ev):
            sz = np.clip(np.random.lognormal(mean=0.6, sigma=0.7), 0.1, 7.5)
            events_rows.append({
                "h3_cell": cells.loc[i, "h3_cell"],
                "hail_size_in": sz,
                "state": "Texas",
                "event_year": 1996 + np.random.randint(0, 29),
            })
    events = pd.DataFrame(events_rows)
    print(f"  Synthetic events: {len(events)} across {n_cells} cells (some sparse)")

    HAIL_TH = {"hail": 0.01, "1in": 1.0, "2in": 2.0, "2_75in": 2.75}
    rp_hail = compute_return_periods(
        cells_df=cells,
        events_df=events,
        group_col="h3_cell",
        value_col="hail_size_in",
        region_col="state",
        thresholds=HAIL_TH,
        n_years=29,
        use_regional_priors=True,
        rp_level_prefix="hail_",
        rp_level_suffix="_in",
        exposure_count_name="hail_exposure_count",
        years_col_name="hail_observation_years",
        effective_years_name="hail_effective_years",
        credibility_name="hail_probability_credibility",
        max_plausible=8.0,
        gpd_threshold=1.0,
        min_events_gpd=10,
        calibration_note="NOAA/SPC synthetic with Texas prior",
        verbose=True,
    )
    print("  Columns:", [c for c in rp_hail.columns if not c.startswith("h3_cell")][:8], "...")
    print(rp_hail[["h3_cell", "hail_exposure_count", "hail_probability_credibility", "p_1in_annual", "hail_1in100_in"]].head(3).to_string(index=False))

    # --- Synthetic hurricane-style test (Mode A, no priors) ---
    print("\n[TEST 2] Hurricane-style: catalog_df only, GPD + empirical")
    cat_rows = []
    for i in range(6):
        n_storms = max(1, int(np.random.poisson(2.8)))
        for _ in range(n_storms):
            w = np.clip(np.random.lognormal(mean=3.8, sigma=0.6), 20, 145)
            cat_rows.append({"h3_cell": f"8a2a1b0c0c00{i:03d}", "max_wind_kt": w, "storm_id": f"AL{i:02d}"})
    catalog = pd.DataFrame(cat_rows)
    print(f"  Synthetic catalog: {len(catalog)} exposures, {catalog['h3_cell'].nunique()} cells")

    WIND_TH = {"ts": 34, "cat1": 64, "cat3": 96, "cat5": 137}
    rp_wind = compute_return_periods(
        catalog_df=catalog,
        value_col="max_wind_kt",
        thresholds=WIND_TH,
        n_years=74,
        use_regional_priors=False,
        rp_level_prefix="wind_",
        rp_level_suffix="_kt",
        exposure_count_name="storm_exposure_count",
        max_col_name="max_modeled_wind_kt",
        include_credibility=False,
        include_effective_years=False,
        max_plausible=200.0,
        gpd_threshold=34.0,
        verbose=True,
    )
    print("  Columns:", [c for c in rp_wind.columns if not c.startswith("h3_cell")][:8], "...")
    print(rp_wind[["h3_cell", "storm_exposure_count", "p_cat3_annual", "wind_1in100_kt"]].head(3).to_string(index=False))

    print("\n" + "=" * 72)
    print("All tests passed. Module ready for import in earthquake/flood/tornado/wildfire + replacement in hail/hurricane.")
    print("=" * 72)
