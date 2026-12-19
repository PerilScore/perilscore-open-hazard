"""Non-convective High Wind and Strong Wind located by NWS public forecast zone.

Most inland High Wind and Strong Wind reports in NCEI Storm Events are zone
reports (CZ_TYPE = Z) with no BEGIN_LAT/BEGIN_LON. The point-radius products in
wind/high_wind and wind/strong_wind therefore use only the handful of reports
that carry a coordinate. This module places each zone report on the NWS public
forecast zone polygon (state + zone number) and counts a report for a land cell
when the distance from the cell centroid to that zone polygon is at most the
radius (0 when the centroid is inside the zone).

Zone boundaries are the NWS April 2026 and March 2025 shapefiles. A zone id that
matches neither file (a retired or renumbered zone) is counted as unmatched and
is not placed. Distance is planar in EPSG:5070 (CONUS Albers, metres).
Families stay separate. This is an evaluation, not the inland baseline.
"""
from __future__ import annotations

import glob
import json
from datetime import datetime, timezone

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from open_hazard.expansion.parquet_io import write_parquet
from open_hazard.expansion.paths import expansion_root, land_grid_path, source_storm_dir
from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.wind.aggregate import _day_index, _empty_counts, _set_bits, _tables
from open_hazard.expansion.wind.constants import THRESHOLD_50_KT, THRESHOLD_65_KT, SOURCE_URL
from open_hazard.expansion.wind.geometry import STATUTE_MILE_M
from shared.local_data import repo_root

ZONE_FILES = [
    ("z_16ap26", "data/open_hazard/expansion/raw/nws_zones/z_16ap26.zip",
     "https://www.weather.gov/source/gis/Shapefiles/WSOM/z_16ap26.zip"),
    ("z_18mr25", "data/open_hazard/expansion/raw/nws_zones/z_18mr25.zip",
     "https://www.weather.gov/source/gis/Shapefiles/WSOM/z_18mr25.zip"),
]
FAMILIES = {"High Wind": "high_wind", "Strong Wind": "strong_wind"}
RADII = (10.0, 15.0, 25.0, 50.0)
POSTAL = {'ALABAMA':'AL','ALASKA':'AK','ARIZONA':'AZ','ARKANSAS':'AR','CALIFORNIA':'CA','COLORADO':'CO','CONNECTICUT':'CT','DELAWARE':'DE','DISTRICT OF COLUMBIA':'DC','FLORIDA':'FL','GEORGIA':'GA','HAWAII':'HI','IDAHO':'ID','ILLINOIS':'IL','INDIANA':'IN','IOWA':'IA','KANSAS':'KS','KENTUCKY':'KY','LOUISIANA':'LA','MAINE':'ME','MARYLAND':'MD','MASSACHUSETTS':'MA','MICHIGAN':'MI','MINNESOTA':'MN','MISSISSIPPI':'MS','MISSOURI':'MO','MONTANA':'MT','NEBRASKA':'NE','NEVADA':'NV','NEW HAMPSHIRE':'NH','NEW JERSEY':'NJ','NEW MEXICO':'NM','NEW YORK':'NY','NORTH CAROLINA':'NC','NORTH DAKOTA':'ND','OHIO':'OH','OKLAHOMA':'OK','OREGON':'OR','PENNSYLVANIA':'PA','RHODE ISLAND':'RI','SOUTH CAROLINA':'SC','SOUTH DAKOTA':'SD','TENNESSEE':'TN','TEXAS':'TX','UTAH':'UT','VERMONT':'VT','VIRGINIA':'VA','WASHINGTON':'WA','WEST VIRGINIA':'WV','WISCONSIN':'WI','WYOMING':'WY','PUERTO RICO':'PR','VIRGIN ISLANDS':'VI','GUAM':'GU','AMERICAN SAMOA':'AS'}
METHOD = (
    "Zone report placed on its NWS public forecast zone polygon (state postal code + CZ_FIPS). "
    "A land cell counts the report when the EPSG:5070 planar distance from the cell centroid to the "
    "zone polygon is <= radius_statute_mi (0 inside the zone). Point reports that carry BEGIN_LAT/BEGIN_LON "
    "use centroid-to-point distance. Zone shapefiles: NWS z_16ap26 (primary), z_18mr25 (fallback for ids "
    "absent from z_16ap26). Unmatched zone ids are not placed."
)


