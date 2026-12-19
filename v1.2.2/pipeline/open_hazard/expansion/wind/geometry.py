"""Sphere geometry for the wind radius. One radius definition for build and QA."""

from __future__ import annotations

import numpy as np

EARTH_RADIUS_M = 6_371_008.8
STATUTE_MILE_M = 1609.344
RADIUS_METHOD = "sphere_r6371008_8m_centroid_to_begin_inclusive"


def miles_to_m(miles: float) -> float:
    return float(miles) * STATUTE_MILE_M


def chord_m(distance_m: float) -> float:
    """Euclidean chord length for a surface distance on this sphere."""
    return float(2.0 * EARTH_RADIUS_M * np.sin(distance_m / (2.0 * EARTH_RADIUS_M)))


def sphere_xyz(lat_deg: np.ndarray, lon_deg: np.ndarray) -> np.ndarray:
    lat = np.radians(np.asarray(lat_deg, dtype=np.float64))
    lon = np.radians(np.asarray(lon_deg, dtype=np.float64))
    cos_lat = np.cos(lat)
    return np.column_stack(
        (
            EARTH_RADIUS_M * cos_lat * np.cos(lon),
            EARTH_RADIUS_M * cos_lat * np.sin(lon),
            EARTH_RADIUS_M * np.sin(lat),
        )
    )


def within_radius(
    lat1: np.ndarray,
    lon1: np.ndarray,
    lat2: np.ndarray,
    lon2: np.ndarray,
    radius_m: float,
) -> np.ndarray:
    """True where the sphere distance is at most ``radius_m``."""
    delta = sphere_xyz(lat1, lon1) - sphere_xyz(lat2, lon2)
    return np.linalg.norm(delta, axis=-1) <= chord_m(radius_m)


def destination(lat_deg: float, lon_deg: float, bearing_deg: float, distance_m: float) -> tuple[float, float]:
    """Point reached by traveling ``distance_m`` on this same sphere."""
    lat = np.radians(lat_deg)
    lon = np.radians(lon_deg)
    bearing = np.radians(bearing_deg)
    angular = distance_m / EARTH_RADIUS_M
    sin_lat2 = np.sin(lat) * np.cos(angular) + np.cos(lat) * np.sin(angular) * np.cos(bearing)
    lat2 = np.arcsin(sin_lat2)
    lon2 = lon + np.arctan2(
        np.sin(bearing) * np.sin(angular) * np.cos(lat),
        np.cos(angular) - np.sin(lat) * np.sin(lat2),
    )
    return float(np.degrees(lat2)), float((np.degrees(lon2) + 180.0) % 360.0 - 180.0)
