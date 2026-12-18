#!/usr/bin/env python3
"""
Shared Physics Utilities (Phase 2 cross-cutting)

Centralizes common first-principles geometry and hail physics helpers
previously duplicated across hurricane/, hail/, tornado/, wildfire/.

Exports:
- Haversine distance (scalar + vectorized)
- Bearing / initial heading (scalar + vectorized)
- Hailstone physics: mass, terminal velocity, kinetic energy (KE)
- General KE helper

All functions are vectorized-friendly (numpy/pandas compatible), numerically stable,
and return physically plausible values. Conservative bounds applied where appropriate.

Usage:
    from shared.physics_utils import (
        haversine_km, haversine_km_vec,
        bearing, bearing_vec,
        hailstone_mass_kg, terminal_velocity_m_s, impact_energy_j,
        kinetic_energy_j
    )

Tests included at bottom (run `python shared/physics_utils.py`).

References:
- Haversine: standard great-circle formula (R=6371 km)
- Hail terminal velocity: empirical approximation tuned to lab/field data
- Mass: spherical assumption, density 900 kg/m3 (typical hail)
- KE: ½mv²
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

import numpy as np
import pandas as pd

# =============================================================================
# CONSTANTS
# =============================================================================
EARTH_RADIUS_KM = 6371.0
HAILSTONE_DENSITY_KG_M3 = 900.0
INCH_TO_METER = 0.0254


# =============================================================================
# GEOMETRY HELPERS (Haversine + Bearing)
# =============================================================================

def haversine_km(
    lat1: Union[float, np.ndarray, pd.Series],
    lon1: Union[float, np.ndarray, pd.Series],
    lat2: Union[float, np.ndarray, pd.Series],
    lon2: Union[float, np.ndarray, pd.Series],
) -> Union[float, np.ndarray]:
    """Great-circle distance in km between two points (scalar or array)."""
    lat1 = np.asarray(lat1, dtype=float)
    lon1 = np.asarray(lon1, dtype=float)
    lat2 = np.asarray(lat2, dtype=float)
    lon2 = np.asarray(lon2, dtype=float)

    lat1_r, lon1_r, lat2_r, lon2_r = map(np.radians, [lat1, lon1, lat2, lon2])
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2) ** 2
    dist = EARTH_RADIUS_KM * 2 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))
    if dist.ndim == 0:
        return float(dist)
    return dist


def haversine_km_vec(
    lat1: float,
    lon1: float,
    lat2_arr: Union[np.ndarray, pd.Series, list],
    lon2_arr: Union[np.ndarray, pd.Series, list],
) -> np.ndarray:
    """Vectorized haversine from a single point to arrays of target points (km)."""
    lat1_r = np.radians(lat1)
    lon1_r = np.radians(lon1)
    lat2_r = np.radians(np.asarray(lat2_arr, dtype=float))
    lon2_r = np.radians(np.asarray(lon2_arr, dtype=float))
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = np.sin(dlat / 2) ** 2 + np.cos(lat1_r) * np.cos(lat2_r) * np.sin(dlon / 2) ** 2
    return EARTH_RADIUS_KM * 2 * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def bearing(
    lat1: Union[float, np.ndarray, pd.Series],
    lon1: Union[float, np.ndarray, pd.Series],
    lat2: Union[float, np.ndarray, pd.Series],
    lon2: Union[float, np.ndarray, pd.Series],
) -> Union[float, np.ndarray]:
    """Initial bearing (degrees, 0=N, 90=E) from point 1 to point 2."""
    lat1 = np.asarray(lat1, dtype=float)
    lon1 = np.asarray(lon1, dtype=float)
    lat2 = np.asarray(lat2, dtype=float)
    lon2 = np.asarray(lon2, dtype=float)

    lat1_r, lon1_r, lat2_r, lon2_r = map(np.radians, [lat1, lon1, lat2, lon2])
    dlon = lon2_r - lon1_r
    x = np.sin(dlon) * np.cos(lat2_r)
    y = np.cos(lat1_r) * np.sin(lat2_r) - np.sin(lat1_r) * np.cos(lat2_r) * np.cos(dlon)
    brng = (np.degrees(np.arctan2(x, y)) + 360) % 360
    if brng.ndim == 0:
        return float(brng)
    return brng


def bearing_vec(
    lat1: float,
    lon1: float,
    lat2_arr: Union[np.ndarray, pd.Series, list],
    lon2_arr: Union[np.ndarray, pd.Series, list],
) -> np.ndarray:
    """Vectorized initial bearing from one point to arrays of targets (degrees)."""
    lat1_r = np.radians(lat1)
    lon1_r = np.radians(lon1)
    lat2_r = np.radians(np.asarray(lat2_arr, dtype=float))
    lon2_r = np.radians(np.asarray(lon2_arr, dtype=float))
    dlon = lon2_r - lon1_r
    x = np.sin(dlon) * np.cos(lat2_r)
    y = np.cos(lat1_r) * np.sin(lat2_r) - np.sin(lat1_r) * np.cos(lat2_r) * np.cos(dlon)
    return (np.degrees(np.arctan2(x, y)) + 360) % 360


# =============================================================================
# HAIL PHYSICS HELPERS (Terminal velocity, Mass, Kinetic Energy)
# =============================================================================

def terminal_velocity_m_s(diameter_in: Union[pd.Series, np.ndarray, float, list]) -> np.ndarray:
    """
    Approximate terminal velocity (m/s) for hailstones by diameter (inches).
    Simple conservative empirical model: v ≈ 9 + 11 * sqrt(d), capped at 55 m/s.
    Suitable for underwriting severity proxies and KE calculations.
    """
    d = np.atleast_1d(np.asarray(pd.to_numeric(np.asarray(diameter_in).ravel(), errors="coerce"), dtype=float))
    d = np.nan_to_num(d, nan=0.0).clip(min=0.0)
    velocity = 9.0 + 11.0 * np.sqrt(d)
    v = np.clip(velocity, 0.0, 55.0)
    return v if len(v) > 1 else v[0:1]


def hailstone_mass_kg(diameter_in: Union[pd.Series, np.ndarray, float, list]) -> np.ndarray:
    """
    Hailstone mass (kg) assuming spherical shape and density 900 kg/m³.
    diameter_in in inches.
    """
    d = np.atleast_1d(np.asarray(pd.to_numeric(np.asarray(diameter_in).ravel(), errors="coerce"), dtype=float))
    d = np.nan_to_num(d, nan=0.0).clip(min=0.0)
    d_m = d * INCH_TO_METER
    r_m = d_m / 2.0
    vol_m3 = (4.0 / 3.0) * np.pi * np.power(r_m, 3)
    mass = vol_m3 * HAILSTONE_DENSITY_KG_M3
    return mass if len(mass) > 1 else mass[0:1]


def impact_energy_j(diameter_in: Union[pd.Series, np.ndarray, float, list]) -> np.ndarray:
    """Kinetic impact energy (J) = ½ m v² using hail physics helpers above."""
    m = hailstone_mass_kg(diameter_in)
    v = terminal_velocity_m_s(diameter_in)
    ke = 0.5 * np.asarray(m, dtype=float) * np.power(np.asarray(v, dtype=float), 2)
    return ke if np.ndim(ke) > 0 and len(ke) > 1 else np.atleast_1d(ke)


def kinetic_energy_j(mass_kg: Union[float, np.ndarray], velocity_m_s: Union[float, np.ndarray]) -> np.ndarray:
    """General kinetic energy helper: ½ m v² (accepts scalars or arrays)."""
    m = np.asarray(mass_kg, dtype=float)
    v = np.asarray(velocity_m_s, dtype=float)
    return 0.5 * m * np.power(v, 2)


# =============================================================================
# CONVENIENCE / ALIASES
# =============================================================================

haversine_vec = haversine_km_vec  # alias used in task description
bearing_vec = bearing_vec         # already vectorized


# =============================================================================
# SELF-TESTS (run module directly)
# =============================================================================

def _run_self_tests() -> bool:
    print("shared/physics_utils.py self-tests")
    print("=" * 50)

    # Geometry tests
    d = haversine_km(40.0, -105.0, 40.0, -105.0)
    assert abs(d) < 0.01, "Zero distance failed"
    d2 = haversine_km(40.0, -105.0, 41.0, -105.0)
    assert 110 < d2 < 112, f"Haversine ~111km expected, got {d2}"

    vec_d = haversine_km_vec(40.0, -105.0, [40.0, 41.0], [-105.0, -105.0])
    assert len(vec_d) == 2 and vec_d[0] < 1 and 110 < vec_d[1] < 112

    b = bearing(40.0, -105.0, 41.0, -105.0)
    assert (0 <= b <= 5) or (355 <= b <= 360), "North bearing expected"

    # Hail physics tests (physical sanity)
    mass_1in = hailstone_mass_kg(np.array([1.0]))[0]
    assert 0.004 < mass_1in < 0.006, f"~5g for 1\" hail, got {mass_1in*1000:.1f}g"

    v_2in = terminal_velocity_m_s(2.0)
    assert 24 < v_2in < 26, f"~25 m/s for 2\" hail expected"

    ke_2in = impact_energy_j(2.0)
    assert 700 < ke_2in < 900, f"~800J for 2\" hail expected, got {ke_2in:.0f}J"

    ke_gen = kinetic_energy_j(0.005, 25.0)
    assert 1.5 < ke_gen < 1.6

    # Vectorized hail
    ke_vec = impact_energy_j([0.75, 1.5, 2.75])
    assert len(ke_vec) == 3 and ke_vec[0] < ke_vec[1] < ke_vec[2]

    print("All physics_utils tests PASSED.")
    return True


if __name__ == "__main__":
    _run_self_tests()
    print("\nExample usage:")
    print("  from shared.physics_utils import haversine_km_vec, impact_energy_j")
    print("  dists = haversine_km_vec(39.0, -105.0, cells['lat'], cells['lon'])")
    print("  energies = impact_energy_j(cells['max_hail_diameter_in'])")
