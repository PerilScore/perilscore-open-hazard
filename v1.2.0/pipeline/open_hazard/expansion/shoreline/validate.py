"""Read-only shoreline sentinels. v1.0.0 Parquet bytes are hashed and not rewritten."""

from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
from shapely.geometry import Polygon

from open_hazard.expansion.paths import expansion_root, shoreline_v1_dir
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.shoreline.audit import file_sha256, write_exclusion_manifest
from open_hazard.expansion.shoreline.distance import (
    LAYER_CONNECTED,
    LAYER_FORESHORE,
    LAYER_OPEN_OCEAN,
    LAYER_TIDAL_ALL,
    NOTICES,
    WaterDistanceIndex,
    prepare_ocean_layer,
    prepare_tidal_layers,
)
from open_hazard.expansion.shoreline.exclusion import ERIE_FORESHORE_IDS

# Published v1.0.0 validation.csv coordinates. Miles there are the comparison, not a second method.
SENTINELS = [
    {"name": "Seattle downtown", "lat": 47.6062, "lon": -122.3321, "ocean_min_mi": 20.0, "connected_max_mi": 2.0},
    {"name": "Annapolis (Chesapeake)", "lat": 38.9784, "lon": -76.4922, "ocean_min_mi": 40.0, "connected_max_mi": 2.0},
    {"name": "Baltimore Inner Harbor", "lat": 39.2856, "lon": -76.6122, "ocean_min_mi": 50.0, "connected_max_mi": 1.0},
    {"name": "Chicago lakefront", "lat": 41.8925, "lon": -87.61, "ocean_min_mi": 400.0, "connected_min_mi": 100.0},
    {"name": "Atlanta (inland control)", "lat": 33.749, "lon": -84.388, "ocean_min_mi": 150.0, "connected_min_mi": 50.0},
    {"name": "Jupiter Inlet Colony oceanfront", "lat": 26.9465, "lon": -80.074},
    {"name": "NYC Midtown", "lat": 40.7549, "lon": -73.984},
    {"name": "Charleston downtown", "lat": 32.7765, "lon": -79.9311},
]

PUBLISHED_MILES = {
    "Seattle downtown": {"open_ocean": 36.125, "tidal_water_including_ocean": 0.356},
    "Annapolis (Chesapeake)": {"open_ocean": 74.888, "tidal_water_including_ocean": 0.234},
    "Baltimore Inner Harbor": {"open_ocean": 87.727, "tidal_water_including_ocean": 0.019},
    "Chicago lakefront": {"open_ocean": 692.998, "tidal_water_including_ocean": 370.461},
    "Atlanta (inland control)": {"open_ocean": 231.686, "tidal_water_including_ocean": 122.824},
    "Jupiter Inlet Colony oceanfront": {"open_ocean": 0.14, "tidal_water_including_ocean": 0.064},
    "NYC Midtown": {"open_ocean": 12.5, "tidal_water_including_ocean": 0.969},
    "Charleston downtown": {"open_ocean": 0.338, "tidal_water_including_ocean": 0.322},
}


def _layer_miles(result: dict, name: str) -> float | None:
    layer = result["layers"].get(name) or {}
    value = layer.get("distance_statute_mi")
    return None if value is None else float(value)


def _flatten(result: dict) -> dict:
    out = {
        "query_kind": result["query_kind"],
        "query_lat": result["query_lat"],
        "query_lon": result["query_lon"],
        "exclusion_applied": result["exclusion_applied"],
        "distance_method": result["distance_method"],
        "crs_note": result["crs_note"],
        "notices": result["notices"],
        "antimeridian_caution": result["antimeridian_caution"],
    }
    for name in (LAYER_OPEN_OCEAN, LAYER_CONNECTED, LAYER_FORESHORE, LAYER_TIDAL_ALL):
        layer = result["layers"].get(name) or {}
        out[f"{name}_mi"] = layer.get("distance_statute_mi")
        out[f"{name}_m"] = layer.get("distance_m")
        out[f"{name}_nearest_lat"] = layer.get("nearest_lat")
        out[f"{name}_nearest_lon"] = layer.get("nearest_lon")
        out[f"{name}_feature_id"] = layer.get("feature_id")
        out[f"{name}_feature_class"] = layer.get("feature_class")
        out[f"{name}_connectivity"] = layer.get("connectivity")
        out[f"{name}_horizontal_accuracy"] = layer.get("horizontal_accuracy")
        out[f"{name}_nearest_on_boundary"] = layer.get("nearest_on_boundary")
        out[f"{name}_source"] = layer.get("source")
    return out


