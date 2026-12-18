"""FEMA NFHL polygon at each CONUS resolution-7 land-cell centroid.

This is the exact NFHL polygon that contains the cell centroid. It is not the
published resolution-8 hex area fraction (sfha_fraction), and it is not a
parcel determination. Coastal high-hazard class follows the expansion rule:
VE when FLD_ZONE is VE, coastal_ae when FLD_ZONE is AE and ZONE_SUBTY contains
COASTAL, otherwise other. Zone V is kept as its own flag. STATIC_BFE and DEPTH
of -9999 are null. LiMWA, vertical datum, and vertical uncertainty are not in
the local NFHL extract and stay null with reason not_in_local_nfhl_extract.

Polygons are read from the state GeoPackage named by the cell's state. A
centroid with no containing polygon is null with reason
no_nfhl_polygon_at_centroid, not zone X.
"""
from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd

from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root, land_grid_path
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.surge.classify import coastal_class, static_bfe_ft
from open_hazard.expansion.surge.fema import nfhl_path, _layer_name
from open_hazard.expansion.version import MODEL_VERSION

QID = "fema_nfhl_centroid_polygon_intersection_not_hex_fraction"
COLS = ["FLD_ZONE", "ZONE_SUBTY", "SFHA_TF", "STATIC_BFE", "DEPTH", "DFIRM_ID"]


def one_state(state: str) -> pd.DataFrame:
    grid = pd.read_parquet(land_grid_path()).rename(columns={"h3_cell": "h3_index"})
    g = grid[grid.state_abbrev == state].copy()
    pts = gpd.GeoDataFrame(g, geometry=gpd.points_from_xy(g.lon, g.lat), crs="EPSG:4326")
    path = nfhl_path(state)
    if not path.is_file():
        pts["reason"] = "nfhl_geopackage_missing"
        return pd.DataFrame(pts.drop(columns="geometry"))
    z = gpd.read_file(path, layer=_layer_name(path), columns=COLS, engine="pyogrio")
    if z.crs is not None and z.crs.to_epsg() != 4326:
        z = z.to_crs("EPSG:4326")
    j = gpd.sjoin(pts, z, predicate="intersects", how="left")
    j["_hit"] = j["index_right"].notna()
    j["_rank"] = [{"VE": 0, "coastal_ae": 1, "other": 2}[coastal_class(a, b)] if h else 3
                  for a, b, h in zip(j.FLD_ZONE, j.ZONE_SUBTY, j._hit)]
    areas = z.geometry.area
    j["_area"] = [areas.iloc[int(i)] if pd.notna(i) else np.inf for i in j["index_right"]]
    j["n_polygons_containing_centroid"] = j.groupby("h3_index")["_hit"].transform("sum").astype(int)
    j = j.sort_values(["h3_index", "_rank", "_area"], kind="mergesort").drop_duplicates("h3_index")
    j["nfhl_source_file"] = path.name
    return pd.DataFrame(j.drop(columns=["geometry", "index_right"]))


