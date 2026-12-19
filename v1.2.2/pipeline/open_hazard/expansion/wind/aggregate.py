"""Radius counts on the CONUS resolution-7 land grid.

One event family in, one radius set out. Families are not added together.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from open_hazard.expansion.version import (
    BASELINE_END_YEAR,
    BASELINE_START_YEAR,
    MODEL_VERSION,
    N_BASELINE_YEARS,
)
from open_hazard.expansion.wind.constants import (
    THRESHOLD_50_KT,
    THRESHOLD_65_KT,
    quantity_id,
    source_vintage_for,
)
from open_hazard.expansion.wind.geometry import chord_m, miles_to_m, sphere_xyz

BASE_DATE = date(BASELINE_START_YEAR, 1, 1)
N_DAYS = (date(BASELINE_END_YEAR, 12, 31) - BASE_DATE).days + 1
N_WORDS = (N_DAYS + 63) // 64


def year_bounds() -> list[tuple[int, int, int]]:
    """Return (year, first day index, last day index exclusive)."""
    bounds = []
    for year in range(BASELINE_START_YEAR, BASELINE_END_YEAR + 1):
        start = (date(year, 1, 1) - BASE_DATE).days
        end = (date(year + 1, 1, 1) - BASE_DATE).days
        bounds.append((year, start, end))
    return bounds


def _day_index(dates: pd.Series) -> np.ndarray:
    values = pd.to_datetime(dates).dt.date
    return np.asarray([(value - BASE_DATE).days for value in values.tolist()], dtype=np.int32)


def _set_bits(bitset: np.ndarray, cell_idx: np.ndarray, day_idx: np.ndarray) -> None:
    if cell_idx.size == 0:
        return
    words = np.right_shift(day_idx, 6)
    bits = np.bitwise_and(day_idx, 63).astype(np.uint64)
    values = np.left_shift(np.uint64(1), bits)
    np.bitwise_or.at(bitset, (cell_idx.astype(np.int64), words.astype(np.int64)), values)


def popcount_range(bitset: np.ndarray, day0: int, day1: int) -> np.ndarray:
    mask = np.zeros(bitset.shape[1], dtype=np.uint64)
    for day in range(day0, day1):
        mask[day // 64] |= np.uint64(1) << np.uint64(day % 64)
    selected = np.bitwise_and(bitset, mask)
    return np.bitwise_count(selected).sum(axis=1).astype(np.int32)


@dataclass
class RadiusTables:
    radius_miles: float
    cells: pd.DataFrame
    annual: pd.DataFrame


def _prepare_events(events: pd.DataFrame, family: str) -> tuple[pd.DataFrame, dict]:
    if "event_family" not in events.columns:
        raise KeyError("event_family")
    work = events.loc[events["event_family"] == family].copy()
    work = work.loc[work["in_baseline"].astype(bool)]
    stats = {
        "family_rows_baseline": int(len(work)),
        "dropped_unlocated": int((work["location_status"] != "located").sum()),
        "dropped_bad_date": int((work["date_status"] != "ok").sum()),
        "dropped_magnitude_missing": int((work["magnitude_status"] != "usable").sum()),
    }
    usable = work.loc[
        (work["location_status"] == "located")
        & (work["date_status"] == "ok")
        & (work["magnitude_status"] == "usable")
    ].copy()
    stats["usable_located"] = int(len(usable))
    return usable.reset_index(drop=True), stats


def _empty_counts(n_cells: int, n_years: int) -> dict[str, np.ndarray]:
    return {
        "n_located": np.zeros(n_cells, dtype=np.int32),
        "n_ge50": np.zeros(n_cells, dtype=np.int32),
        "n_ge65": np.zeros(n_cells, dtype=np.int32),
        "n_below50": np.zeros(n_cells, dtype=np.int32),
        "n_mg": np.zeros(n_cells, dtype=np.int32),
        "n_eg": np.zeros(n_cells, dtype=np.int32),
        "n_other": np.zeros(n_cells, dtype=np.int32),
        "n_null": np.zeros(n_cells, dtype=np.int32),
        "n_located_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_ge50_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_ge65_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_mg_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_eg_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_other_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "n_null_year": np.zeros((n_cells, n_years), dtype=np.uint16),
        "max_mag": np.full(n_cells, -np.inf, dtype=np.float64),
        "bits50": np.zeros((n_cells, N_WORDS), dtype=np.uint64),
        "bits65": np.zeros((n_cells, N_WORDS), dtype=np.uint64),
    }


def accumulate(
    events: pd.DataFrame,
    cells: pd.DataFrame,
    family: str,
    radii_miles: tuple[float, ...],
    chunk_size: int = 4000,
) -> tuple[dict[float, RadiusTables], dict]:
    """Count one family at each radius. ``cells`` keeps its row order."""
    usable, stats = _prepare_events(events, family)
    n_cells = len(cells)
    if n_cells == 0:
        raise ValueError("land grid is empty")
    radii = tuple(float(radius) for radius in radii_miles)
    if any(radius <= 0 for radius in radii):
        raise ValueError("radius must be positive")
    max_radius_m = miles_to_m(max(radii))
    cell_lat = cells["lat"].to_numpy(dtype=np.float64)
    cell_lon = cells["lon"].to_numpy(dtype=np.float64)
    cell_xyz = sphere_xyz(cell_lat, cell_lon)
    tree = cKDTree(cell_xyz)
    stores = {radius: _empty_counts(n_cells, N_BASELINE_YEARS) for radius in radii}
    class_code = {"MG": "n_mg", "EG": "n_eg", "OTHER": "n_other", "NULL": "n_null"}
    hit_any = 0
    if len(usable):
        event_lat = usable["begin_lat"].to_numpy(dtype=np.float64)
        event_lon = usable["begin_lon"].to_numpy(dtype=np.float64)
        event_xyz = sphere_xyz(event_lat, event_lon)
        day_idx = _day_index(usable["event_date"])
        year_idx = usable["source_year"].to_numpy(dtype=np.int32) - BASELINE_START_YEAR
        magnitude = usable["magnitude_kt"].to_numpy(dtype=np.float64)
        classes = usable["magnitude_type_class"].astype(str).to_numpy()
        if np.any(day_idx < 0) or np.any(day_idx >= N_DAYS):
            raise ValueError("baseline event date falls outside 2005-2024")
        if np.any(year_idx < 0) or np.any(year_idx >= N_BASELINE_YEARS):
            raise ValueError("baseline year index is outside 0..19")
        max_chord = chord_m(max_radius_m)
        for start in range(0, len(usable), chunk_size):
            stop = min(start + chunk_size, len(usable))
            if start == 0 or stop == len(usable) or (start // chunk_size) % 20 == 0:
                print(f"{family} events {stop:,}/{len(usable):,}", flush=True)
            neighbors = tree.query_ball_point(event_xyz[start:stop], r=max_chord, workers=-1)
            counts = np.fromiter((len(item) for item in neighbors), dtype=np.int32, count=stop - start)
            total = int(counts.sum())
            if total == 0:
                continue
            hit_any += int(np.count_nonzero(counts))
            cell_idx = np.empty(total, dtype=np.int32)
            offset = 0
            for row, listed in enumerate(neighbors):
                size = counts[row]
                if size:
                    cell_idx[offset : offset + size] = listed
                    offset += size
            event_local = np.repeat(np.arange(start, stop, dtype=np.int32), counts)
            distance = np.linalg.norm(event_xyz[event_local] - cell_xyz[cell_idx], axis=1)
            local_day = day_idx[event_local]
            local_year = year_idx[event_local]
            local_mag = magnitude[event_local]
            local_class = classes[event_local]
            for radius in radii:
                keep = distance <= chord_m(miles_to_m(radius))
                if not np.any(keep):
                    continue
                kept_cells = cell_idx[keep]
                kept_years = local_year[keep]
                kept_days = local_day[keep]
                kept_mag = local_mag[keep]
                kept_class = local_class[keep]
                store = stores[radius]
                np.add.at(store["n_located"], kept_cells, 1)
                np.add.at(store["n_located_year"], (kept_cells, kept_years), 1)
                ge50 = kept_mag >= THRESHOLD_50_KT
                ge65 = kept_mag >= THRESHOLD_65_KT
                below = ~ge50
                np.add.at(store["n_ge50"], kept_cells[ge50], 1)
                np.add.at(store["n_ge65"], kept_cells[ge65], 1)
                np.add.at(store["n_below50"], kept_cells[below], 1)
                np.add.at(store["n_ge50_year"], (kept_cells[ge50], kept_years[ge50]), 1)
                np.add.at(store["n_ge65_year"], (kept_cells[ge65], kept_years[ge65]), 1)
                _set_bits(store["bits50"], kept_cells[ge50], kept_days[ge50])
                _set_bits(store["bits65"], kept_cells[ge65], kept_days[ge65])
                np.maximum.at(store["max_mag"], kept_cells, kept_mag)
                for label, column in class_code.items():
                    mask = kept_class == label
                    if np.any(mask):
                        np.add.at(store[column], kept_cells[mask], 1)
                        np.add.at(store[f"{column}_year"], (kept_cells[mask], kept_years[mask]), 1)
    stats["usable_events_hitting_max_radius"] = int(hit_any)
    tables = {
        radius: _tables(cells, family, radius, stores[radius])
        for radius in radii
    }
    return tables, stats


def _shares(numerator: np.ndarray, denominator: np.ndarray) -> np.ndarray:
    out = np.full(len(denominator), np.nan, dtype=np.float64)
    mask = denominator > 0
    out[mask] = numerator[mask] / denominator[mask]
    return out


def _tables(cells: pd.DataFrame, family: str, radius: float, store: dict[str, np.ndarray]) -> RadiusTables:
    bounds = year_bounds()
    days50 = popcount_range(store["bits50"], 0, N_DAYS)
    days65 = popcount_range(store["bits65"], 0, N_DAYS)
    days50_year = np.column_stack([popcount_range(store["bits50"], start, end) for _, start, end in bounds])
    days65_year = np.column_stack([popcount_range(store["bits65"], start, end) for _, start, end in bounds])
    n_located = store["n_located"]
    n_years = (store["n_located_year"] > 0).sum(axis=1).astype(np.int16)
    max_mag = store["max_mag"].copy()
    max_mag[~np.isfinite(max_mag)] = np.nan
    cell_frame = pd.DataFrame(
        {
            "h3_index": cells["h3_index"].astype(str).to_numpy(),
            "resolution": np.int16(7),
            "lat": cells["lat"].to_numpy(dtype=np.float64),
            "lon": cells["lon"].to_numpy(dtype=np.float64),
            "state": cells["state"].astype(str).to_numpy(),
            "state_abbrev": cells["state_abbrev"].astype(str).to_numpy(),
            "event_family": family,
            "convective": family in {"thunderstorm_wind", "marine_thunderstorm_wind"},
            "radius_statute_mi": np.float64(radius),
            "baseline_start_year": np.int16(BASELINE_START_YEAR),
            "baseline_end_year": np.int16(BASELINE_END_YEAR),
            "n_source_years": np.int16(N_BASELINE_YEARS),
            "n_located_events": n_located,
            "n_distinct_days_ge_50kt": days50,
            "n_distinct_days_ge_65kt": days65,
            "mean_distinct_days_per_year_ge_50kt": days50 / np.float64(N_BASELINE_YEARS),
            "mean_distinct_days_per_year_ge_65kt": days65 / np.float64(N_BASELINE_YEARS),
            "n_events_ge_50kt": store["n_ge50"],
            "n_events_ge_65kt": store["n_ge65"],
            "n_events_below_50kt": store["n_below50"],
            "n_obs_mg": store["n_mg"],
            "n_obs_eg": store["n_eg"],
            "n_obs_other": store["n_other"],
            "n_obs_null": store["n_null"],
            "share_obs_mg": _shares(store["n_mg"], n_located),
            "share_obs_eg": _shares(store["n_eg"], n_located),
            "share_obs_other": _shares(store["n_other"], n_located),
            "share_obs_null": _shares(store["n_null"], n_located),
            "n_years_with_located_event": n_years,
            "max_magnitude_kt": max_mag,
            "quantity_id": quantity_id(family),
            "source_vintage": source_vintage_for(family),
            "model_version": MODEL_VERSION,
        }
    )
    annual_rows = []
    h3 = cell_frame["h3_index"].to_numpy()
    state = cell_frame["state"].to_numpy()
    abbrev = cell_frame["state_abbrev"].to_numpy()
    for index, (year, _, _) in enumerate(bounds):
        mask = store["n_located_year"][:, index] > 0
        if not np.any(mask):
            continue
        annual_rows.append(
            pd.DataFrame(
                {
                    "h3_index": h3[mask],
                    "year": np.int16(year),
                    "state": state[mask],
                    "state_abbrev": abbrev[mask],
                    "event_family": family,
                    "radius_statute_mi": np.float64(radius),
                    "n_located_events": store["n_located_year"][mask, index].astype(np.int32),
                    "n_distinct_days_ge_50kt": days50_year[mask, index],
                    "n_distinct_days_ge_65kt": days65_year[mask, index],
                    "n_events_ge_50kt": store["n_ge50_year"][mask, index].astype(np.int32),
                    "n_events_ge_65kt": store["n_ge65_year"][mask, index].astype(np.int32),
                    "n_obs_mg": store["n_mg_year"][mask, index].astype(np.int32),
                    "n_obs_eg": store["n_eg_year"][mask, index].astype(np.int32),
                    "n_obs_other": store["n_other_year"][mask, index].astype(np.int32),
                    "n_obs_null": store["n_null_year"][mask, index].astype(np.int32),
                    "quantity_id": quantity_id(family),
                    "model_version": MODEL_VERSION,
                }
            )
        )
    annual = (
        pd.concat(annual_rows, ignore_index=True)
        if annual_rows
        else pd.DataFrame(
            columns=[
                "h3_index",
                "year",
                "state",
                "state_abbrev",
                "event_family",
                "radius_statute_mi",
                "n_located_events",
                "n_distinct_days_ge_50kt",
                "n_distinct_days_ge_65kt",
                "n_events_ge_50kt",
                "n_events_ge_65kt",
                "n_obs_mg",
                "n_obs_eg",
                "n_obs_other",
                "n_obs_null",
                "quantity_id",
                "model_version",
            ]
        )
    )
    return RadiusTables(radius_miles=radius, cells=cell_frame, annual=annual)
