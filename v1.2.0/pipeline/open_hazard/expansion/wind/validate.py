"""Gates for one wind family/radius. A failure list means the file is not releasable."""

from __future__ import annotations

import numpy as np
import pandas as pd

from open_hazard.expansion.version import N_BASELINE_YEARS
from open_hazard.expansion.wind.geometry import miles_to_m, within_radius
from open_hazard.layers._common import forbidden_column_reason
from shared.h3_compat import get_resolution, latlng_to_cell

CELL_COUNT_COLUMNS = (
    "n_located_events",
    "n_distinct_days_ge_50kt",
    "n_distinct_days_ge_65kt",
    "n_events_ge_50kt",
    "n_events_ge_65kt",
    "n_events_below_50kt",
    "n_obs_mg",
    "n_obs_eg",
    "n_obs_other",
    "n_obs_null",
    "n_years_with_located_event",
)


def gate_cells(cells: pd.DataFrame, annual: pd.DataFrame, expected_rows: int, family: str, radius: float) -> list[str]:
    errors: list[str] = []
    for name in cells.columns:
        reason = forbidden_column_reason(str(name))
        if reason:
            errors.append(reason)
    if len(cells) != expected_rows:
        errors.append(f"row count {len(cells)} != land grid {expected_rows}")
    if cells["h3_index"].duplicated().any():
        errors.append("duplicate h3_index")
    if not (cells["resolution"] == 7).all():
        errors.append("resolution is not 7")
    if not np.isclose(cells["radius_statute_mi"].to_numpy(), radius).all():
        errors.append("radius column does not match the file radius")
    if not (cells["event_family"] == family).all():
        errors.append("event_family mixed inside one file")
    if not (cells["n_source_years"] == N_BASELINE_YEARS).all():
        errors.append("n_source_years is not 20")
    if (cells["n_distinct_days_ge_65kt"] > cells["n_distinct_days_ge_50kt"]).any():
        errors.append("65-knot days exceed 50-knot days")
    if (cells["n_events_ge_65kt"] > cells["n_events_ge_50kt"]).any():
        errors.append("65-knot events exceed 50-knot events")
    if (cells["n_events_ge_50kt"] + cells["n_events_below_50kt"] != cells["n_located_events"]).any():
        errors.append("50-knot split does not add up to located events")
    classes = cells["n_obs_mg"] + cells["n_obs_eg"] + cells["n_obs_other"] + cells["n_obs_null"]
    if (classes != cells["n_located_events"]).any():
        errors.append("MG/EG/OTHER/NULL counts do not add up")
    expected_mean_50 = cells["n_distinct_days_ge_50kt"] / N_BASELINE_YEARS
    expected_mean_65 = cells["n_distinct_days_ge_65kt"] / N_BASELINE_YEARS
    if not np.allclose(cells["mean_distinct_days_per_year_ge_50kt"], expected_mean_50):
        errors.append("50-knot mean is not count/20")
    if not np.allclose(cells["mean_distinct_days_per_year_ge_65kt"], expected_mean_65):
        errors.append("65-knot mean is not count/20")
    empty = cells["n_located_events"] == 0
    shares = cells.loc[~empty, ["share_obs_mg", "share_obs_eg", "share_obs_other", "share_obs_null"]]
    if len(shares) and not np.allclose(shares.sum(axis=1).to_numpy(), 1.0):
        errors.append("observation shares do not sum to 1")
    if cells.loc[empty, ["share_obs_mg", "share_obs_eg", "share_obs_other", "share_obs_null"]].notna().any().any():
        errors.append("shares are filled on a cell with no events")
    if (cells.loc[empty, "max_magnitude_kt"].notna()).any():
        errors.append("max magnitude is filled on a cell with no events")
    if (cells.loc[~empty, "max_magnitude_kt"].isna()).any():
        errors.append("max magnitude is null on a cell with events")
    for column in CELL_COUNT_COLUMNS:
        if (cells[column] < 0).any():
            errors.append(f"{column} is negative")
    cells_with = set(cells.loc[cells["n_located_events"] > 0, "h3_index"].astype(str))
    annual_cells = set(annual["h3_index"].astype(str)) if len(annual) else set()
    if cells_with != annual_cells:
        errors.append("annual cell set does not match cells with events")
    if len(annual):
        grouped = (
            annual.groupby("h3_index", sort=False)[
                ["n_located_events", "n_distinct_days_ge_50kt", "n_distinct_days_ge_65kt"]
            ]
            .sum()
            .astype(int)
        )
        joined = cells.set_index("h3_index")[
            ["n_located_events", "n_distinct_days_ge_50kt", "n_distinct_days_ge_65kt"]
        ]
        grouped = grouped.rename(columns=lambda name: f"{name}_annual")
        joined = joined.rename(columns=lambda name: f"{name}_cell")
        common = grouped.join(joined)
        for column in ("n_located_events", "n_distinct_days_ge_50kt", "n_distinct_days_ge_65kt"):
            if not (common[f"{column}_annual"] == common[f"{column}_cell"]).all():
                errors.append(f"annual {column} does not sum to the cell")
        if (annual["n_distinct_days_ge_65kt"] > annual["n_distinct_days_ge_50kt"]).any():
            errors.append("annual 65-knot days exceed 50-knot days")
    return errors


