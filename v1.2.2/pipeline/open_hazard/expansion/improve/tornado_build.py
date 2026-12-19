"""EF2+ tornadoes whose recorded centerline comes within 10 miles of a cell centroid.

This does not replace the published centerline-crossing count. A missing end at
(0, 0) stays the start point. Segment rows replace the summary chord.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from open_hazard.expansion.improve.tornado_segments import (
    CANDIDATE_RADIUS_MILES,
    CATALOG_YEARS,
    NEIGHBORHOOD_RADIUS_MILES,
    QUANTITY_ID,
    SAMPLE_STEP_M,
    endpoint_missing,
    path_distances_m,
    select_path_rows,
)
from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import MODEL_VERSION
from open_hazard.expansion.wind.build import load_land_cells
from open_hazard.expansion.wind.geometry import chord_m, miles_to_m, sphere_xyz
from shared.local_data import repo_root

SENTENCE = (
    "Count of distinct SPC tornadoes, 1950-2024, with numeric magnitude >= 2 and "
    "magnitude not equal to -9, whose recorded centerline comes within 10 statute "
    "miles of the H3 resolution-7 centroid. Where sg=2 segments exist, those segments "
    "are the path and the sg=1 summary chord is not used. A missing end coordinate of "
    "(0, 0) is the start point only. Candidate points are spaced about 2 km along the "
    "path; the kept distance is the local azimuthal-equidistant point-to-segment "
    "distance centered on the path midpoint. The rate is the count divided by 75. "
    "No path width is applied. A stored zero is a tested land cell."
)


def catalog_path() -> Path:
    return repo_root() / "tornado" / "data" / "1950-2024_all_tornadoes.csv"


def _write_json(path: Path, payload: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def _samples(segment: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    slat, slon = float(segment.slat), float(segment.slon)
    elat, elon = float(segment.elat), float(segment.elon)
    if endpoint_missing(elat, elon):
        return np.array([slat]), np.array([slon])
    # Distance from the end coordinate to the start point. Distance to the segment
    # itself is zero because the end lies on the segment.
    length = float(path_distances_m([elat], [elon], slat, slon, slat, slon)[0])
    if length == 0.0:
        return np.array([slat]), np.array([slon])
    steps = np.linspace(0.0, 1.0, int(math.ceil(length / SAMPLE_STEP_M)) + 1)
    return slat + (elat - slat) * steps, slon + (elon - slon) * steps


def build_tornado(root: Path | None = None, workers: int = 4) -> dict:
    catalog = pd.read_csv(catalog_path())
    segments = select_path_rows(catalog).reset_index(drop=True)
    if segments.empty:
        raise RuntimeError("no EF2+ path rows")
    point_lat = []
    point_lon = []
    point_seg = []
    for index, segment in enumerate(segments.itertuples(index=False)):
        lats, lons = _samples(segment)
        point_lat.append(lats)
        point_lon.append(lons)
        point_seg.append(np.full(len(lats), index, dtype=np.int32))
    sample_lat = np.concatenate(point_lat)
    sample_lon = np.concatenate(point_lon)
    sample_seg = np.concatenate(point_seg)
    print(f"tornado segments={len(segments)} samples={len(sample_seg)}", flush=True)
    tree = cKDTree(sphere_xyz(sample_lat, sample_lon))
    cells = load_land_cells()
    cell_lat = cells["lat"].to_numpy(dtype=np.float64)
    cell_lon = cells["lon"].to_numpy(dtype=np.float64)
    cell_xyz = sphere_xyz(cell_lat, cell_lon)
    radius = chord_m(miles_to_m(CANDIDATE_RADIUS_MILES))
    exact = miles_to_m(NEIGHBORHOOD_RADIUS_MILES)
    seg_cells: dict[int, list[int]] = {}
    chunk = 200_000
    for start in range(0, len(cells), chunk):
        end = min(start + chunk, len(cells))
        hits = tree.query_ball_point(cell_xyz[start:end], radius, workers=workers)
        for offset, hit in enumerate(hits):
            if not hit:
                continue
            cell_index = start + offset
            seen = set()
            for point_index in hit:
                seg = int(sample_seg[point_index])
                if seg in seen:
                    continue
                seen.add(seg)
                seg_cells.setdefault(seg, []).append(cell_index)
        print(f"tornado candidate cells {end}/{len(cells)}", flush=True)
    counts = np.zeros(len(cells), dtype=np.int32)
    keys_per_cell: dict[int, set[tuple[int, int]]] = {}
    for seg, cell_indexes in seg_cells.items():
        unique_cells = np.unique(np.asarray(cell_indexes, dtype=np.int64))
        row = segments.iloc[seg]
        distance = path_distances_m(
            cell_lat[unique_cells], cell_lon[unique_cells], row.slat, row.slon, row.elat, row.elon
        )
        close = unique_cells[distance <= exact]
        key = (int(row.yr), int(row.om))
        for cell_index in close:
            keys_per_cell.setdefault(int(cell_index), set()).add(key)
    for index, keys in keys_per_cell.items():
        counts[index] = len(keys)
    out = cells.copy()
    out["resolution"] = 7
    out["n_ef2plus_tracks_within_10mi"] = counts
    out["tracks_per_year"] = counts / CATALOG_YEARS
    out["catalog_start_year"] = 1950
    out["catalog_end_year"] = 2024
    out["catalog_years"] = CATALOG_YEARS
    out["neighborhood_radius_statute_mi"] = NEIGHBORHOOD_RADIUS_MILES
    out["quantity_id"] = QUANTITY_ID
    out["model_version"] = MODEL_VERSION
    errors = []
    if len(out) != 1_466_386:
        errors.append(f"row count {len(out)}")
    if out["h3_index"].duplicated().any():
        errors.append("duplicate h3_index")
    if counts.min() < 0:
        errors.append("negative count")
    status = "pass" if not errors else "fail"
    target = (root or expansion_root()) / "tornado"
    write_parquet(
        out,
        target / "ef2plus_within_10mi.parquet",
        {
            "quantity_id": QUANTITY_ID,
            "quantity_sentence": SENTENCE,
            "source_vintage": "SPC tornado catalog tornado/data/1950-2024_all_tornadoes.csv",
            "radius_method": "aeqd_point_to_segment_10_statute_miles_candidate_samples_2km",
            "gate_status": status,
        },
    )
    report = {
        "status": status,
        "errors": errors,
        "segments": int(len(segments)),
        "sample_points": int(len(sample_seg)),
        "cells_with_a_track": int((counts > 0).sum()),
        "max_tracks": int(counts.max()),
        "rows": int(len(out)),
    }
    _write_json(target / "VALIDATION.json", report)
    print(json.dumps(report), flush=True)
    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Build the 10-mile EF2+ neighborhood counts")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    report = build_tornado(workers=args.workers)
    if report["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
