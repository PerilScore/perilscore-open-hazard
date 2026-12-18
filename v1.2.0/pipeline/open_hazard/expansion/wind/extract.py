"""Read NCEI Storm Events wind rows into one raw table. Nothing is geocoded."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from open_hazard.expansion.version import BASELINE_END_YEAR, BASELINE_START_YEAR
from open_hazard.expansion.wind.constants import (
    CONVECTIVE_FAMILIES,
    EVENT_TYPE_TO_FAMILY,
    IMPLAUSIBLE_MAGNITUDE_KT,
)

USE_COLUMNS = [
    "EVENT_ID",
    "STATE",
    "YEAR",
    "EVENT_TYPE",
    "CZ_TYPE",
    "CZ_NAME",
    "BEGIN_YEARMONTH",
    "BEGIN_DAY",
    "BEGIN_LAT",
    "BEGIN_LON",
    "MAGNITUDE",
    "MAGNITUDE_TYPE",
]


def magnitude_type_class(raw: object) -> str:
    """Preserve MG and EG. Every other non-blank token is OTHER. Blank is NULL."""
    if raw is None or (isinstance(raw, float) and np.isnan(raw)):
        return "NULL"
    text = str(raw).strip().upper()
    if text in {"", "NAN", "NONE", "NULL", "<NA>"}:
        return "NULL"
    if text == "MG":
        return "MG"
    if text == "EG":
        return "EG"
    return "OTHER"


def location_status(lat: float, lon: float) -> str:
    if not np.isfinite(lat) or not np.isfinite(lon):
        return "missing_coordinates"
    if lat == 0.0 and lon == 0.0:
        return "invalid_coordinates"
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return "invalid_coordinates"
    return "located"


def magnitude_status(magnitude_kt: float) -> str:
    if not np.isfinite(magnitude_kt) or magnitude_kt <= 0.0 or magnitude_kt >= IMPLAUSIBLE_MAGNITUDE_KT:
        return "missing"
    return "usable"


def _parse_date(yearmonth: object, day: object) -> tuple[pd.Timestamp | pd.NaT, str]:
    try:
        ym = int(yearmonth)
        dd = int(day)
        year, month = divmod(ym, 100)
        stamp = pd.Timestamp(year=year, month=month, day=dd)
    except (TypeError, ValueError):
        return pd.NaT, "bad_date"
    if stamp.year != year or stamp.month != month or stamp.day != dd:
        return pd.NaT, "bad_date"
    return stamp, "ok"


def events_from_frame(frame: pd.DataFrame, source_file: str, file_year: int) -> pd.DataFrame:
    """Normalize one file's wind rows. Non-wind event types are dropped."""
    missing = [name for name in USE_COLUMNS if name not in frame.columns]
    if missing:
        raise KeyError(f"{source_file} is missing {missing}")
    work = frame.loc[:, USE_COLUMNS].copy()
    work["EVENT_TYPE"] = work["EVENT_TYPE"].astype("string").str.strip()
    work = work.loc[work["EVENT_TYPE"].isin(EVENT_TYPE_TO_FAMILY)].copy()
    if work.empty:
        return _empty()
    family = work["EVENT_TYPE"].map(EVENT_TYPE_TO_FAMILY)
    dates = [
        _parse_date(ym, day)
        for ym, day in zip(work["BEGIN_YEARMONTH"].tolist(), work["BEGIN_DAY"].tolist(), strict=True)
    ]
    event_dates = [item[0] for item in dates]
    date_status = [item[1] for item in dates]
    lat = pd.to_numeric(work["BEGIN_LAT"], errors="coerce").to_numpy(dtype=np.float64)
    lon = pd.to_numeric(work["BEGIN_LON"], errors="coerce").to_numpy(dtype=np.float64)
    magnitude = pd.to_numeric(work["MAGNITUDE"], errors="coerce").to_numpy(dtype=np.float64)
    raw_type = work["MAGNITUDE_TYPE"]
    out = pd.DataFrame(
        {
            "event_id": pd.to_numeric(work["EVENT_ID"], errors="coerce").astype("Int64"),
            "source_year": int(file_year),
            "file_year_column": pd.to_numeric(work["YEAR"], errors="coerce").astype("Int64"),
            "source_file": source_file,
            "event_family": family.to_numpy(),
            "convective": family.isin(CONVECTIVE_FAMILIES).to_numpy(),
            "event_type": work["EVENT_TYPE"].to_numpy(),
            "state": work["STATE"].astype("string").to_numpy(),
            "cz_type": work["CZ_TYPE"].astype("string").to_numpy(),
            "cz_name": work["CZ_NAME"].astype("string").to_numpy(),
            "event_date": event_dates,
            "date_status": date_status,
            "begin_lat": lat,
            "begin_lon": lon,
            "location_status": [location_status(a, b) for a, b in zip(lat, lon, strict=True)],
            "magnitude_kt": magnitude,
            "magnitude_type_raw": raw_type.astype("string").to_numpy(),
            "magnitude_type_class": [magnitude_type_class(value) for value in raw_type.tolist()],
            "magnitude_status": [magnitude_status(value) for value in magnitude],
        }
    )
    out["in_baseline"] = out["source_year"].between(BASELINE_START_YEAR, BASELINE_END_YEAR)
    out["event_date"] = pd.to_datetime(out["event_date"])
    return out.reset_index(drop=True)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "event_id",
            "source_year",
            "file_year_column",
            "source_file",
            "event_family",
            "convective",
            "event_type",
            "state",
            "cz_type",
            "cz_name",
            "event_date",
            "date_status",
            "begin_lat",
            "begin_lon",
            "location_status",
            "magnitude_kt",
            "magnitude_type_raw",
            "magnitude_type_class",
            "magnitude_status",
            "in_baseline",
        ]
    )


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def storm_files(directory: Path) -> list[tuple[int, Path]]:
    found: list[tuple[int, Path]] = []
    for path in sorted(directory.glob("StormEvents_details_*.csv.gz")):
        year = int(path.name.removeprefix("StormEvents_details_").removesuffix(".csv.gz"))
        found.append((year, path))
    return found