def _check_sentinel(spec: dict, result: dict) -> list[str]:
    errors = []
    ocean = _layer_miles(result, LAYER_OPEN_OCEAN)
    connected = _layer_miles(result, LAYER_CONNECTED)
    if "ocean_min_mi" in spec and (ocean is None or ocean < spec["ocean_min_mi"]):
        errors.append(f"{spec['name']} open ocean {ocean} is not at least {spec['ocean_min_mi']} mi")
    if "connected_max_mi" in spec and (connected is None or connected > spec["connected_max_mi"]):
        errors.append(f"{spec['name']} connected tidal {connected} is not at most {spec['connected_max_mi']} mi")
    if "connected_min_mi" in spec and (connected is None or connected < spec["connected_min_mi"]):
        errors.append(f"{spec['name']} connected tidal {connected} is not at least {spec['connected_min_mi']} mi")
    published = PUBLISHED_MILES.get(spec["name"], {})
    measured = {"open_ocean": ocean, "tidal_water_including_ocean": _layer_miles(result, LAYER_TIDAL_ALL)}
    for key, expected in published.items():
        got = measured[key]
        if got is None:
            errors.append(f"{spec['name']} {key} is missing")
            continue
        # Short ranges must agree with the published spheroid miles. Long ranges are pattern-checked above.
        if expected <= 5.0 and abs(got - expected) > 0.25:
            errors.append(f"{spec['name']} {key} {got:.3f} mi differs from published {expected} by more than 0.25 mi")
    if "not for use in litigation" not in " ".join(result["notices"]):
        errors.append("CUSP litigation notice missing")
    return errors


def _square(lat: float, lon: float, half_deg: float = 0.0002) -> Polygon:
    return Polygon(
        [
            (lon - half_deg, lat - half_deg),
            (lon + half_deg, lat - half_deg),
            (lon + half_deg, lat + half_deg),
            (lon - half_deg, lat + half_deg),
        ]
    )


def load_indexes() -> tuple[WaterDistanceIndex, WaterDistanceIndex, gpd.GeoDataFrame]:
    source = shoreline_v1_dir()
    ocean = prepare_ocean_layer(gpd.read_parquet(source / "ocean_shoreline.parquet"))
    tidal = gpd.read_parquet(source / "tidal_water.parquet")
    included = prepare_tidal_layers(tidal, True)
    excluded_off = prepare_tidal_layers(tidal, False)
    on = WaterDistanceIndex({**included, LAYER_OPEN_OCEAN: ocean}, True)
    off = WaterDistanceIndex({**excluded_off, LAYER_OPEN_OCEAN: ocean}, False)
    return on, off, tidal


