"""Same point, two flood quantities: published hex area fraction and an NFHL polygon hit."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from open_hazard.expansion.paths import expansion_root
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.surge.classify import QUANTITY_FEMA_HEX, QUANTITY_FEMA_POINT
from open_hazard.expansion.surge.fema import query_point
from shared.h3_compat import get_resolution, latlng_to_cell
from shared.local_data import repo_root

PUBLISHED = repo_root() / "release" / "open-hazard-v1.0.6" / "layers" / "h3_flood_open_v1_level8.parquet"

# Points chosen so the hex fraction and the polygon hit can differ, including inland controls.
PLACES = [
    ("Miami", 25.7617, -80.1918, "FL"),
    ("Miami Beach", 25.7907, -80.1300, "FL"),
    ("New Orleans", 29.9511, -90.0715, "LA"),
    ("Houston", 29.7604, -95.3698, "TX"),
    ("Charleston", 32.7765, -79.9311, "SC"),
    ("New York", 40.7549, -73.9840, "NY"),
    ("Chicago", 41.8781, -87.6298, "IL"),
    ("Atlanta", 33.7490, -84.3880, "GA"),
]


def _hex_lookup(cells: list[str]) -> pd.DataFrame:
    frame = pd.read_parquet(PUBLISHED, columns=["h3_index", "sfha_fraction", "sfha_reason", "quantity_id", "resolution"])
    return frame.loc[frame["h3_index"].isin(cells)].copy()


def build_compare(root: Path | None = None) -> dict:
    wanted = []
    rows = []
    for name, lat, lon, state in PLACES:
        cell = latlng_to_cell(lat, lon, 8)
        wanted.append(cell)
        point = query_point(lat, lon, state)
        rows.append(
            {
                "name": name,
                "lat": lat,
                "lon": lon,
                "state_abbrev": state,
                "h3_index_res8": cell,
                "hex_resolution": get_resolution(cell),
                "point_quantity_id": point.get("quantity_id"),
                "point_reason": point.get("reason"),
                "point_fld_zone": point.get("fld_zone"),
                "point_zone_subty": point.get("zone_subty"),
                "point_coastal_class": point.get("coastal_class"),
                "point_sfha": point.get("sfha"),
                "point_static_bfe_ft": point.get("static_bfe_ft"),
                "point_depth_ft": point.get("depth_ft"),
                "point_limwa": point.get("limwa"),
                "point_limwa_reason": point.get("limwa_reason"),
                "point_vertical_datum": point.get("vertical_datum"),
                "point_vertical_datum_reason": point.get("vertical_datum_reason"),
                "point_vertical_uncertainty": point.get("vertical_uncertainty"),
                "hex_quantity_id": QUANTITY_FEMA_HEX,
            }
        )
    found = _hex_lookup(wanted)
    by_cell = found.set_index("h3_index")
    errors = []
    for row in rows:
        cell = row["h3_index_res8"]
        if cell in by_cell.index:
            hit = by_cell.loc[cell]
            if isinstance(hit, pd.DataFrame):
                hit = hit.iloc[0]
            row["hex_sfha_fraction"] = None if pd.isna(hit["sfha_fraction"]) else float(hit["sfha_fraction"])
            row["hex_sfha_reason"] = None if pd.isna(hit["sfha_reason"]) else str(hit["sfha_reason"])
            row["hex_row_quantity_id"] = str(hit["quantity_id"])
            row["hex_row_present"] = True
        else:
            row["hex_sfha_fraction"] = None
            row["hex_sfha_reason"] = "row_absent_from_published_hex_layer"
            row["hex_row_quantity_id"] = None
            row["hex_row_present"] = False
        if row["point_quantity_id"] == row["hex_quantity_id"]:
            errors.append(f"{row['name']} uses one quantity id for both results")
        if row["point_quantity_id"] != QUANTITY_FEMA_POINT:
            errors.append(f"{row['name']} point quantity id changed")
        if row["hex_resolution"] != 8:
            errors.append(f"{row['name']} hex cell is not resolution 8")
        if row["point_limwa"] is not None or row["point_vertical_datum"] is not None:
            errors.append(f"{row['name']} filled LiMWA or a datum the local extract does not have")
    payload = {
        "status": "pass" if not errors else "fail",
        "errors": errors,
        "published_hex_file": str(PUBLISHED),
        "published_hex_left_unread_as_a_write": True,
        "note": (
            "sfha_fraction is the share of the H3 resolution-8 polygon. "
            "The point fields are the NFHL polygon that contains the coordinate. "
            "A null hex fraction is the published layer's own null, or an absent row. "
            "It is not a zero. The v1 flood Parquet is not rebuilt."
        ),
        "places": rows,
    }
    target = assert_writable((root or expansion_root()) / "flood" / "POINT_VERSUS_HEX.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": payload["status"], "errors": errors, "places": [row["name"] for row in rows]}))
    return payload


def main() -> None:
    payload = build_compare()
    if payload["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
