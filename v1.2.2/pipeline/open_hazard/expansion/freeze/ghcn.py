"""GHCN-Daily station lines and accepted temperatures.

By-year files have no header:
station id, YYYYMMDD, element, value, mflag, qflag, sflag, observation time.
TMIN and TMAX are tenths of a degree Celsius. -9999 is missing.
A blank Q_FLAG passed the GHCN quality check. Any other flag is rejected.
"""

from __future__ import annotations

import math

import pandas as pd

from open_hazard.expansion.freeze.metrics import ghcn_tenths_to_celsius

# AK and HI use a US id. Puerto Rico uses the RQ country code and STATE = PR.
INCLUDED_ID_PREFIXES = ("US", "RQ")
MISSING_TENTHS = -32768


def parse_station_line(line: str) -> dict:
    """Fixed-width GHCN-Daily station inventory, readme section IV."""
    if len(line) < 71:
        raise ValueError("station line is shorter than the name field")
    elevation = float(line[31:37])
    return {
        "station_id": line[0:11].strip(),
        "lat": float(line[12:20]),
        "lon": float(line[21:30]),
        "elevation_m": None if elevation <= -999.0 else elevation,
        "state": line[38:40].strip(),
        "name": line[41:71].strip(),
        "gsn": line[72:75].strip() if len(line) >= 75 else "",
        "hcn_crn": line[76:79].strip() if len(line) >= 79 else "",
        "wmo": line[80:85].strip() if len(line) >= 85 else "",
    }


def include_station(station_id: str) -> bool:
    return station_id.startswith(INCLUDED_ID_PREFIXES)


def accepted_celsius(value: object, qflag: object) -> float:
    """Blank Q_FLAG is accepted. A flag, -9999, or a non-numeric value is missing."""
    if qflag is not None and not (isinstance(qflag, float) and math.isnan(qflag)):
        text = str(qflag).strip()
        if text and text.lower() not in {"nan", "none", "<na>"}:
            return math.nan
    return ghcn_tenths_to_celsius(value)


def read_station_inventory(path) -> pd.DataFrame:
    rows = []
    with open(path, encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if len(line) < 71:
                continue
            row = parse_station_line(line.rstrip("\n"))
            if include_station(row["station_id"]):
                rows.append(row)
    frame = pd.DataFrame(rows)
    if frame.empty:
        return frame
    return frame.drop_duplicates("station_id", keep="first").reset_index(drop=True)


def iter_accepted_temperatures(path, chunksize: int = 1_000_000):
    """Yield US/RQ TMIN and TMAX rows with an accepted Celsius value. No header is read."""
    names = ["station_id", "yyyymmdd", "element", "value", "mflag", "qflag", "sflag", "obstime"]
    reader = pd.read_csv(
        path,
        header=None,
        names=names,
        usecols=[0, 1, 2, 3, 5],
        chunksize=chunksize,
        dtype={"station_id": "string", "element": "string", "qflag": "string"},
        compression="gzip",
        low_memory=False,
    )
    for chunk in reader:
        station = chunk["station_id"].astype("string")
        keep = station.str.startswith(INCLUDED_ID_PREFIXES) & chunk["element"].isin(["TMIN", "TMAX"])
        work = chunk.loc[keep]
        if work.empty:
            continue
        celsius = [
            accepted_celsius(value, flag)
            for value, flag in zip(work["value"].tolist(), work["qflag"].tolist(), strict=True)
        ]
        out = pd.DataFrame(
            {
                "station_id": work["station_id"].astype(str).to_numpy(),
                "yyyymmdd": pd.to_numeric(work["yyyymmdd"], errors="coerce").to_numpy(),
                "element": work["element"].astype(str).to_numpy(),
                "t_c": np_array(celsius),
            }
        )
        out = out.loc[pd.notna(out["t_c"]) & pd.notna(out["yyyymmdd"])]
        if not out.empty:
            yield out


def np_array(values: list[float]):
    import numpy as np

    return np.asarray(values, dtype=np.float64)