def brute_force_cell(
    cell_lat: float,
    cell_lon: float,
    events: pd.DataFrame,
    radius_miles: float,
) -> dict[str, int]:
    """Independent count using the same sphere test as the builder."""
    if events.empty:
        return {
            "n_located_events": 0,
            "n_distinct_days_ge_50kt": 0,
            "n_distinct_days_ge_65kt": 0,
            "n_events_ge_50kt": 0,
            "n_events_ge_65kt": 0,
            "n_obs_mg": 0,
            "n_obs_eg": 0,
        }
    keep = within_radius(
        np.full(len(events), cell_lat),
        np.full(len(events), cell_lon),
        events["begin_lat"].to_numpy(dtype=np.float64),
        events["begin_lon"].to_numpy(dtype=np.float64),
        miles_to_m(radius_miles),
    )
    hit = events.loc[keep]
    days50 = set(hit.loc[hit["magnitude_kt"] >= 50, "event_date"].dt.date)
    days65 = set(hit.loc[hit["magnitude_kt"] >= 65, "event_date"].dt.date)
    return {
        "n_located_events": int(len(hit)),
        "n_distinct_days_ge_50kt": len(days50),
        "n_distinct_days_ge_65kt": len(days65),
        "n_events_ge_50kt": int((hit["magnitude_kt"] >= 50).sum()),
        "n_events_ge_65kt": int((hit["magnitude_kt"] >= 65).sum()),
        "n_obs_mg": int((hit["magnitude_type_class"] == "MG").sum()),
        "n_obs_eg": int((hit["magnitude_type_class"] == "EG").sum()),
    }


def sentinel_errors(
    cells: pd.DataFrame,
    events: pd.DataFrame,
    places: list[tuple[str, float, float]],
    radius_miles: float,
) -> list[str]:
    errors = []
    for name, lat, lon in places:
        index = latlng_to_cell(lat, lon, 7)
        row = cells.loc[cells["h3_index"] == index]
        if row.empty:
            errors.append(f"{name} cell {index} is not in the land grid")
            continue
        got = row.iloc[0]
        if get_resolution(index) != 7:
            errors.append(f"{name} index is not resolution 7")
        expected = brute_force_cell(float(got["lat"]), float(got["lon"]), events, radius_miles)
        for key, value in expected.items():
            if int(got[key]) != int(value):
                errors.append(f"{name} {key}: file {int(got[key])} != brute force {int(value)}")
    return errors
