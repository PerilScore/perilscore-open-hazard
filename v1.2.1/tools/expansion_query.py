#!/usr/bin/env python3
"""PerilScore open-hazard v1.2.1 point and footprint query tool.

Answers, for one coordinate or one building footprint polygon:

  shoreline   nearest open ocean (NOAA CUSP) and nearest connected tidal waterway
              (USGS NHD bays, estuaries, tidal rivers, intracoastal canals), plus
              foreshore and all tidal water, with nearest coordinates, feature
              class, connectivity, and CUSP horizontal accuracy. The eight Lake
              Erie foreshore polygons in northwest Pennsylvania are excluded.
  flood       FEMA NFHL polygon containing the point (zone, subtype, SFHA flag,
              static base flood elevation, depth, coastal high-hazard class)
              beside the published open-hazard v1.0.6 resolution-8 hex
              sfha_fraction. These are different quantities.
  surge       NOAA NHC SLOSH MOM Version 4 high-tide inundation bin at the
              containing resolution-7 cell centroid (regional screen only).
  wind        inland thunderstorm-wind distinct days per year within 25 miles,
              measured (MG) versus estimated (EG) counts, and the zone-located
              non-convective high-wind evaluation.
  hail, tornado, wildfire, freeze
              the containing cell's expansion measurements.

Every result is a physical measurement. Nothing here is an eligibility,
insurance, or underwriting determination.

Requirements: Python 3.10+, pandas, pyarrow, geopandas, shapely, pyproj, h3.

Examples:
  python tools/expansion_query.py point --lat 47.6062 --lon -122.3321 --layers shoreline
  python tools/expansion_query.py point --lat 25.7617 --lon -80.1918
  python tools/expansion_query.py footprint --geojson examples/baltimore_footprint.geojson
  python tools/expansion_query.py examples          # rerun the documented examples
"""
from __future__ import annotations

import argparse
import warnings
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "pipeline"))

warnings.filterwarnings("ignore", message="Geometry is in a geographic CRS")
EDITION = "open-hazard-v1.2.1"
NOT_A_DETERMINATION = (
    "Physical measurements for screening and research. Not a flood insurance determination, "
    "not a parcel-level surge determination, and not an eligibility or underwriting decision."
)


def _h3():
    import h3
    if hasattr(h3, "latlng_to_cell"):
        return h3.latlng_to_cell, h3.cell_to_parent
    return (lambda lat, lon, res: h3.geo_to_h3(lat, lon, res)), (lambda c, res: h3.h3_to_parent(c, res))


def _clean(v):
    import numpy as np
    import pandas as pd
    if v is None:
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) else f
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _row(path: Path, cell: str, columns: list[str] | None = None) -> dict | None:
    import pyarrow.parquet as pq
    import pyarrow.compute as pc
    table = pq.read_table(path, filters=[("h3_index", "=", cell)], columns=columns)
    if table.num_rows == 0:
        return None
    return {k: _clean(v) for k, v in table.to_pylist()[0].items()}


class Context:
    def __init__(self, expansion: Path, v106: Path | None, shoreline_source: Path | None, nfhl_dir: Path | None):
        self.expansion = expansion
        self.v106 = v106
        self.shoreline_source = shoreline_source
        self.nfhl_dir = nfhl_dir
        self._index = None

    def shoreline_index(self):
        if self._index is None:
            import geopandas as gpd
            from open_hazard.expansion.shoreline.distance import (
                WaterDistanceIndex, prepare_ocean_layer, prepare_tidal_layers, LAYER_OPEN_OCEAN,
            )
            src = self.shoreline_source
            ocean = prepare_ocean_layer(gpd.read_parquet(src / "ocean_shoreline.parquet"))
            tidal = gpd.read_parquet(src / "tidal_water.parquet")
            self._index = WaterDistanceIndex({**prepare_tidal_layers(tidal, True), LAYER_OPEN_OCEAN: ocean}, True)
        return self._index


def shoreline_result(raw: dict) -> dict:
    layers = {}
    for name, hit in raw["layers"].items():
        layers[name] = {k: _clean(v) for k, v in hit.items()}
    return {
        "query_kind": raw["query_kind"],
        "distance_method": raw["distance_method"],
        "crs_note": raw["crs_note"],
        "exclusion_applied": raw["exclusion_applied"],
        "excluded_permanent_identifiers": raw["excluded_permanent_identifiers"],
        "layers": layers,
        "notices": raw["notices"],
        **({"centroid_comparison": "footprint layers carry centroid_distance_statute_mi and centroid_minus_footprint_mi"}
           if raw["query_kind"] == "footprint" else {}),
    }