def read_storm_file(path: Path, file_year: int) -> pd.DataFrame:
    frame = pd.read_csv(
        path,
        compression="gzip",
        usecols=USE_COLUMNS,
        encoding="latin-1",
        low_memory=False,
    )
    return events_from_frame(frame, path.name, file_year)


def extract_directory(directory: Path) -> tuple[pd.DataFrame, dict]:
    """Read every annual file. The coverage dict records hashes and drop counts."""
    parts: list[pd.DataFrame] = []
    files: list[dict] = []
    for year, path in storm_files(directory):
        frame = read_storm_file(path, year)
        parts.append(frame)
        files.append(
            {
                "year": year,
                "name": path.name,
                "bytes": path.stat().st_size,
                "sha256": file_sha256(path),
                "wind_rows": int(len(frame)),
            }
        )
    events = pd.concat(parts, ignore_index=True) if parts else _empty()
    events = events.sort_values(
        ["source_year", "event_family", "event_id"], kind="mergesort"
    ).reset_index(drop=True)
    coverage = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": files,
        "wind_rows": int(len(events)),
        "by_family": events.groupby("event_family").size().astype(int).to_dict() if len(events) else {},
        "location_status": events.groupby("location_status").size().astype(int).to_dict() if len(events) else {},
        "magnitude_type_class": (
            events.groupby("magnitude_type_class").size().astype(int).to_dict() if len(events) else {}
        ),
        "magnitude_status": events.groupby("magnitude_status").size().astype(int).to_dict() if len(events) else {},
        "date_status": events.groupby("date_status").size().astype(int).to_dict() if len(events) else {},
        "year_column_mismatches": int((events["file_year_column"] != events["source_year"]).sum()) if len(events) else 0,
    }
    return events, coverage
