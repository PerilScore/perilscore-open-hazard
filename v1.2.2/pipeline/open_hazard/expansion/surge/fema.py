"""Point intersection with a local NFHL GeoPackage. This is not the hex-area fraction."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import Point

from open_hazard.expansion.surge.classify import (
    QUANTITY_FEMA_POINT,
    coastal_class,
    static_bfe_ft,
)
from shared.local_data import repo_root

NFHL_COLUMNS = ["FLD_ZONE", "ZONE_SUBTY", "SFHA_TF", "STATIC_BFE", "DEPTH", "DFIRM_ID"]
MISSING_FIELDS = {
    "limwa": None,
    "limwa_reason": "not_in_local_nfhl_extract",
    "vertical_datum": None,
    "vertical_datum_reason": "not_in_local_nfhl_extract",
    "vertical_uncertainty": None,
    "vertical_uncertainty_reason": "not_in_local_nfhl_extract",
}


def nfhl_path(state_abbrev: str) -> Path:
    return repo_root() / "flood" / "data" / "nfhl" / f"nfhl_{state_abbrev.upper()}.gpkg"


def _layer_name(path: Path) -> str:
    import pyogrio

    names = [name for name, _geom in pyogrio.list_layers(path)]
    preferred = path.stem
    if preferred in names:
        return preferred
    if len(names) == 1:
        return names[0]
    raise RuntimeError(f"{path} layers {names} do not include {preferred}")


def _rank(zone: str, subtype: str) -> tuple[int, float]:
    label = coastal_class(zone, subtype)
    order = {"VE": 0, "coastal_ae": 1, "other": 2}[label]
    return order


def classify_polygon_row(row: pd.Series) -> dict:
    zone = row.get("FLD_ZONE")
    subtype = row.get("ZONE_SUBTY")
    return {
        "fld_zone": None if pd.isna(zone) else str(zone),
        "zone_subty": None if pd.isna(subtype) else str(subtype),
        "sfha": None if pd.isna(row.get("SFHA_TF")) else str(row.get("SFHA_TF")),
        "static_bfe_ft": static_bfe_ft(row.get("STATIC_BFE")),
        "depth_ft": static_bfe_ft(row.get("DEPTH")),
        "dfirm_id": None if pd.isna(row.get("DFIRM_ID")) else str(row.get("DFIRM_ID")),
        "coastal_class": coastal_class(zone, subtype),
        "quantity_id": QUANTITY_FEMA_POINT,
        "determination": "nfhl_polygon_containing_the_point",
        **MISSING_FIELDS,
    }


def query_point(lat: float, lon: float, state_abbrev: str, pad_deg: float = 0.02) -> dict:
    """Exact polygon hit. No row means the loaded map has no polygon at the point, which is not zone X and not zero."""
    path = nfhl_path(state_abbrev)
    if not path.is_file():
        return {
            "quantity_id": QUANTITY_FEMA_POINT,
            "reason": "nfhl_geopackage_missing",
            "state_abbrev": state_abbrev.upper(),
            "coastal_class": None,
            **MISSING_FIELDS,
        }
    bbox = (lon - pad_deg, lat - pad_deg, lon + pad_deg, lat + pad_deg)
    frame = gpd.read_file(path, layer=_layer_name(path), bbox=bbox, engine="pyogrio")
    point = Point(lon, lat)
    if frame.empty or "FLD_ZONE" not in frame.columns:
        return {
            "quantity_id": QUANTITY_FEMA_POINT,
            "reason": "no_nfhl_polygon_at_point",
            "state_abbrev": state_abbrev.upper(),
            "source_file": path.name,
            "coastal_class": None,
            **MISSING_FIELDS,
        }
    containing = frame.loc[frame.geometry.intersects(point)].copy()
    if containing.empty:
        return {
            "quantity_id": QUANTITY_FEMA_POINT,
            "reason": "no_nfhl_polygon_at_point",
            "state_abbrev": state_abbrev.upper(),
            "source_file": path.name,
            "coastal_class": None,
            **MISSING_FIELDS,
        }
    containing["_rank"] = [
        _rank(zone, subtype)
        for zone, subtype in zip(containing["FLD_ZONE"], containing["ZONE_SUBTY"], strict=True)
    ]
    containing["_area"] = containing.geometry.area
    containing = containing.sort_values(["_rank", "_area"], kind="mergesort")
    chosen = classify_polygon_row(containing.iloc[0])
    chosen["reason"] = "polygon_hit"
    chosen["n_polygons_containing_point"] = int(len(containing))
    chosen["state_abbrev"] = state_abbrev.upper()
    chosen["source_file"] = path.name
    chosen["selection"] = "coastal_class_then_smallest_area"
    return chosen
