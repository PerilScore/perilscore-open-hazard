"""Neighborhood fuel and slope sample. Not a burn probability and not a 30 m census."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform as warp_transform
from rasterio.windows import Window

from open_hazard.expansion.improve.wildfire_fuel import QUANTITY_ID, fuel_class, neighborhood_summary
from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import MODEL_VERSION
from open_hazard.expansion.wind.build import load_land_cells
from shared.h3_compat import cell_to_boundary_lonlat, cell_to_latlng, latlng_to_cell
from shared.local_data import repo_root

import h3

SENTENCE = (
    "Share of known LANDFIRE LF2024 FBFM40 samples that are burnable, at the H3 "
    "resolution-7 centroid, the cell vertices, and the neighboring cell centroids. "
    "Burnable codes are 101-104, 121-124, 141-149, 161-165, 181-189, and 201-204. "
    "Codes 91-99 are non-burnable. Any other code, including nodata, is unknown and "
    "leaves the denominator. max_burnable_slope_deg is the maximum finite 3DEP slope "
    "among burnable samples only. A null slope is not zero. This is not a burn probability "
    "and not a full 30 m pixel census."
)
BLOCK = 256


def fuel_path() -> Path:
    return repo_root() / "wildfire" / "data" / "landfire" / "fbfm40.tif"


def slope_path() -> Path:
    return repo_root() / "wildfire" / "data" / "terrain" / "3dep_slope" / "slope_deg_3dep.vrt"


def neighbor_cells(cell: str) -> list[str]:
    disk = h3.grid_disk(cell, 1) if hasattr(h3, "grid_disk") else h3.k_ring(cell, 1)
    return sorted(item for item in disk if item != cell)


def neighborhood_points(cell: str) -> list[tuple[str, float, float]]:
    lat, lon = cell_to_latlng(cell)
    points = [("centroid", lat, lon)]
    ring = cell_to_boundary_lonlat(cell)
    if len(ring) > 1 and ring[0] == ring[-1]:
        ring = ring[:-1]
    for index, (vertex_lon, vertex_lat) in enumerate(ring):
        points.append((f"vertex_{index}", vertex_lat, vertex_lon))
    for index, neighbor in enumerate(neighbor_cells(cell)):
        neighbor_lat, neighbor_lon = cell_to_latlng(neighbor)
        points.append((f"neighbor_centroid_{index}", neighbor_lat, neighbor_lon))
    return points


def _sample_raster(path: Path, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    values = np.full(len(lon), np.nan, dtype=np.float64)
    with rasterio.open(path) as dataset:
        if dataset.crs is None:
            xs, ys = lon, lat
        else:
            xs, ys = warp_transform("EPSG:4326", dataset.crs, lon.tolist(), lat.tolist())
            xs = np.asarray(xs, dtype=np.float64)
            ys = np.asarray(ys, dtype=np.float64)
        rows, cols = rasterio.transform.rowcol(dataset.transform, xs, ys)
        rows = np.asarray(rows, dtype=np.int64)
        cols = np.asarray(cols, dtype=np.int64)
        inside = (rows >= 0) & (rows < dataset.height) & (cols >= 0) & (cols < dataset.width)
        if not inside.any():
            return values
        nodata = dataset.nodata
        block_row = np.where(inside, rows // BLOCK, -1)
        block_col = np.where(inside, cols // BLOCK, -1)
        key = np.where(inside, block_row.astype(np.int64) * 10_000_000 + block_col.astype(np.int64), -1)
        order = np.argsort(key, kind="mergesort")
        ordered = key[order]
        start = int(np.searchsorted(ordered, 0))
        unique, starts, counts = np.unique(ordered[start:], return_index=True, return_counts=True)
        for item, offset, count in zip(unique, starts, counts, strict=True):
            item = int(item)
            row0 = item // 10_000_000
            col0 = item % 10_000_000
            window = Window(
                col0 * BLOCK,
                row0 * BLOCK,
                min(BLOCK, dataset.width - col0 * BLOCK),
                min(BLOCK, dataset.height - row0 * BLOCK),
            )
            data = dataset.read(1, window=window, masked=True)
            chosen = order[start + int(offset) : start + int(offset) + int(count)]
            local_row = rows[chosen] - row0 * BLOCK
            local_col = cols[chosen] - col0 * BLOCK
            sampled = np.asarray(data[local_row, local_col], dtype=np.float64)
            if nodata is not None:
                sampled = np.where(sampled == float(nodata), np.nan, sampled)
            values[chosen] = sampled
    return values


def summarize_cells(cells: pd.DataFrame) -> pd.DataFrame:
    roles: list[str] = []
    owners: list[str] = []
    lats: list[float] = []
    lons: list[float] = []
    for cell in cells["h3_index"].tolist():
        for role, lat, lon in neighborhood_points(cell):
            roles.append(role)
            owners.append(cell)
            lats.append(lat)
            lons.append(lon)
    lat = np.asarray(lats, dtype=np.float64)
    lon = np.asarray(lons, dtype=np.float64)
    print(f"wildfire samples {len(lat)}", flush=True)
    fuel = _sample_raster(fuel_path(), lon, lat)
    slope = _sample_raster(slope_path(), lon, lat)
    grouped: dict[str, list[tuple[object, object]]] = {}
    for cell, fuel_value, slope_value in zip(owners, fuel, slope, strict=True):
        grouped.setdefault(cell, []).append((fuel_value, slope_value))
    records = []
    for row in cells.itertuples(index=False):
        pairs = grouped[row.h3_index]
        summary = neighborhood_summary([item[0] for item in pairs], [item[1] for item in pairs])
        records.append(
            {
                "h3_index": row.h3_index,
                "resolution": 7,
                "lat": row.lat,
                "lon": row.lon,
                "state": row.state,
                "state_abbrev": row.state_abbrev,
                **summary,
                "model_version": MODEL_VERSION,
                "sampling_roles": len(pairs),
            }
        )
    return pd.DataFrame(records)


def build_wildfire(root: Path | None = None, limit: int | None = None) -> dict:
    if not fuel_path().is_file() or not slope_path().is_file():
        raise FileNotFoundError("LANDFIRE FBFM40 or 3DEP slope mosaic is not on disk")
    cells = load_land_cells()
    if limit is not None:
        places = [
            ("Oklahoma City", 35.4676, -97.5164),
            ("Miami", 25.7617, -80.1918),
            ("Denver", 39.7392, -104.9903),
            ("Seattle", 47.6062, -122.3321),
            ("Atlanta", 33.7490, -84.3880),
        ]
        chosen = []
        for name, lat, lon in places:
            cell = latlng_to_cell(lat, lon, 7)
            match = cells.loc[cells["h3_index"] == cell]
            if match.empty:
                continue
            row = match.iloc[0].to_dict()
            row["place"] = name
            chosen.append(row)
        cells = pd.DataFrame(chosen)
    frame = summarize_cells(cells)
    errors = []
    if frame.empty:
        errors.append("no cells sampled")
    if frame["quantity_id"].ne(QUANTITY_ID).any():
        errors.append("quantity_id changed")
    if frame["burnable_fuel_share"].dropna().lt(0).any() or frame["burnable_fuel_share"].dropna().gt(1).any():
        errors.append("burnable share is outside 0-1")
    status = "pass" if not errors and limit is None else ("pass" if not errors else "fail")
    if limit is not None:
        status = "sentinel_only" if not errors else "fail"
    out = (root or expansion_root()) / "wildfire"
    name = "neighborhood_sentinels.parquet" if limit is not None else "neighborhood.parquet"
    write_parquet(
        frame,
        out / name,
        {
            "quantity_id": QUANTITY_ID,
            "quantity_sentence": SENTENCE,
            "source_vintage": "LANDFIRE LF2024 FBFM40 and 3DEP slope degrees",
            "radius_method": "not_a_radius",
            "gate_status": status,
        },
    )
    report = {
        "status": status,
        "errors": errors,
        "rows": int(len(frame)),
        "mean_burnable_share": None if frame["burnable_fuel_share"].dropna().empty else float(frame["burnable_fuel_share"].mean()),
        "full_grid": limit is None,
    }
    target = assert_writable(out / ("SENTINEL_VALIDATION.json" if limit is not None else "VALIDATION.json"))
    target.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(json.dumps(report), flush=True)
    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Sample neighborhood burnable fuel and slope")
    parser.add_argument("--sentinels", action="store_true")
    args = parser.parse_args()
    report = build_wildfire(limit=1 if args.sentinels else None)
    if report["status"] == "fail":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
