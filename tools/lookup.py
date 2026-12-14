#!/usr/bin/env python3
"""Print the H3 cell and the matching row for a latitude and longitude.

Stdlib, the h3 library, and pyarrow. No private package imports.
A parquet path may be a local file or an https URL.
"""

from __future__ import annotations

import argparse
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

import h3
import pyarrow.dataset as ds
import pyarrow.parquet as pq

_LEVEL = re.compile(r"level(\d+)")


def lat_lon_to_cell(latitude: float, longitude: float, resolution: int) -> str:
    if hasattr(h3, "latlng_to_cell"):
        return str(h3.latlng_to_cell(latitude, longitude, resolution))
    return str(h3.geo_to_h3(latitude, longitude, resolution))


def h3_resolution(path: Path, schema) -> int:
    meta = schema.metadata or {}
    raw = meta.get(b"h3_resolution")
    if raw is not None:
        text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        if text.strip():
            return int(text.strip())
    match = _LEVEL.search(path.name)
    if match is None:
        raise SystemExit("h3 resolution is not in the parquet footer or the filename")
    return int(match.group(1))


def materialize(source: str) -> tuple[Path, bool]:
    if source.startswith("https://"):
        handle = tempfile.NamedTemporaryFile(prefix="open-hazard-", suffix=".parquet", delete=False)
        handle.close()
        dest = Path(handle.name)
        urllib.request.urlretrieve(source, dest)
        return dest, True
    if source.startswith("http://"):
        raise SystemExit("refusing http; use https or a local file")
    path = Path(source)
    if not path.is_file():
        raise SystemExit(f"parquet file not found: {path}")
    return path, False


def _print_row(row: dict) -> None:
    for key, value in row.items():
        text = "null" if value is None else str(value)
        print(f"{key}: {text}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--latitude", type=float, required=True)
    parser.add_argument("--longitude", type=float, required=True)
    parser.add_argument("--parquet", required=True, help="Local parquet path or https URL.")
    args = parser.parse_args(argv)
    path, temporary = materialize(args.parquet)
    try:
        schema = pq.read_schema(path)
        resolution = h3_resolution(path, schema)
        cell = lat_lon_to_cell(args.latitude, args.longitude, resolution)
        print(f"h3_index: {cell}")
        print(f"h3_resolution: {resolution}")
        table = ds.dataset(str(path), format="parquet").to_table(filter=ds.field("h3_index") == cell)
    finally:
        if temporary:
            path.unlink(missing_ok=True)
    if table.num_rows == 0:
        print("row missing")
        return 1
    for row in table.to_pylist():
        _print_row(row)
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