def load_zones():
    zones, vintage = {}, {}
    root = repo_root()
    for name, rel, _url in ZONE_FILES:
        frame = gpd.read_file("zip://" + str(root / rel)).to_crs("EPSG:5070")
        for key, geom in zip(frame["STATE_ZONE"].astype(str), frame.geometry):
            if key in zones:
                if vintage[key] == name:
                    zones[key] = shapely.union(zones[key], geom)
                continue
            zones[key] = geom
            vintage[key] = name
    return zones, vintage


def load_events() -> pd.DataFrame:
    raw = pd.read_parquet(expansion_root() / "wind" / "wind_events_raw.parquet")
    cols = ["EVENT_ID", "EVENT_TYPE", "STATE", "CZ_TYPE", "CZ_FIPS", "CZ_NAME"]
    frames = []
    for path in sorted(glob.glob(str(source_storm_dir() / "StormEvents_details_*.csv.gz"))):
        d = pd.read_csv(path, usecols=cols, low_memory=False)
        frames.append(d[d.EVENT_TYPE.isin(FAMILIES)])
    src = pd.concat(frames).drop_duplicates("EVENT_ID")
    out = raw[raw.event_family.isin(FAMILIES.values()) & raw.in_baseline.astype(bool)].merge(
        src, left_on="event_id", right_on="EVENT_ID", how="left")
    out["zone_key"] = out["STATE"].map(POSTAL) + out["CZ_FIPS"].astype("Int64").astype(str).str.zfill(3)
    return out


