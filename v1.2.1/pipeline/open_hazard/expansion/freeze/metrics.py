"""Freeze metrics from daily temperature. Thresholds are parameters, not eligibility rules."""

from __future__ import annotations

import math
from datetime import date

import numpy as np
import pandas as pd

HARD_FREEZE_MIN_DAYS = 3
CLIMATOLOGY_START = 1991
CLIMATOLOGY_END = 2020
MIN_DAYS_ELIGIBLE = 300
QUANTITY_ID = "ghcn_daily_freeze_metrics_1991_2020"


def fahrenheit_to_celsius(value_f: float) -> float:
    return (float(value_f) - 32.0) * 5.0 / 9.0


HARD_FREEZE_C = {
    "le_20f": fahrenheit_to_celsius(20),
    "le_24f": fahrenheit_to_celsius(24),
    "le_28f": fahrenheit_to_celsius(28),
}


def longest_true_run(mask: np.ndarray) -> int:
    best = current = 0
    for flag in mask:
        if flag:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return int(best)


def count_true_runs(mask: np.ndarray, min_days: int) -> int:
    runs = current = 0
    for flag in mask:
        if flag:
            current += 1
            continue
        if current >= min_days:
            runs += 1
        current = 0
    if current >= min_days:
        runs += 1
    return int(runs)


def _full_index(start_year: int, end_year: int) -> pd.DatetimeIndex:
    start = date(start_year, 1, 1)
    end = date(end_year + 1, 1, 1)
    return pd.date_range(start, end, freq="D", inclusive="left")


def station_freeze_metrics(
    daily: pd.DataFrame,
    start_year: int = CLIMATOLOGY_START,
    end_year: int = CLIMATOLOGY_END,
    min_days: int = MIN_DAYS_ELIGIBLE,
    hard_freeze_min_days: int = HARD_FREEZE_MIN_DAYS,
) -> dict:
    """Summarize one station. Missing days break runs and do not count as freezing.

    ``daily`` columns are ``date``, ``tmin_c``, and ``tmax_c``. NaN is a missing
    or failed-quality observation. Rates use years with at least ``min_days``
    accepted observations of that element. The extreme minimum uses every
    accepted TMIN in the window, including incomplete years.
    """
    if daily.empty:
        return {"n_accepted_tmin_days": 0, "n_years_eligible_tmin": 0, "return_period_fit": "not_fit"}
    frame = daily.copy()
    frame["date"] = pd.to_datetime(frame["date"])
    frame = frame.loc[
        (frame["date"].dt.year >= start_year) & (frame["date"].dt.year <= end_year)
    ]
    index = _full_index(start_year, end_year)
    tmin = (
        frame.dropna(subset=["date"])
        .drop_duplicates("date")
        .set_index("date")["tmin_c"]
        .reindex(index)
    )
    tmax = (
        frame.dropna(subset=["date"])
        .drop_duplicates("date")
        .set_index("date")["tmax_c"]
        .reindex(index)
        if "tmax_c" in frame.columns
        else pd.Series(np.nan, index=index)
    )
    tmin_values = tmin.to_numpy(dtype=np.float64)
    tmax_values = tmax.to_numpy(dtype=np.float64)
    accepted = np.isfinite(tmin_values)
    years = index.year.to_numpy()
    eligible_years = []
    incomplete_years = []
    freezing_days = []
    for year in range(start_year, end_year + 1):
        year_mask = years == year
        n_accepted = int(np.isfinite(tmin_values[year_mask]).sum())
        if n_accepted >= min_days:
            eligible_years.append(year)
            freezing_days.append(int(np.sum(tmin_values[year_mask] <= 0.0)))
        else:
            incomplete_years.append(year)
    eligible = np.isin(years, eligible_years)
    run_tmin = np.where(eligible, tmin_values, np.nan)
    run_tmax = np.where(np.isin(years, [year for year in range(start_year, end_year + 1) if int(np.isfinite(tmax_values[years == year]).sum()) >= min_days]), tmax_values, np.nan)
    freeze_mask = np.isfinite(run_tmin) & (run_tmin <= 0.0)
    ice_mask = np.isfinite(run_tmax) & (run_tmax <= 0.0)
    result = {
        "climatology_start_year": start_year,
        "climatology_end_year": end_year,
        "min_days_eligible": min_days,
        "hard_freeze_min_days": hard_freeze_min_days,
        "n_accepted_tmin_days": int(accepted.sum()),
        "n_years_eligible_tmin": len(eligible_years),
        "n_years_incomplete_tmin": len(incomplete_years),
        "mean_freezing_days_per_eligible_year": (
            float(np.mean(freezing_days)) if freezing_days else None
        ),
        "extreme_min_tmin_c": float(np.min(tmin_values[accepted])) if accepted.any() else None,
        "extreme_min_includes_incomplete_years": True,
        "p01_tmin_c_eligible_years": (
            float(np.percentile(tmin_values[eligible & accepted], 1)) if np.any(eligible & accepted) else None
        ),
        "max_consecutive_tmin_le_0c_days": longest_true_run(freeze_mask),
        "max_consecutive_tmax_le_0c_days": longest_true_run(ice_mask),
        "return_period_fit": "not_fit",
        "quantity_id": QUANTITY_ID,
    }
    if result["extreme_min_tmin_c"] is not None:
        result["extreme_min_tmin_f"] = result["extreme_min_tmin_c"] * 9.0 / 5.0 + 32.0
    else:
        result["extreme_min_tmin_f"] = None
    for name, threshold_c in HARD_FREEZE_C.items():
        cold = np.isfinite(run_tmin) & (run_tmin <= threshold_c + 1e-9)
        result[f"days_{name}"] = int(cold.sum())
        result[f"runs_at_least_{hard_freeze_min_days}d_{name}"] = count_true_runs(cold, hard_freeze_min_days)
        result[f"threshold_c_{name}"] = threshold_c
    if result["n_years_eligible_tmin"] == 0:
        result["mean_freezing_days_per_eligible_year"] = None
    return result


def ghcn_tenths_to_celsius(value: object) -> float:
    """GHCN-Daily TMIN and TMAX are tenths of a degree Celsius. -9999 is missing."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return math.nan
    if not math.isfinite(number) or number <= -9999:
        return math.nan
    return number / 10.0
