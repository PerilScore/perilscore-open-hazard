"""Station and containing-cell freeze metrics. 1991–2020 only. No return-period fit."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

from open_hazard.expansion.freeze.ghcn import (
    MISSING_TENTHS,
    iter_accepted_temperatures,
    read_station_inventory,
)
from open_hazard.expansion.freeze.metrics import (
    CLIMATOLOGY_END,
    CLIMATOLOGY_START,
    HARD_FREEZE_C,
    HARD_FREEZE_MIN_DAYS,
    QUANTITY_ID,
    station_freeze_metrics,
)
from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root, land_grid_path
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import MODEL_VERSION
from shared.h3_compat import get_resolution, latlng_to_cell
from shared.local_data import local_data_root

SENTENCE = (
    "GHCN-Daily accepted TMIN and TMAX for stations whose id starts with US or RQ "
    "(Puerto Rico's GHCN country code; Alaska and Hawaii already use US). "
    "A freezing day is TMIN <= 0 C (32 F). A station-year is eligible at 300 accepted days. "
    "A missing day or a non-blank Q_FLAG breaks a consecutive run and is not a freezing day. "
    "Hard-freeze run length is a parameter, hard_freeze_min_days, default 3, at 20 F, 24 F, and 28 F. "
    "Rates use 1991-2020. 2021-2024 accepted days are stored and are not in the rate. "
    "No return period is fit. The cell row is the station in that H3 resolution-7 cell "
    "with the most eligible TMIN years. Cells with no station are absent, not zero."
)


def ghcn_raw_dir() -> Path:
    return local_data_root() / "open_hazard" / "expansion" / "raw" / "ghcn"


def _write_json(path: Path, payload: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _day_index(values: np.ndarray, origin: np.datetime64) -> np.ndarray:
    dates = pd.to_datetime(values.astype(np.int64).astype(str), format="%Y%m%d", errors="coerce")
    return (dates.to_numpy(dtype="datetime64[D]") - origin).astype(np.int64)


def _fill_years(stations: pd.DataFrame, years: range, raw: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    origin = np.datetime64(f"{years.start}-01-01")
    end = np.datetime64(f"{years.stop}-01-01")
    n_days = int((end - origin) / np.timedelta64(1, "D"))
    n_stations = len(stations)
    tmin = np.full((n_stations, n_days), MISSING_TENTHS, dtype=np.int16)
    tmax = np.full((n_stations, n_days), MISSING_TENTHS, dtype=np.int16)
    rejected = np.zeros(n_stations, dtype=np.int32)
    index = pd.Series(np.arange(n_stations), index=stations["station_id"])
    arrays = {"TMIN": tmin, "TMAX": tmax}
    for year in years:
        path = raw / "by_year" / f"{year}.csv.gz"
        if not path.is_file() or path.stat().st_size < 1_000_000:
            raise FileNotFoundError(f"GHCN year file is missing or too small: {path}")
        print(f"GHCN {year}", flush=True)
        for chunk in iter_accepted_temperatures(path):
            known = chunk["station_id"].isin(index.index)
            work = chunk.loc[known]
            if work.empty:
                continue
            day = _day_index(work["yyyymmdd"].to_numpy(), origin)
            valid = (day >= 0) & (day < n_days)
            work = work.loc[valid]
            day = day[valid]
            if len(work) == 0:
                continue
            work = work.copy()
            work["day"] = day
            work = work.drop_duplicates(["station_id", "element", "day"], keep="first")
            rows = index.loc[work["station_id"]].to_numpy()
            day = work["day"].to_numpy(dtype=np.int64)
            tenths = np.rint(work["t_c"].to_numpy(dtype=np.float64) * 10.0).astype(np.int16)
            for element, array in arrays.items():
                mask = work["element"].to_numpy() == element
                if not mask.any():
                    continue
                chosen_rows = rows[mask]
                chosen_days = day[mask]
                empty = array[chosen_rows, chosen_days] == MISSING_TENTHS
                array[chosen_rows[empty], chosen_days[empty]] = tenths[mask][empty]
    return tmin, tmax, rejected, n_days


def _metrics_for_row(tmin_row: np.ndarray, tmax_row: np.ndarray, origin: np.datetime64) -> dict:
    tmin_present = np.flatnonzero(tmin_row != MISSING_TENTHS)
    tmax_present = np.flatnonzero(tmax_row != MISSING_TENTHS)
    if tmin_present.size == 0 and tmax_present.size == 0:
        daily = pd.DataFrame({"date": [date(CLIMATOLOGY_START, 1, 1)], "tmin_c": [np.nan], "tmax_c": [np.nan]})
    else:
        days = np.union1d(tmin_present, tmax_present)
        daily = pd.DataFrame(
            {
                "date": (origin + days.astype("timedelta64[D]")).astype("datetime64[ns]"),
                "tmin_c": np.where(tmin_row[days] == MISSING_TENTHS, np.nan, tmin_row[days] / 10.0),
                "tmax_c": np.where(tmax_row[days] == MISSING_TENTHS, np.nan, tmax_row[days] / 10.0),
            }
        )
    return station_freeze_metrics(daily)


def build_freeze(root: Path | None = None) -> dict:
    raw = ghcn_raw_dir()
    inventory = read_station_inventory(raw / "ghcnd-stations.txt")
    if inventory.empty:
        raise RuntimeError("no US or RQ stations in the GHCN inventory")
    print(f"stations {len(inventory)}", flush=True)
    origin = np.datetime64(f"{CLIMATOLOGY_START}-01-01")
    tmin, tmax, _rejected, _n_days = _fill_years(inventory, range(CLIMATOLOGY_START, CLIMATOLOGY_END + 1), raw)
    recent_counts = _recent_counts(inventory, raw)
    rows = []
    for position, station in enumerate(inventory.itertuples(index=False)):
        metrics = _metrics_for_row(tmin[position], tmax[position], origin)
        cell = latlng_to_cell(float(station.lat), float(station.lon), 7)
        rows.append(
            {
                "station_id": station.station_id,
                "station_name": station.name,
                "lat": float(station.lat),
                "lon": float(station.lon),
                "elevation_m": station.elevation_m,
                "ghcn_state": station.state,
                "h3_index": cell,
                "resolution": get_resolution(cell),
                "n_accepted_tmin_days_2021_2024": int(recent_counts.get(station.station_id, 0)),
                **metrics,
            }
        )
        if position and position % 5000 == 0:
            print(f"metrics {position}/{len(inventory)}", flush=True)
    stations = pd.DataFrame(rows)
    grid = pd.read_parquet(land_grid_path(), columns=["h3_cell"])
    land = set(grid["h3_cell"].astype(str))
    stations["on_conus_land_grid"] = stations["h3_index"].isin(land)
    stations["quantity_id"] = QUANTITY_ID
    stations["model_version"] = MODEL_VERSION
    stations["station_selection"] = "station_row"
    cells = _containing_cells(stations)
    errors = _gate(stations, cells)
    status = "pass" if not errors else "fail"
    out = (root or expansion_root()) / "freeze"
    footer = {
        "quantity_id": QUANTITY_ID,
        "quantity_sentence": SENTENCE,
        "source_url": "https://www.ncei.noaa.gov/pub/data/ghcn/daily/",
        "source_vintage": "NOAA GHCN-Daily by_year 1991-2024 and ghcnd-stations.txt",
        "radius_method": "not_a_radius",
        "gate_status": status,
    }
    write_parquet(stations, out / "stations.parquet", footer)
    write_parquet(cells, out / "cells.parquet", footer)
    report = {
        "status": status,
        "errors": errors,
        "n_stations": int(len(stations)),
        "n_stations_on_conus_land_grid": int(stations["on_conus_land_grid"].sum()),
        "n_cells_with_a_station": int(len(cells)),
        "hard_freeze_thresholds_c": HARD_FREEZE_C,
        "hard_freeze_min_days": HARD_FREEZE_MIN_DAYS,
        "return_period_fit_values": sorted(stations["return_period_fit"].dropna().unique().tolist()),
    }
    _write_json(out / "VALIDATION.json", report)
    print(json.dumps({key: report[key] for key in ("status", "n_stations", "n_cells_with_a_station", "errors")}), flush=True)
    return report


def _recent_counts(stations: pd.DataFrame, raw: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    wanted = set(stations["station_id"])
    for year in range(2021, 2025):
        path = raw / "by_year" / f"{year}.csv.gz"
        if not path.is_file():
            raise FileNotFoundError(path)
        print(f"GHCN recent {year}", flush=True)
        for chunk in iter_accepted_temperatures(path):
            work = chunk.loc[(chunk["element"] == "TMIN") & chunk["station_id"].isin(wanted)]
            if work.empty:
                continue
            for station_id, count in work.groupby("station_id").size().items():
                counts[str(station_id)] = counts.get(str(station_id), 0) + int(count)
    return counts


def _containing_cells(stations: pd.DataFrame) -> pd.DataFrame:
    on_grid = stations.loc[stations["on_conus_land_grid"]].copy()
    if on_grid.empty:
        return on_grid
    counts = on_grid.groupby("h3_index").size().rename("n_stations_in_cell")
    ranked = on_grid.sort_values(
        ["h3_index", "n_years_eligible_tmin", "n_accepted_tmin_days", "station_id"],
        ascending=[True, False, False, True],
        kind="mergesort",
    )
    chosen = ranked.groupby("h3_index", as_index=False).head(1).copy()
    chosen = chosen.merge(counts.reset_index(), on="h3_index", how="left")
    chosen["station_selection"] = "most_complete_tmin_years"
    return chosen.reset_index(drop=True)


def _gate(stations: pd.DataFrame, cells: pd.DataFrame) -> list[str]:
    errors = []
    if not (stations["return_period_fit"] == "not_fit").all():
        errors.append("a return period was fit")
    if stations["resolution"].ne(7).any():
        errors.append("station H3 resolution is not 7")
    incomplete = stations.loc[stations["n_years_eligible_tmin"] == 0, "mean_freezing_days_per_eligible_year"]
    if incomplete.notna().any():
        errors.append("incomplete stations have a freezing-day rate")
    for name, threshold in HARD_FREEZE_C.items():
        column = f"threshold_c_{name}"
        if column not in stations.columns or not np.allclose(stations[column].dropna(), threshold):
            errors.append(f"{column} is not {threshold}")
    if not cells.empty:
        if cells["station_selection"].ne("most_complete_tmin_years").any():
            errors.append("cell selection label is wrong")
        if cells["h3_index"].duplicated().any():
            errors.append("duplicate cell rows")
        if not cells["on_conus_land_grid"].all():
            errors.append("a cell row is off the CONUS land grid")
    outside = stations.loc[stations["ghcn_state"].isin(["AK", "HI", "PR"]), "on_conus_land_grid"]
    if len(outside) and bool(outside.any()):
        errors.append("an AK, HI, or PR station was marked on the CONUS land grid")
    return errors


def main() -> None:
    report = build_freeze()
    if report["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