def _erie_checks(tidal: gpd.GeoDataFrame, on: WaterDistanceIndex, off: WaterDistanceIndex) -> tuple[list[dict], list[str]]:
    work = tidal.loc[tidal["permanent_identifier"].astype(str).isin(ERIE_FORESHORE_IDS)].copy()
    rows = []
    errors = []
    if len(work) != 8:
        errors.append(f"expected 8 Erie foreshore polygons in the frame, found {len(work)}")
    for row in work.itertuples(index=False):
        identifier = str(row.permanent_identifier)
        point = row.geometry.representative_point()
        hit_off = off.query_point(float(point.y), float(point.x))
        hit_on = on.query_point(float(point.y), float(point.x))
        foreshore_off = _layer_miles(hit_off, LAYER_FORESHORE)
        record = {
            "permanent_identifier": identifier,
            "probe_lat": float(point.y),
            "probe_lon": float(point.x),
            "exclusion_off_foreshore_mi": foreshore_off,
            "exclusion_off_feature_id": hit_off["layers"][LAYER_FORESHORE].get("feature_id"),
            "exclusion_on_open_ocean_mi": _layer_miles(hit_on, LAYER_OPEN_OCEAN),
            "exclusion_on_connected_mi": _layer_miles(hit_on, LAYER_CONNECTED),
            "exclusion_on_foreshore_mi": _layer_miles(hit_on, LAYER_FORESHORE),
            "exclusion_on_tidal_all_mi": _layer_miles(hit_on, LAYER_TIDAL_ALL),
        }
        rows.append(record)
        if foreshore_off is None or foreshore_off > 0.01 or record["exclusion_off_feature_id"] != identifier:
            errors.append(f"{identifier} exclusion-off probe is not on that foreshore polygon")
        for key in (
            "exclusion_on_open_ocean_mi",
            "exclusion_on_connected_mi",
            "exclusion_on_foreshore_mi",
            "exclusion_on_tidal_all_mi",
        ):
            if record[key] is None or record[key] <= 100.0:
                errors.append(f"{identifier} {key}={record[key]} is not farther than 100 miles")
    return rows, errors


def run_validation(root: Path | None = None) -> dict:
    source = shoreline_v1_dir()
    files = ["tidal_water.parquet", "ocean_shoreline.parquet", "coastal_shoreline_classified.parquet"]
    before = {name: file_sha256(source / name) for name in files}
    exclusion = write_exclusion_manifest(root)
    print("exclusion manifest written", flush=True)
    on, off, tidal = load_indexes()
    print("distance indexes ready", flush=True)
    errors: list[str] = []
    if exclusion["delaware_river_pennsylvania_features_kept"] != 42:
        errors.append(
            "Delaware River Pennsylvania features kept = "
            f"{exclusion['delaware_river_pennsylvania_features_kept']}, expected 42"
        )
    sentinels = []
    for spec in SENTINELS:
        result = on.query_point(spec["lat"], spec["lon"])
        item = {"name": spec["name"], **_flatten(result), "published_miles": PUBLISHED_MILES.get(spec["name"])}
        item["errors"] = _check_sentinel(spec, result)
        errors.extend(item["errors"])
        sentinels.append(item)
        print(f"{spec['name']} ocean={item['open_ocean_mi']} connected={item['connected_tidal_waterway_mi']}", flush=True)
    baltimore = next(item for item in SENTINELS if item["name"] == "Baltimore Inner Harbor")
    footprint = on.query_footprint(_square(baltimore["lat"], baltimore["lon"]))
    footprint_row = _flatten(footprint)
    if footprint_row["query_kind"] != "footprint":
        errors.append("Baltimore square was not queried as a footprint")
    erie_rows, erie_errors = _erie_checks(tidal, on, off)
    errors.extend(erie_errors)
    after = {name: file_sha256(source / name) for name in files}
    if before != after:
        errors.append(f"source hashes changed: before={before} after={after}")
    payload = {
        "status": "pass" if not errors else "fail",
        "errors": errors,
        "source_sha256_before": before,
        "source_sha256_after": after,
        "source_left_unchanged": before == after,
        "exclusion": {
            "matches_erie_exclusion": exclusion["audit"]["matches_erie_exclusion"],
            "delaware_river_pennsylvania_features_kept": exclusion["delaware_river_pennsylvania_features_kept"],
            "source_sha256": exclusion["source_sha256"],
        },
        "notices": list(NOTICES),
        "sentinels": sentinels,
        "baltimore_footprint_square_deg": footprint_row,
        "erie_exclusion_probes": erie_rows,
    }
    target = assert_writable((root or expansion_root()) / "shoreline" / "VALIDATION.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    print(json.dumps({"status": payload["status"], "errors": errors[:12]}), flush=True)
    return payload


def main() -> None:
    payload = run_validation()
    if payload["status"] != "pass":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
