"""Containing-cell NOAA hail report counts. This does not republish a blended probability."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from hail.return_periods import THRESHOLDS, state_prior_rates
from open_hazard.expansion.improve.hail_counts import (
    OBSERVATION_YEARS,
    QUANTITY_ID,
    credibility_weights,
    dedupe_hail_reports,
)
from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root, source_storm_dir
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import MODEL_VERSION
from open_hazard.expansion.wind.build import load_land_cells
from open_hazard.expansion.wind.extract import file_sha256, location_status, storm_files
from shared.h3_compat import latlng_to_cell

SENTENCE = (
    "Count of NOAA NCEI Storm Events hail reports, 1996-2024, whose begin coordinate "
    "falls in the H3 resolution-7 cell. Reports are deduplicated on local date, "
    "latitude and longitude rounded to 0.01 degree, and size rounded to 0.25 inch. "
    "credibility_weight_unrounded = 1 - exp(-n/20), and credibility_weight_rounded_3dp "
    "is that value rounded to three decimals. State priors are the Poisson "
    "1 - exp(-count / (state cells * 29)) values from hail.return_periods.state_prior_rates. "
    "They are not a blended cell probability. MRMS MESH is not on disk, so there is no radar count. "
    "A stored zero is a tested land cell with no located deduped report."
)


def _write_json(path: Path, payload: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _read_hail(directory: Path) -> tuple[pd.DataFrame, dict]:
    columns = ["EVENT_ID", "STATE", "YEAR", "EVENT_TYPE", "BEGIN_YEARMONTH", "BEGIN_DAY", "BEGIN_LAT", "BEGIN_LON", "MAGNITUDE"]
    parts = []
    files = []
    found = storm_files(directory)
    years = [year for year, _path in found]
    if years != list(range(1996, 2025)):
        raise RuntimeError(f"hail source years {years} are not 1996-2024")
    for year, path in found:
        frame = pd.read_csv(path, compression="gzip", usecols=columns, encoding="latin-1", low_memory=False)
        frame = frame.loc[frame["EVENT_TYPE"].astype(str).str.strip().eq("Hail")].copy()
        frame["source_year"] = year
        frame["source_file"] = path.name
        parts.append(frame)
        files.append({"year": year, "name": path.name, "sha256": file_sha256(path), "hail_rows": int(len(frame))})
        print(f"hail {year} rows={len(frame)}", flush=True)
    raw = pd.concat(parts, ignore_index=True)
    dates = pd.to_datetime(
        dict(
            year=raw["BEGIN_YEARMONTH"].astype(int) // 100,
            month=raw["BEGIN_YEARMONTH"].astype(int) % 100,
            day=raw["BEGIN_DAY"].astype(int),
        ),
        errors="coerce",
    )
    lat = pd.to_numeric(raw["BEGIN_LAT"], errors="coerce").to_numpy(dtype=np.float64)
    lon = pd.to_numeric(raw["BEGIN_LON"], errors="coerce").to_numpy(dtype=np.float64)
    size = pd.to_numeric(raw["MAGNITUDE"], errors="coerce").to_numpy(dtype=np.float64)
    events = pd.DataFrame(
        {
            "event_id": raw["EVENT_ID"].to_numpy(),
            "source_year": raw["source_year"].to_numpy(),
            "source_file": raw["source_file"].to_numpy(),
            "state_raw": raw["STATE"].astype(str).to_numpy(),
            "event_date": dates,
            "lat": lat,
            "lon": lon,
            "hail_size_in": size,
            "location_status": [location_status(a, b) for a, b in zip(lat, lon, strict=True)],
        }
    )
    return events, {"files": files, "hail_rows": int(len(events))}


def build_hail(root: Path | None = None) -> dict:
    events, coverage = _read_hail(source_storm_dir())
    located = events.loc[
        (events["location_status"] == "located") & events["event_date"].notna() & np.isfinite(events["hail_size_in"])
    ].copy()
    deduped = dedupe_hail_reports(located)
    deduped["h3_index"] = [
        latlng_to_cell(lat, lon, 7) for lat, lon in zip(deduped["lat"].tolist(), deduped["lon"].tolist(), strict=True)
    ]
    cells = load_land_cells()
    state_name = {value.upper(): value for value in cells["state"].astype(str).unique()}
    deduped["state"] = deduped["state_raw"].str.upper().map(state_name)
    unmapped = int(deduped["state"].isna().sum())
    priors = state_prior_rates(deduped.loc[deduped["state"].notna(), ["state", "hail_size_in"]], cells, OBSERVATION_YEARS)
    deduped["ge_1in"] = (deduped["hail_size_in"] >= 1.0).astype(int)
    deduped["ge_2in"] = (deduped["hail_size_in"] >= 2.0).astype(int)
    summary = deduped.groupby("h3_index").agg(
        n_reports=("hail_size_in", "size"),
        n_reports_ge_1in=("ge_1in", "sum"),
        n_reports_ge_2in=("ge_2in", "sum"),
        max_hail_size_in=("hail_size_in", "max"),
        n_years_with_report=("source_year", "nunique"),
    )
    out = cells.merge(summary, left_on="h3_index", right_index=True, how="left")
    for column in ("n_reports", "n_reports_ge_1in", "n_reports_ge_2in", "n_years_with_report"):
        out[column] = out[column].fillna(0).astype(int)
    weights = [credibility_weights(count) for count in out["n_reports"].tolist()]
    out["credibility_weight_unrounded"] = [item[0] for item in weights]
    out["credibility_weight_rounded_3dp"] = [item[1] for item in weights]
    out["mean_reports_per_year"] = out["n_reports"] / OBSERVATION_YEARS
    out["observation_years"] = OBSERVATION_YEARS
    out["observation_start_year"] = 1996
    out["observation_end_year"] = 2024
    out = out.merge(priors, on="state", how="left")
    for suffix in THRESHOLDS:
        fraction = out[f"prior_p_{suffix}_annual"]
        out[f"prior_p_{suffix}_annual_percent"] = fraction * 100.0
    out["resolution"] = 7
    out["quantity_id"] = QUANTITY_ID
    out["model_version"] = MODEL_VERSION
    out["mrms_mesh"] = "not_on_disk"
    errors = []
    if len(out) != len(cells):
        errors.append("cell row count changed")
    if out["h3_index"].duplicated().any():
        errors.append("duplicate h3_index")
    if (out["credibility_weight_rounded_3dp"] - out["credibility_weight_unrounded"]).abs().max() > 0.0005 + 1e-9:
        errors.append("rounded credibility is more than half a thousandth from the unrounded value")
    zero = out.loc[out["n_reports"] == 0, "credibility_weight_unrounded"]
    if not np.allclose(zero, 0.0):
        errors.append("a zero-report cell has a non-zero credibility weight")
    status = "pass" if not errors else "fail"
    target = (root or expansion_root()) / "hail"
    footer = {
        "quantity_id": QUANTITY_ID,
        "quantity_sentence": SENTENCE,
        "source_url": "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/",
        "source_vintage": "NOAA NCEI Storm Events hail reports 1996-2024",
        "radius_method": "containing_cell_not_a_radius",
        "gate_status": status,
    }
    write_parquet(out, target / "cells.parquet", footer)
    write_parquet(
        deduped,
        target / "reports_deduped.parquet",
        {**footer, "quantity_sentence": "Deduped hail reports. This is not a cell rate."},
    )
    report = {
        "status": status,
        "errors": errors,
        "raw_hail_rows": int(len(events)),
        "located_rows": int(len(located)),
        "deduped_rows": int(len(deduped)),
        "unmapped_state_reports": unmapped,
        "cells_with_reports": int((out["n_reports"] > 0).sum()),
        "mrms_mesh": "not_on_disk",
        "coverage": coverage,
    }
    _write_json(target / "VALIDATION.json", report)
    print(json.dumps({key: report[key] for key in ("status", "deduped_rows", "cells_with_reports", "errors")}), flush=True)
    return report


def main() -> None:
    report = build_hail()
    if report["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
