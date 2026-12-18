"""Coverage inventory of the published Holland extract. No new wind values are written."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from open_hazard.expansion.paths import expansion_root
from open_hazard.expansion.safety import assert_writable
from shared.local_data import repo_root

QUANTITY_ID = "holland_hurricane_coverage_inventory_no_new_winds"
PUBLISHED = (
    repo_root()
    / "release"
    / "open-hazard-v1.0.6"
    / "layers"
    / "h3_hurricane_open_v1_level7.parquet"
)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_inventory(root: Path | None = None) -> dict:
    before = _sha256(PUBLISHED)
    columns = [
        "h3_index",
        "state_abbrev",
        "wind_100yr_sustained_kt",
        "wind_withheld_reason",
        "n_storms_ts",
        "quantity_id",
        "model_version",
        "source_vintage",
        "resolution",
    ]
    # The published file uses wind_1in100_sustained_kt. Read whichever name exists.
    import pyarrow.parquet as pq

    names = set(pq.read_schema(PUBLISHED).names)
    wind_column = "wind_1in100_sustained_kt" if "wind_1in100_sustained_kt" in names else "wind_100yr_sustained_kt"
    use = [item if item != "wind_100yr_sustained_kt" else wind_column for item in columns]
    frame = pd.read_parquet(PUBLISHED, columns=use)
    after = _sha256(PUBLISHED)
    grouped = frame.groupby("state_abbrev", dropna=False)
    states = []
    for state, part in grouped:
        reason_counts = part["wind_withheld_reason"].fillna("value_present").astype(str).value_counts().to_dict()
        states.append(
            {
                "state_abbrev": None if pd.isna(state) else str(state),
                "n_cells": int(len(part)),
                "n_wind_null": int(part[wind_column].isna().sum()),
                "n_withheld_reason_null": int(part["wind_withheld_reason"].isna().sum()),
                "withheld_reason_counts": {str(key): int(value) for key, value in reason_counts.items()},
            }
        )
    payload = {
        "status": "pass" if before == after else "fail",
        "quantity_id": QUANTITY_ID,
        "new_wind_values_written": False,
        "published_file": str(PUBLISHED),
        "published_sha256_before": before,
        "published_sha256_after": after,
        "published_rows": int(len(frame)),
        "published_resolution": sorted(frame["resolution"].dropna().unique().tolist()),
        "published_quantity_id": sorted(frame["quantity_id"].dropna().astype(str).unique().tolist()),
        "published_model_version": sorted(frame["model_version"].dropna().astype(str).unique().tolist()),
        "states_present": sorted(item["state_abbrev"] or "" for item in states),
        "state_rows": states,
        "gap": (
            "This inventory does not add states and does not rerun the Holland model. "
            "A wider footprint needs a new wind reconstruction. No wind column is copied "
            "into the expansion output."
        ),
    }
    target = assert_writable((root or expansion_root()) / "hurricane" / "COVERAGE_INVENTORY.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": payload["status"], "rows": payload["published_rows"], "states": payload["states_present"]}))
    return payload


def main() -> None:
    payload = build_inventory()
    if payload["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
