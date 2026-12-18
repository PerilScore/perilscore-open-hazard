"""Read-only checks against shoreline-tidal v1.0.0. The source Parquet is not rewritten."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pyarrow.parquet as pq

from open_hazard.expansion.paths import expansion_root, shoreline_v1_dir
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.shoreline.exclusion import (
    ERIE_FORESHORE_IDS,
    EXCLUSION_REASON,
    great_lakes_box,
)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tidal_attribute_frame(path: Path) -> pd.DataFrame:
    table = pq.read_table(
        path,
        columns=["permanent_identifier", "ftype", "nhd_state_extract", "tidal_class", "tidal_basis", "bbox"],
    )
    frame = table.to_pandas()
    bounds = pd.DataFrame(frame["bbox"].tolist())
    frame = pd.concat([frame.drop(columns=["bbox"]), bounds], axis=1)
    frame["cx"] = (frame["xmin"] + frame["xmax"]) / 2.0
    frame["cy"] = (frame["ymin"] + frame["ymax"]) / 2.0
    frame["permanent_identifier"] = frame["permanent_identifier"].astype(str)
    frame["great_lakes_box"] = [
        great_lakes_box(lon, lat) for lon, lat in zip(frame["cx"], frame["cy"], strict=True)
    ]
    return frame


def great_lakes_audit(frame: pd.DataFrame) -> dict:
    inside = frame.loc[frame["great_lakes_box"].notna()].copy()
    ids = sorted(inside["permanent_identifier"].tolist())
    expected = sorted(ERIE_FORESHORE_IDS)
    return {
        "features_inside_great_lakes_boxes": int(len(inside)),
        "permanent_identifiers": ids,
        "matches_erie_exclusion": ids == expected,
        "all_are_pennsylvania_foreshore": bool(
            len(inside)
            and (inside["nhd_state_extract"] == "Pennsylvania").all()
            and (inside["tidal_class"] == "foreshore").all()
            and (inside["ftype"] == 364).all()
        ),
        "exclusion_reason": EXCLUSION_REASON,
    }


def write_exclusion_manifest(root: Path | None = None) -> dict:
    source = shoreline_v1_dir() / "tidal_water.parquet"
    frame = tidal_attribute_frame(source)
    audit = great_lakes_audit(frame)
    if not audit["matches_erie_exclusion"] or not audit["all_are_pennsylvania_foreshore"]:
        raise RuntimeError(f"Great Lakes tidal audit failed: {audit}")
    target_dir = assert_writable((root or expansion_root()) / "shoreline")
    target_dir.mkdir(parents=True, exist_ok=True)
    digest = file_sha256(source)
    payload = {
        "source_parquet": str(source),
        "source_sha256": digest,
        "source_left_unchanged": True,
        "excluded_permanent_identifiers": list(ERIE_FORESHORE_IDS),
        "audit": audit,
        "delaware_river_pennsylvania_features_kept": int(
            (
                (frame["nhd_state_extract"] == "Pennsylvania")
                & frame["great_lakes_box"].isna()
            ).sum()
        ),
    }
    path = target_dir / "EXCLUSION.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return payload