def main() -> None:
    grid = pd.read_parquet(land_grid_path())
    states = sorted(grid.state_abbrev.unique())
    with ProcessPoolExecutor(8) as ex:
        parts = list(ex.map(one_state, states))
    df = pd.concat(parts, ignore_index=True)
    hit = df["_hit"].astype(bool) if "_hit" in df else pd.Series(False, index=df.index)
    out = pd.DataFrame({
        "h3_index": df.h3_index.astype(str),
        "resolution": np.int16(7),
        "lat": df.lat.astype(float),
        "lon": df.lon.astype(float),
        "state": df.state.astype(str),
        "state_abbrev": df.state_abbrev.astype(str),
        "centroid_nfhl_polygon_hit": hit.to_numpy(),
        "fld_zone": [None if (not h or pd.isna(v)) else str(v) for v, h in zip(df.get("FLD_ZONE", pd.Series([None]*len(df))), hit)],
        "zone_subty": [None if (not h or pd.isna(v)) else str(v) for v, h in zip(df.get("ZONE_SUBTY", pd.Series([None]*len(df))), hit)],
        "sfha_tf": [None if (not h or pd.isna(v)) else str(v) for v, h in zip(df.get("SFHA_TF", pd.Series([None]*len(df))), hit)],
        "static_bfe_ft": [static_bfe_ft(v) if h else None for v, h in zip(df.get("STATIC_BFE", pd.Series([None]*len(df))), hit)],
        "depth_ft": [static_bfe_ft(v) if h else None for v, h in zip(df.get("DEPTH", pd.Series([None]*len(df))), hit)],
        "dfirm_id": [None if (not h or pd.isna(v)) else str(v) for v, h in zip(df.get("DFIRM_ID", pd.Series([None]*len(df))), hit)],
        "n_polygons_containing_centroid": df["n_polygons_containing_centroid"].fillna(0).astype(int) if "n_polygons_containing_centroid" in df else 0,
        "nfhl_source_file": df.get("nfhl_source_file"),
    })
    out["coastal_high_hazard_class"] = [coastal_class(z, s) if h else None for z, s, h in zip(out.fld_zone, out.zone_subty, hit)]
    out["zone_v_flag"] = [bool(h and str(z).strip().upper() == "V") for z, h in zip(out.fld_zone, hit)]
    out["reason"] = np.where(hit, "polygon_hit", "no_nfhl_polygon_at_centroid")
    out["selection"] = "coastal_class_then_smallest_source_crs_area"
    out["limwa"] = None
    out["limwa_reason"] = "not_in_local_nfhl_extract"
    out["vertical_datum"] = None
    out["vertical_datum_reason"] = "not_in_local_nfhl_extract"
    out["vertical_uncertainty"] = None
    out["vertical_uncertainty_reason"] = "not_in_local_nfhl_extract"
    out["quantity_id"] = QID
    out["source_vintage"] = "FEMA National Flood Hazard Layer state GeoPackages, local copies flood/data/nfhl/nfhl_XX.gpkg (files dated 2026-05-15 to 2026-05-16; Florida re-fetched 2026-12-13)"
    out["spatial_limitation"] = "Centroid sample of the NFHL polygon. Not the hex area fraction, not a parcel or building determination, and not a flood insurance determination."
    out["model_version"] = MODEL_VERSION
    out = out.sort_values("h3_index").reset_index(drop=True)
    dest = expansion_root() / "surge" / "fema_nfhl_centroid_res7.parquet"
    write_parquet(out, dest, {"quantity_id": QID, "quantity_sentence": out["spatial_limitation"].iloc[0]})

    # validation against the staged point-versus-hex sentinel table (resolution-8 point results at the same coordinates)
    from open_hazard.expansion.surge.fema import query_point
    sentinel = json.loads((expansion_root() / "flood" / "POINT_VERSUS_HEX.json").read_text())
    checks, errs = [], []
    idx = out.set_index("h3_index")
    from shared.h3_compat import latlng_to_cell, cell_to_latlng
    for p in sentinel["places"]:
        cell7 = latlng_to_cell(p["lat"], p["lon"], 7)
        direct = query_point(p["lat"], p["lon"], p["state_abbrev"])
        row = idx.loc[cell7] if cell7 in idx.index else None
        same_cell_as_centroid = True
        rec = {"name": p["name"], "h3_res7": cell7,
               "direct_point_fld_zone": direct.get("fld_zone"),
               "centroid_fld_zone": None if row is None else row.fld_zone,
               "direct_point_coastal_class": direct.get("coastal_class"),
               "centroid_coastal_class": None if row is None else row.coastal_high_hazard_class}
        # the sentinel coordinate is not the centroid, so compare the direct point query at the centroid
        if row is not None:
            clat, clon = cell_to_latlng(cell7)
            at_centroid = query_point(clat, clon, str(row.state_abbrev))
            rec["direct_at_centroid_fld_zone"] = at_centroid.get("fld_zone")
            rec["direct_at_centroid_reason"] = at_centroid.get("reason")
            if (at_centroid.get("fld_zone") or None) != (row.fld_zone or None):
                errs.append(p["name"] + ": centroid zone mismatch")
        checks.append(rec)
    by_state = out.groupby("state_abbrev").agg(cells=("h3_index", "size"), hits=("centroid_nfhl_polygon_hit", "sum")).reset_index()
    v = {
        "status": "pass",
        "rows": int(len(out)),
        "centroid_hits": int(hit.sum()),
        "no_polygon_at_centroid": int((~hit).sum()),
        "coastal_high_hazard_class_counts": {str(k): int(n) for k, n in out.coastal_high_hazard_class.value_counts(dropna=False).items()},
        "zone_v_centroids": int(out.zone_v_flag.sum()),
        "fld_zone_counts": {str(k): int(n) for k, n in out.fld_zone.value_counts(dropna=False).items()},
        "static_bfe_present": int(out.static_bfe_ft.notna().sum()),
        "states_with_zero_hits": by_state[by_state.hits == 0].state_abbrev.tolist(),
        "sentinel_checks": checks,
        "errors": errs,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if len(out) != 1466386 or not out.h3_index.is_unique:
        errs.append("row count or uniqueness")
    if (out.static_bfe_ft == -9999).any():
        errs.append("sentinel bfe stored")
    v["status"] = "pass" if not errs else "fail"
    assert_writable(expansion_root() / "surge" / "FEMA_CENTROID_VALIDATION.json").write_text(json.dumps(v, indent=2, default=str) + "\n")
    print(json.dumps({k: v[k] for k in v if k != "sentinel_checks"}, indent=1, default=str))
    print(json.dumps(checks, indent=1, default=str))


if __name__ == "__main__":
    main()