def flood_result(ctx: Context, lat: float, lon: float, state_abbrev: str | None) -> dict:
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point
    latlng_to_cell, _ = _h3()
    out: dict = {"point_quantity_id": "fema_nfhl_point_intersection_not_hex_fraction",
                 "hex_quantity_id": "nfhl_hex_area_fraction_epsg5070"}
    cell8 = latlng_to_cell(lat, lon, 8)
    out["h3_index_res8"] = cell8
    if ctx.v106 and (ctx.v106 / "layers" / "h3_flood_open_v1_level8.parquet").is_file():
        row = _row(ctx.v106 / "layers" / "h3_flood_open_v1_level8.parquet", cell8,
                   ["h3_index", "sfha_fraction", "sfha_reason"])
        out["hex_row_present"] = row is not None
        out["hex_sfha_fraction"] = None if row is None else row["sfha_fraction"]
        out["hex_sfha_reason"] = None if row is None else row["sfha_reason"]
    else:
        out["hex_note"] = "open-hazard v1.0.6 flood layer not supplied (--v106)"
    if state_abbrev is None:
        cell7 = latlng_to_cell(lat, lon, 7)
        c = _row(ctx.expansion / "surge" / "slosh_hightide_centroid.parquet", cell7, ["h3_index", "state_abbrev"])
        state_abbrev = None if c is None else c["state_abbrev"]
    out["state_abbrev"] = state_abbrev
    if not ctx.nfhl_dir or not state_abbrev:
        out["point_reason"] = "nfhl_not_supplied_or_state_unknown"
        return out
    path = ctx.nfhl_dir / f"nfhl_{state_abbrev}.gpkg"
    if not path.is_file():
        out["point_reason"] = "nfhl_geopackage_missing"
        return out
    import pyogrio
    names = [n for n, _ in pyogrio.list_layers(path)]
    layer = path.stem if path.stem in names else names[0]
    pad = 0.02
    frame = gpd.read_file(path, layer=layer, bbox=(lon - pad, lat - pad, lon + pad, lat + pad), engine="pyogrio")
    pt = Point(lon, lat)
    containing = frame.loc[frame.geometry.intersects(pt)].copy() if len(frame) else frame
    missing = {"limwa": None, "limwa_reason": "not_in_local_nfhl_extract",
               "vertical_datum": None, "vertical_datum_reason": "not_in_local_nfhl_extract",
               "vertical_uncertainty": None, "vertical_uncertainty_reason": "not_in_local_nfhl_extract"}
    if len(containing) == 0:
        out.update({"point_reason": "no_nfhl_polygon_at_point", **missing})
        return out

    def coastal(z, s):
        z = "" if z is None or pd.isna(z) else str(z).strip().upper()
        s = "" if s is None or pd.isna(s) else str(s).upper()
        return "VE" if z == "VE" else ("coastal_ae" if z == "AE" and "COASTAL" in s else "other")

    def bfe(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return None if (not math.isfinite(f) or f <= -9999.0) else f

    containing["_rank"] = [{"VE": 0, "coastal_ae": 1, "other": 2}[coastal(z, s)]
                           for z, s in zip(containing["FLD_ZONE"], containing["ZONE_SUBTY"])]
    containing["_area"] = containing.geometry.area
    containing = containing.sort_values(["_rank", "_area"], kind="mergesort")
    r = containing.iloc[0]
    out.update({
        "point_reason": "polygon_hit",
        "point_fld_zone": _clean(r["FLD_ZONE"]),
        "point_zone_subty": _clean(r["ZONE_SUBTY"]),
        "point_sfha_tf": _clean(r["SFHA_TF"]),
        "point_static_bfe_ft": bfe(r["STATIC_BFE"]),
        "point_depth_ft": bfe(r["DEPTH"]),
        "point_coastal_high_hazard_class": coastal(r["FLD_ZONE"], r["ZONE_SUBTY"]),
        "n_polygons_containing_point": int(len(containing)),
        "selection": "coastal_class_then_smallest_source_crs_area",
        "nfhl_source_file": path.name,
        **missing,
    })
    return out


CELL_LAYERS = {
    "surge_slosh": ("surge/slosh_hightide_centroid.parquet", None),
    "fema_nfhl_centroid": ("surge/fema_nfhl_centroid_res7.parquet", None),
    "wind_thunderstorm_25mi": ("wind/thunderstorm_wind/radius_25mi/cells.parquet", None),
    "wind_high_wind_zone_located_25mi": ("wind/zone_located_nonconvective/high_wind/radius_25mi/cells.parquet", None),
    "wind_strong_wind_zone_located_25mi": ("wind/zone_located_nonconvective/strong_wind/radius_25mi/cells.parquet", None),
    "hail": ("hail/cells.parquet", None),
    "tornado_ef2plus_within_10mi": ("tornado/ef2plus_within_10mi.parquet", None),
    "wildfire_neighborhood": ("wildfire/neighborhood.parquet", None),
    "freeze": ("freeze/cells.parquet", None),
}


def cell_results(ctx: Context, lat: float, lon: float) -> dict:
    latlng_to_cell, _ = _h3()
    cell7 = latlng_to_cell(lat, lon, 7)
    out = {"h3_index_res7": cell7}
    for name, (rel, cols) in CELL_LAYERS.items():
        path = ctx.expansion / rel
        if not path.is_file():
            out[name] = {"reason": "file_not_in_bundle", "file": rel}
            continue
        row = _row(path, cell7)
        if row is None:
            reason = ("no_ghcn_station_assigned_to_this_cell" if name == "freeze"
                      else "cell_not_on_conus_land_grid")
            out[name] = {"row_present": False, "reason": reason}
        else:
            row["row_present"] = True
            out[name] = row
    return out


def query_point(ctx: Context, lat: float, lon: float, layers: set[str]) -> dict:
    result = {"edition": EDITION, "query_kind": "point", "lat": lat, "lon": lon, "note": NOT_A_DETERMINATION}
    if "shoreline" in layers:
        if ctx.shoreline_source:
            result["shoreline"] = shoreline_result(ctx.shoreline_index().query_point(lat, lon))
        else:
            result["shoreline"] = {"reason": "shoreline_tidal_v1.0.0 source not supplied (--shoreline-source)"}
    cells = None
    if layers & {"cells", "flood"}:
        cells = cell_results(ctx, lat, lon)
    if "flood" in layers:
        st = None
        fema = cells.get("fema_nfhl_centroid") if cells else None
        if fema and fema.get("row_present"):
            st = fema.get("state_abbrev")
        result["flood_point_versus_hex"] = flood_result(ctx, lat, lon, st)
    if "cells" in layers:
        result["cell_measurements"] = cells
    return result


def query_footprint(ctx: Context, geom) -> dict:
    from shapely.geometry import Polygon
    if geom.geom_type == "MultiPolygon":
        geom = max(geom.geoms, key=lambda g: g.area)
    if not isinstance(geom, Polygon):
        raise SystemExit("footprint must be a Polygon")
    c = geom.centroid
    result = {"edition": EDITION, "query_kind": "footprint", "centroid_lat": c.y, "centroid_lon": c.x,
              "note": NOT_A_DETERMINATION}
    if ctx.shoreline_source:
        result["shoreline"] = shoreline_result(ctx.shoreline_index().query_footprint(geom))
    else:
        result["shoreline"] = {"reason": "shoreline_tidal_v1.0.0 source not supplied (--shoreline-source)"}
    result["footprint_note"] = ("Shoreline distances are measured from the footprint edge (0 when the footprint "
                                "intersects the water feature). Flood, surge, and cell measurements are reported "
                                "at the footprint centroid.")
    result["flood_point_versus_hex"] = flood_result(ctx, c.y, c.x, None)
    result["cell_measurements"] = cell_results(ctx, c.y, c.x)
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=["point", "footprint", "examples"])
    ap.add_argument("--lat", type=float)
    ap.add_argument("--lon", type=float)
    ap.add_argument("--geojson", type=Path)
    ap.add_argument("--layers", default="shoreline,flood,cells")
    ap.add_argument("--expansion", type=Path, default=ROOT / "expansion")
    ap.add_argument("--v106", type=Path, default=ROOT / "base-v1.0.6")
    ap.add_argument("--shoreline-source", type=Path, default=ROOT / "shoreline-tidal-v1.0.0")
    ap.add_argument("--nfhl-dir", type=Path, default=None,
                    help="directory of FEMA NFHL state GeoPackages nfhl_XX.gpkg (not redistributed in this bundle)")
    ap.add_argument("--out", type=Path)
    a = ap.parse_args()
    ctx = Context(a.expansion, a.v106 if a.v106 and a.v106.exists() else None,
                  a.shoreline_source if a.shoreline_source and a.shoreline_source.exists() else None, a.nfhl_dir)
    if a.mode == "examples":
        spec = json.loads((ROOT / "examples" / "examples.json").read_text())
        results = []
        for ex in spec["examples"]:
            if ex["query_kind"] == "point":
                r = query_point(ctx, ex["lat"], ex["lon"], {"shoreline", "flood", "cells"})
            else:
                from shapely.geometry import shape
                gj = json.loads((ROOT / "examples" / ex["geojson"]).read_text())
                geom = shape(gj["features"][0]["geometry"] if gj.get("type") == "FeatureCollection" else gj.get("geometry", gj))
                r = query_footprint(ctx, geom)
            r["example"] = ex["name"]
            results.append(r)
        text = json.dumps({"edition": EDITION, "results": results}, indent=2, default=str)
    elif a.mode == "point":
        if a.lat is None or a.lon is None:
            raise SystemExit("--lat and --lon are required")
        text = json.dumps(query_point(ctx, a.lat, a.lon, set(a.layers.split(","))), indent=2, default=str)
    else:
        from shapely.geometry import shape
        gj = json.loads(a.geojson.read_text())
        geom = shape(gj["features"][0]["geometry"] if gj.get("type") == "FeatureCollection" else gj.get("geometry", gj))
        text = json.dumps(query_footprint(ctx, geom), indent=2, default=str)
    if a.out:
        a.out.write_text(text + "\n")
    else:
        print(text)


if __name__ == "__main__":
    main()

