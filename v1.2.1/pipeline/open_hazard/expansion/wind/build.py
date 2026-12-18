"""Build the wind expansion products. Does not publish them."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root, land_grid_path, source_storm_dir
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.wind.aggregate import accumulate
from open_hazard.expansion.wind.constants import (
    ALL_RADIUS_MILES,
    BASELINE_RADIUS_MILES,
    INLAND_BASELINE_FAMILY,
    QUANTITY_SENTENCE,
    quantity_id,
)
from open_hazard.expansion.wind.extract import extract_directory
from open_hazard.expansion.wind.geometry import RADIUS_METHOD
from open_hazard.expansion.wind.validate import gate_cells, sentinel_errors

PLACES = [
    ("Oklahoma City", 35.4676, -97.5164),
    ("Dallas", 32.7767, -96.7970),
    ("Wichita", 37.6872, -97.3301),
    ("Chicago", 41.8781, -87.6298),
    ("Miami", 25.7617, -80.1918),
    ("Seattle", 47.6062, -122.3321),
    ("Denver", 39.7392, -104.9903),
    ("Atlanta", 33.7490, -84.3880),
]

FAMILY_RADII = {
    "thunderstorm_wind": ALL_RADIUS_MILES,
    "high_wind": ALL_RADIUS_MILES,
    "strong_wind": ALL_RADIUS_MILES,
    "marine_thunderstorm_wind": (BASELINE_RADIUS_MILES,),
    "marine_high_wind": (BASELINE_RADIUS_MILES,),
    "marine_strong_wind": (BASELINE_RADIUS_MILES,),
}


def load_land_cells(path: Path | None = None) -> pd.DataFrame:
    grid = pd.read_parquet(path or land_grid_path())
    return pd.DataFrame(
        {
            "h3_index": grid["h3_cell"].astype(str),
            "lat": grid["lat"].astype(float),
            "lon": grid["lon"].astype(float),
            "state": grid["state"].astype(str),
            "state_abbrev": grid["state_abbrev"].astype(str),
        }
    )


def _write_json(path: Path, payload: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def write_events(events: pd.DataFrame, coverage: dict, root: Path) -> None:
    wind = root / "wind"
    write_parquet(
        events,
        wind / "wind_events_raw.parquet",
        {
            "quantity_id": "ncei_wind_event_extract_not_a_cell_rate",
            "quantity_sentence": (
                "One NCEI wind row. event_family is not combined. "
                "Unlocated rows are kept here and are not assigned to a cell."
            ),
            "source_url": "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/",
        },
    )
    _write_json(wind / "coverage.json", coverage)


def write_family(events: pd.DataFrame, cells: pd.DataFrame, family: str, radii: tuple[float, ...], root: Path) -> dict:
    tables, stats = accumulate(events, cells, family, radii)
    reports = {}
    for radius, table in tables.items():
        folder = root / "wind" / family / f"radius_{radius:g}mi"
        errors = gate_cells(table.cells, table.annual, len(cells), family, radius)
        usable = events.loc[
            (events["event_family"] == family)
            & events["in_baseline"].astype(bool)
            & (events["location_status"] == "located")
            & (events["date_status"] == "ok")
            & (events["magnitude_status"] == "usable")
        ]
        if family == INLAND_BASELINE_FAMILY and radius == BASELINE_RADIUS_MILES:
            errors.extend(sentinel_errors(table.cells, usable, PLACES, radius))
        status = "pass" if not errors else "fail"
        write_parquet(
            table.cells,
            folder / "cells.parquet",
            {
                "quantity_id": quantity_id(family),
                "quantity_sentence": QUANTITY_SENTENCE,
                "event_family": family,
                "radius_statute_mi": radius,
                "radius_method": RADIUS_METHOD,
                "gate_status": status,
            },
        )
        write_parquet(
            table.annual,
            folder / "annual.parquet",
            {
                "quantity_id": quantity_id(family),
                "quantity_sentence": (
                    "Cell-year slice of the radius file. A cell-year absent from this file "
                    "has zero located usable events. The cell summary still has the zero."
                ),
                "event_family": family,
                "radius_statute_mi": radius,
                "gate_status": status,
            },
        )
        report = {
            "status": status,
            "errors": errors,
            "stats": stats,
            "cells": int(len(table.cells)),
            "annual_rows": int(len(table.annual)),
            "cells_with_events": int((table.cells["n_located_events"] > 0).sum()),
            "max_days_ge_50kt": int(table.cells["n_distinct_days_ge_50kt"].max()),
            "max_days_ge_65kt": int(table.cells["n_distinct_days_ge_65kt"].max()),
        }
        _write_json(folder / "validation.json", report)
        reports[f"{family}:{radius:g}"] = report
        print(
            f"{family} {radius:g} mi status={status} cells_with_events={report['cells_with_events']}",
            flush=True,
        )
    return reports


def build_all(root: Path | None = None, families: dict[str, tuple[float, ...]] | None = None) -> dict:
    out = root or expansion_root()
    events, coverage = extract_directory(source_storm_dir())
    expected = list(range(1996, 2025))
    years = [item["year"] for item in coverage["files"]]
    if years != expected:
        raise RuntimeError(f"storm-event years {years} != {expected}")
    baseline_years = [year for year in years if 2005 <= year <= 2024]
    if baseline_years != list(range(2005, 2025)):
        raise RuntimeError("baseline files 2005-2024 are incomplete")
    write_events(events, coverage, out)
    cells = load_land_cells()
    reports = {}
    for family, radii in (families or FAMILY_RADII).items():
        reports.update(write_family(events, cells, family, radii, out))
    summary = {
        "status": "pass" if all(item["status"] == "pass" for item in reports.values()) else "fail",
        "products": reports,
        "wind_rows": coverage["wind_rows"],
        "location_status": coverage["location_status"],
    }
    _write_json(out / "wind" / "BUILD_REPORT.json", summary)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Build NCEI wind expansion products")
    parser.add_argument("--root", type=Path, default=None)
    args = parser.parse_args()
    summary = build_all(args.root)
    print(json.dumps({"status": summary["status"], "wind_rows": summary["wind_rows"]}))
    if summary["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
