"""Point and building-footprint distances to open ocean and tidal water.

Distances are measured in a local azimuthal equidistant projection (WGS84, meters)
centered on the query. v1.0.0 shoreline files are read and not rewritten.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Transformer
from shapely.geometry import Point, Polygon, box
from shapely.geometry.base import BaseGeometry
from shapely.ops import nearest_points
from shapely.strtree import STRtree

from open_hazard.expansion.shoreline.exclusion import (
    CONNECTED_TIDAL_CLASSES,
    ERIE_FORESHORE_IDS,
    EXCLUSION_REASON,
)
from open_hazard.expansion.wind.geometry import STATUTE_MILE_M, sphere_xyz

MAX_FOOTPRINT_DIAGONAL_M = 50_000.0
CRS_NOTE = (
    "NOAA CUSP and USGS NHD coordinates are NAD83 (EPSG:4269) stored as EPSG:4326. "
    "In the United States the two differ by less than about 2 m. "
    "Distance is a local azimuthal equidistant projection centered on the query, in meters, "
    "then converted to statute miles (1609.344 m)."
)
NOTICES = (
    "NOAA CUSP: data set is not for use in litigation. NOAA makes no warranty, expressed or implied. "
    "Not for navigation. Credit: NOAA National Geodetic Survey, Continually Updated Shoreline Product.",
    "Credit: U.S. Geological Survey, National Hydrography Dataset (high resolution). "
    "NHD metadata use constraint: None.",
    EXCLUSION_REASON,
)

LAYER_OPEN_OCEAN = "open_ocean"
LAYER_CONNECTED = "connected_tidal_waterway"
LAYER_FORESHORE = "foreshore"
LAYER_TIDAL_ALL = "tidal_water_including_ocean"


@dataclass
class LayerIndex:
    name: str
    frame: gpd.GeoDataFrame
    tree: STRtree


def _miles(distance_m: float | None) -> float | None:
    if distance_m is None:
        return None
    return float(distance_m) / STATUTE_MILE_M


def _diagonal_m(geom: BaseGeometry) -> float:
    minx, miny, maxx, maxy = geom.bounds
    corners = [(minx, miny), (minx, maxy), (maxx, miny), (maxx, maxy)]
    longest = 0.0
    for index, (lon1, lat1) in enumerate(corners):
        for lon2, lat2 in corners[index + 1 :]:
            delta = sphere_xyz(np.array([lat1]), np.array([lon1])) - sphere_xyz(np.array([lat2]), np.array([lon2]))
            longest = max(longest, float(np.linalg.norm(delta)))
    return longest


def _aeqd(lon: float, lat: float) -> Transformer:
    return Transformer.from_crs(
        "EPSG:4326",
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs",
        always_xy=True,
    )


def _project(geom: BaseGeometry, transformer: Transformer) -> BaseGeometry:
    def _apply(coords: np.ndarray) -> np.ndarray:
        x, y = transformer.transform(coords[:, 0], coords[:, 1])
        return np.column_stack((x, y))

    return shapely.transform(geom, _apply)


def _feature_payload(row: pd.Series, distance_m: float, nearest_lon: float, nearest_lat: float, on_boundary: bool) -> dict:
    accuracy = row.get("horizontal_accuracy")
    if accuracy is not None and (isinstance(accuracy, float) and np.isnan(accuracy)):
        accuracy = None
    connectivity = row.get("connectivity")
    if connectivity is not None and (isinstance(connectivity, float) and np.isnan(connectivity)):
        connectivity = None
    return {
        "distance_m": float(distance_m),
        "distance_statute_mi": _miles(distance_m),
        "nearest_lat": float(nearest_lat),
        "nearest_lon": float(nearest_lon),
        "nearest_on_boundary": bool(on_boundary),
        "feature_id": None if pd.isna(row.get("feature_id")) else str(row.get("feature_id")),
        "feature_class": None if pd.isna(row.get("feature_class")) else str(row.get("feature_class")),
        "connectivity": None if connectivity is None else str(connectivity),
        "horizontal_accuracy": None if accuracy is None else str(accuracy),
        "source": str(row.get("source")),
        "state": None if pd.isna(row.get("state")) else str(row.get("state")),
    }


class WaterDistanceIndex:
    """Nearest-feature queries over prepared in-memory layers."""

    def __init__(self, layers: dict[str, gpd.GeoDataFrame], exclusion_applied: bool):
        self.exclusion_applied = exclusion_applied
        self.layers: dict[str, LayerIndex] = {}
        for name, frame in layers.items():
            if frame.empty:
                continue
            self.layers[name] = LayerIndex(name, frame.reset_index(drop=True), STRtree(frame.geometry.values))

    def query_point(self, lat: float, lon: float) -> dict:
        return self._query(Point(lon, lat), "point", lat, lon)

    def query_footprint(self, polygon: BaseGeometry) -> dict:
        if not isinstance(polygon, Polygon):
            raise TypeError("footprint must be a shapely Polygon")
        if _diagonal_m(polygon) > MAX_FOOTPRINT_DIAGONAL_M:
            raise ValueError("footprint bbox diagonal exceeds 50 km; split the query")
        centroid = polygon.centroid
        point_result = self.query_point(float(centroid.y), float(centroid.x))
        footprint = self._query(polygon, "footprint", float(centroid.y), float(centroid.x))
        for name in (LAYER_OPEN_OCEAN, LAYER_CONNECTED, LAYER_FORESHORE, LAYER_TIDAL_ALL):
            point_hit = point_result["layers"].get(name)
            foot_hit = footprint["layers"].get(name)
            if point_hit and foot_hit and point_hit["distance_m"] is not None and foot_hit["distance_m"] is not None:
                foot_hit["centroid_distance_statute_mi"] = point_hit["distance_statute_mi"]
                foot_hit["centroid_minus_footprint_mi"] = (
                    point_hit["distance_statute_mi"] - foot_hit["distance_statute_mi"]
                )
        return footprint

    def _query(self, geom: BaseGeometry, kind: str, center_lat: float, center_lon: float) -> dict:
        layers = {}
        for name, index in self.layers.items():
            layers[name] = self._nearest(index, geom, center_lat, center_lon)
        for name in (LAYER_OPEN_OCEAN, LAYER_CONNECTED, LAYER_FORESHORE, LAYER_TIDAL_ALL):
            layers.setdefault(name, {"distance_m": None, "distance_statute_mi": None, "reason": "layer_not_loaded"})
        return {
            "query_kind": kind,
            "query_lat": center_lat,
            "query_lon": center_lon,
            "exclusion_applied": self.exclusion_applied,
            "excluded_permanent_identifiers": list(ERIE_FORESHORE_IDS) if self.exclusion_applied else [],
            "distance_method": "local_azimuthal_equidistant_wgs84",
            "crs_note": CRS_NOTE,
            "notices": list(NOTICES),
            "antimeridian_caution": abs(center_lon) > 178,
            "layers": layers,
        }

    def _nearest(self, index: LayerIndex, geom: BaseGeometry, center_lat: float, center_lon: float) -> dict:
        frame = index.frame
        intersects = index.tree.query(geom, predicate="intersects")
        if len(intersects):
            choice = _most_specific(frame, intersects)
            intersection = geom.intersection(frame.geometry.iloc[int(choice)])
            point = intersection.representative_point()
            return _feature_payload(frame.iloc[int(choice)], 0.0, float(point.x), float(point.y), False)
        seed_pos = int(np.asarray(index.tree.nearest(geom.representative_point())).reshape(-1)[0])
        seed_distance, _, _, _ = _distance_between(
            geom, frame.geometry.iloc[seed_pos], center_lat, center_lon
        )
        candidate_pos = _expand(index, geom, center_lat, center_lon, seed_distance)
        best_pos = seed_pos
        best_distance = seed_distance
        best_lon = None
        best_lat = None
        best_boundary = True
        for pos in candidate_pos:
            feature = frame.geometry.iloc[int(pos)]
            # Sphere lower bound. Exact distance is local AEQD from the query.
            # 0.95 stays under the sphere-versus-ellipsoid gap, so a closer feature is not skipped.
            if _bbox_lower_bound_m(geom, feature) > best_distance:
                continue
            distance_m, near_lon, near_lat, on_boundary = _distance_between(
                geom, feature, center_lat, center_lon
            )
            if distance_m < best_distance:
                best_distance = distance_m
                best_pos = int(pos)
                best_lon = near_lon
                best_lat = near_lat
                best_boundary = on_boundary
        if best_lon is None:
            _, best_lon, best_lat, best_boundary = _distance_between(
                geom, frame.geometry.iloc[best_pos], center_lat, center_lon
            )
        return _feature_payload(frame.iloc[best_pos], best_distance, best_lon, best_lat, best_boundary)


def _most_specific(frame: gpd.GeoDataFrame, positions: np.ndarray) -> int:
    best = int(positions[0])
    best_area = float(frame.geometry.iloc[best].area)
    for pos in positions[1:]:
        area = float(frame.geometry.iloc[int(pos)].area)
        if area < best_area:
            best = int(pos)
            best_area = area
    return best


def _bbox_lower_bound_m(query: BaseGeometry, feature: BaseGeometry) -> float:
    """Sphere distance between two bounding boxes, scaled down so it stays a lower bound."""
    qminx, qminy, qmaxx, qmaxy = query.bounds
    fminx, fminy, fmaxx, fmaxy = feature.bounds
    if qmaxx < fminx:
        lon_q, lon_f = qmaxx, fminx
    elif fmaxx < qminx:
        lon_q, lon_f = qminx, fmaxx
    else:
        lon_q = lon_f = max(qminx, fminx)
    if qmaxy < fminy:
        lat_q, lat_f = qmaxy, fminy
    elif fmaxy < qminy:
        lat_q, lat_f = qminy, fmaxy
    else:
        lat_q = lat_f = max(qminy, fminy)
    if lon_q == lon_f and lat_q == lat_f:
        return 0.0
    delta = sphere_xyz(np.array([lat_q]), np.array([lon_q])) - sphere_xyz(np.array([lat_f]), np.array([lon_f]))
    return 0.95 * float(np.linalg.norm(delta))


def _expand(index: LayerIndex, geom: BaseGeometry, lat: float, lon: float, seed_distance_m: float) -> np.ndarray:
    pad_m = seed_distance_m * 1.08 + 2_000.0
    pad_lat = pad_m / 111_320.0
    pad_lon = pad_lat / max(0.2, math.cos(math.radians(lat)))
    minx, miny, maxx, maxy = geom.bounds
    search = box(minx - pad_lon, miny - pad_lat, maxx + pad_lon, maxy + pad_lat)
    return index.tree.query(search, predicate="intersects")


def _distance_between(
    query: BaseGeometry, feature: BaseGeometry, lat: float, lon: float
) -> tuple[float, float, float, bool]:
    """Return meters, nearest lon/lat on the feature, and whether that point is on the boundary."""
    transformer = _aeqd(lon, lat)
    inverse = Transformer.from_crs(
        f"+proj=aeqd +lat_0={lat} +lon_0={lon} +datum=WGS84 +units=m +no_defs",
        "EPSG:4326",
        always_xy=True,
    )
    projected_query = _project(query, transformer)
    projected_feature = _project(feature, transformer)
    distance_m = float(projected_query.distance(projected_feature))
    if distance_m == 0.0:
        point = query.intersection(feature).representative_point()
        return 0.0, float(point.x), float(point.y), False
    near_feature, _near_query = nearest_points(projected_feature, projected_query)
    near_lon, near_lat = inverse.transform(near_feature.x, near_feature.y)
    return distance_m, float(near_lon), float(near_lat), True


def prepare_tidal_layers(tidal: gpd.GeoDataFrame, apply_exclusion: bool) -> dict[str, gpd.GeoDataFrame]:
    """Split one tidal-water frame into the published distance layers."""
    work = tidal.copy()
    work["feature_id"] = work["permanent_identifier"].astype(str)
    if apply_exclusion:
        work = work.loc[~work["feature_id"].isin(ERIE_FORESHORE_IDS)].copy()
    work["feature_class"] = work["tidal_class"].astype(str)
    work["connectivity"] = work["tidal_basis"].astype(str)
    work["horizontal_accuracy"] = pd.Series(pd.NA, index=work.index, dtype="string")
    work["source"] = "USGS NHD high resolution"
    work["state"] = work.get("nhd_state_extract", pd.Series([pd.NA] * len(work))).astype("string")
    connected = work.loc[work["feature_class"].isin(CONNECTED_TIDAL_CLASSES)]
    foreshore = work.loc[work["feature_class"] == "foreshore"]
    return {
        LAYER_CONNECTED: connected,
        LAYER_FORESHORE: foreshore,
        LAYER_TIDAL_ALL: work,
    }


def prepare_ocean_layer(ocean: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    work = ocean.copy()
    work["feature_id"] = work.index.astype(str)
    work["feature_class"] = work["shore_class"].astype(str)
    work["connectivity"] = work["nhd_match_m"].map(lambda value: f"nhd_match_m={value}")
    work["horizontal_accuracy"] = work["hor_acc"].astype("string")
    work["source"] = "NOAA CUSP"
    work["state"] = work["state"].astype("string")
    return work
