"""Build the SLOSH centroid screen. Does not publish it and does not write a parcel determination."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.surge.classify import QUANTITY_SLOSH, SLOSH_SENTENCE, interpret_slosh_pixel
from open_hazard.expansion.surge.sample import decode_columns, sample_categories, slosh_dir
from open_hazard.expansion.version import MODEL_VERSION
from open_hazard.expansion.wind.build import load_land_cells

SOURCE_VINTAGE = (
    "NOAA NHC National Storm Surge Risk Maps, SLOSH MOM Version 4, high tide, "
    "local file US_SLOSH_MOM_Inundation_v4.zip (content dated 2026-06-17, "
    "categories 1-5 us_CategoryN_MOM_Inundation_HIGH.tif, EPSG:4269, about 10 m). "
    "The mosaic covers the Atlantic and Gulf coasts. It does not cover the Pacific, "
    "Great Lakes, Alaska, or Hawaii."
)


def _write_json(path: Path, payload: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def build_slosh(root: Path | None = None, limit: int | None = None) -> dict:
    cells = load_land_cells()
    if limit is not None:
        cells = cells.iloc[:limit].copy()
    lon = cells["lon"].to_numpy(dtype=np.float64)
    lat = cells["lat"].to_numpy(dtype=np.float64)
    sampled = sample_categories(lon, lat)
    frame = cells.copy()
    frame["resolution"] = 7
    frame["quantity_id"] = QUANTITY_SLOSH
    frame["source_vintage"] = SOURCE_VINTAGE
    frame["model_version"] = MODEL_VERSION
    frame["screening_limitation"] = "community_screen_not_parcel_or_grid_cell"
    frame["vertical_reference"] = "feet_above_ground_as_published_by_nhc"
    errors = []
    inside_any = np.zeros(len(frame), dtype=bool)
    for category, (values, inside) in sampled.items():
        decoded = decode_columns(values, inside)
        prefix = f"slosh_cat{category}"
        frame[f"{prefix}_class"] = decoded["class_value"]
        frame[f"{prefix}_depth_low_ft"] = decoded["depth_low_ft"]
        frame[f"{prefix}_depth_high_ft"] = decoded["depth_high_ft"]
        frame[f"{prefix}_leveed"] = decoded["leveed"]
        frame[f"{prefix}_reason"] = decoded["reason"]
        inside_any |= inside
        # The vector decode and the one-pixel contract have to agree on a sample of rows.
        for index in np.linspace(0, len(frame) - 1, num=min(20, len(frame)), dtype=int):
            pixel = interpret_slosh_pixel(int(values[index]) if inside[index] else None, bool(inside[index]))
            if pixel["reason"] != decoded["reason"][index]:
                errors.append(f"category {category} row {index} reason {decoded['reason'][index]} != {pixel['reason']}")
            if pixel["leveed"] != bool(decoded["leveed"][index]):
                errors.append(f"category {category} row {index} leveed mismatch")
    frame["centroid_inside_any_mosaic"] = inside_any
    if frame["h3_index"].duplicated().any():
        errors.append("duplicate h3_index")
    if not limit and len(frame) != 1_466_386:
        errors.append(f"row count {len(frame)} != 1466386")
    status = "pass" if not errors else "fail"
    out = (root or expansion_root()) / "surge"
    write_parquet(
        frame,
        out / "slosh_hightide_centroid.parquet",
        {
            "quantity_id": QUANTITY_SLOSH,
            "quantity_sentence": SLOSH_SENTENCE,
            "source_vintage": SOURCE_VINTAGE,
            "radius_method": "not_a_radius",
            "gate_status": status,
            "source_dir": str(slosh_dir()),
        },
    )
    report = {
        "status": status,
        "errors": errors,
        "rows": int(len(frame)),
        "centroids_inside_any_mosaic": int(inside_any.sum()),
        "screening_sentence": SLOSH_SENTENCE,
        "partial_limit": limit,
    }
    _write_json(out / "SLOSH_VALIDATION.json", report)
    print(json.dumps({key: report[key] for key in ("status", "rows", "centroids_inside_any_mosaic", "errors")}), flush=True)
    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Sample NHC SLOSH MOM v4 high-tide classes at land-cell centroids")
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    report = build_slosh(limit=args.limit)
    if report["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