def main() -> None:
    out_root = expansion_root() / "wind" / "zone_located_nonconvective"
    zones, vintage = load_zones()
    events = load_events()
    grid = pd.read_parquet(land_grid_path()).rename(columns={"h3_cell": "h3_index"})
    cells = gpd.GeoDataFrame(grid, geometry=gpd.points_from_xy(grid.lon, grid.lat), crs="EPSG:4326").to_crs("EPSG:5070")
    cell_geom = cells.geometry.values
    tree = shapely.STRtree(cell_geom)
    report = {"method": METHOD, "zone_files": [{"name": n, "url": u} for n, _r, u in ZONE_FILES],
              "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "families": {}}
    placement_rows = []
    for family in FAMILIES.values():
        ev = events[events.event_family == family].copy()
        usable = ev[(ev.date_status == "ok") & (ev.magnitude_status == "usable")].copy()
        point = usable[usable.location_status == "located"].copy()
        zone = usable[(usable.location_status != "located") & (usable.CZ_TYPE == "Z")].copy()
        county = usable[(usable.location_status != "located") & (usable.CZ_TYPE != "Z")]
        zone["zone_matched"] = zone.zone_key.isin(list(zones))
        matched = zone[zone.zone_matched]
        unmatched = zone[~zone.zone_matched]
        stats = {
            "family_rows_baseline": int(len(ev)),
            "usable_rows": int(len(usable)),
            "point_reports_with_coordinates": int(len(point)),
            "zone_reports_without_coordinates": int(len(zone)),
            "zone_reports_matched_to_zone_polygon": int(len(matched)),
            "zone_reports_unmatched_zone_id": int(len(unmatched)),
            "county_reports_without_coordinates_not_placed": int(len(county)),
            "zone_match_share": round(float(len(matched) / len(zone)), 4) if len(zone) else None,
            "unmatched_zone_ids_top": unmatched.groupby(["zone_key", "CZ_NAME"]).size()
                .sort_values(ascending=False).head(25).reset_index().rename(columns={0: "n"}).to_dict("records"),
        }
        for row in zone.itertuples():
            placement_rows.append({"event_id": int(row.event_id), "event_family": family, "zone_key": row.zone_key,
                                   "cz_name": row.CZ_NAME, "zone_matched": bool(row.zone_matched),
                                   "zone_shapefile": vintage.get(row.zone_key)})
        stores = {r: _empty_counts(len(cells), 20) for r in RADII}
        max_m = 50.0 * STATUTE_MILE_M

        def add(cell_idx, dist_m, rows):
            if len(cell_idx) == 0:
                return
            n = len(cell_idx)
            days = np.repeat(_day_index(rows["event_date"]), n)
            years = np.repeat(rows["source_year"].to_numpy(dtype=np.int32) - 2005, n)
            mag = np.repeat(rows["magnitude_kt"].to_numpy(dtype=np.float64), n)
            cls = np.repeat(rows["magnitude_type_class"].astype(str).to_numpy(), n)
            for r in RADII:
                keep = dist_m <= r * STATUTE_MILE_M
                if not keep.any():
                    continue
                st = stores[r]
                c = cell_idx[keep]
                yk = years[keep]
                np.add.at(st["n_located"], c, 1)
                np.add.at(st["n_located_year"], (c, yk), 1)
                g50 = mag[keep] >= THRESHOLD_50_KT
                g65 = mag[keep] >= THRESHOLD_65_KT
                np.add.at(st["n_ge50"], c[g50], 1)
                np.add.at(st["n_ge65"], c[g65], 1)
                np.add.at(st["n_below50"], c[~g50], 1)
                np.add.at(st["n_ge50_year"], (c[g50], yk[g50]), 1)
                np.add.at(st["n_ge65_year"], (c[g65], yk[g65]), 1)
                _set_bits(st["bits50"], c[g50], days[keep][g50])
                _set_bits(st["bits65"], c[g65], days[keep][g65])
                np.maximum.at(st["max_mag"], c, mag[keep])
                for label, col in {"MG": "n_mg", "EG": "n_eg", "OTHER": "n_other", "NULL": "n_null"}.items():
                    m = cls[keep] == label
                    if m.any():
                        np.add.at(st[col], c[m], 1)
                        np.add.at(st[f"{col}_year"], (c[m], yk[m]), 1)

        n_zone = 0
        for key, grp in matched.groupby("zone_key"):
            geom = zones[key]
            cand = tree.query(geom, predicate="dwithin", distance=max_m).astype(np.int64)
            dist = shapely.distance(cell_geom[cand], geom) if len(cand) else np.array([])
            for row in grp.itertuples():
                one = grp.loc[[row.Index]]
                add(cand, dist, one)
                n_zone += 1
            if n_zone % 5000 < len(grp):
                print(family, "zone reports placed", n_zone, flush=True)
        if len(point):
            pg = gpd.GeoSeries(gpd.points_from_xy(point.begin_lon, point.begin_lat), crs="EPSG:4326").to_crs("EPSG:5070").values
            for geom, idx in zip(pg, point.index):
                cand = tree.query(geom, predicate="dwithin", distance=max_m).astype(np.int64)
                if len(cand) == 0:
                    continue
                add(cand, shapely.distance(cell_geom[cand], geom), point.loc[[idx]])
        fam_report = {"stats": stats, "radii": {}}
        plain = pd.DataFrame(cells.drop(columns="geometry"))
        for r in RADII:
            tables = _tables(plain, family, r, stores[r])
            d = out_root / family / ("radius_%dmi" % int(r))
            qid = "ncei_%s_zone_located_gust_days_within_radius_2005_2024" % family
            for frame in (tables.cells, tables.annual):
                frame["quantity_id"] = qid
                frame["location_method"] = "nws_public_forecast_zone_polygon"
            footer = {"quantity_id": qid, "quantity_sentence": METHOD, "source_url": SOURCE_URL,
                      "radius_method": "epsg5070_planar_distance_centroid_to_zone_polygon"}
            write_parquet(tables.cells, d / "cells.parquet", footer)
            write_parquet(tables.annual, d / "annual.parquet", footer)
            c = tables.cells
            errs = []
            if len(c) != 1466386: errs.append("row count")
            if not c.h3_index.is_unique: errs.append("duplicate h3")
            if (c.n_distinct_days_ge_65kt > c.n_distinct_days_ge_50kt).any(): errs.append("days65>days50")
            if (c.n_events_ge_65kt > c.n_events_ge_50kt).any(): errs.append("events65>events50")
            if not np.allclose(c.mean_distinct_days_per_year_ge_50kt, c.n_distinct_days_ge_50kt / 20): errs.append("mean50")
            if ((c.n_obs_mg + c.n_obs_eg + c.n_obs_other + c.n_obs_null) != c.n_located_events).any(): errs.append("obs classes")
            v = {"status": "pass" if not errs else "fail", "errors": errs, "cells": int(len(c)),
                 "cells_with_events": int((c.n_located_events > 0).sum()),
                 "max_days_ge_50kt": int(c.n_distinct_days_ge_50kt.max()),
                 "max_days_ge_65kt": int(c.n_distinct_days_ge_65kt.max())}
            p = assert_writable(d / "validation.json")
            p.write_text(json.dumps(v, indent=2) + "\n")
            fam_report["radii"][str(int(r))] = v
            print(family, r, v, flush=True)
        report["families"][family] = fam_report
    write_parquet(pd.DataFrame(placement_rows), out_root / "zone_report_placement.parquet",
                  {"quantity_id": "ncei_nonconvective_zone_report_placement"})
    report["status"] = "pass" if all(v["status"] == "pass" for f in report["families"].values() for v in f["radii"].values()) else "fail"
    assert_writable(out_root / "ZONE_VALIDATION.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    print(report["status"])


if __name__ == "__main__":
    main()

