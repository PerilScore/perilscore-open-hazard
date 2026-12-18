"""H3 calls that work on both the 3.x and 4.x Python bindings."""

from __future__ import annotations

import h3


_V4 = hasattr(h3, "latlng_to_cell")


def latlng_to_cell(lat: float, lon: float, resolution: int) -> str:
    if _V4:
        return h3.latlng_to_cell(lat, lon, resolution)
    return h3.geo_to_h3(lat, lon, resolution)


def cell_to_latlng(cell: str) -> tuple[float, float]:
    if _V4:
        lat, lon = h3.cell_to_latlng(cell)
        return float(lat), float(lon)
    lat, lon = h3.h3_to_geo(cell)
    return float(lat), float(lon)


def cell_to_children(cell: str, resolution: int) -> list[str]:
    if _V4:
        return list(h3.cell_to_children(cell, resolution))
    return list(h3.h3_to_children(cell, resolution))


def get_resolution(cell: str) -> int:
    if _V4:
        return int(h3.get_resolution(cell))
    return int(h3.h3_get_resolution(cell))


def cell_area_m2(cell: str) -> float:
    return float(h3.cell_area(cell, unit="m^2"))


def cell_to_boundary_lonlat(cell: str) -> list[tuple[float, float]]:
    """Exterior ring as lon/lat pairs. The ring is not closed."""
    if _V4:
        return [(float(lon), float(lat)) for lat, lon in h3.cell_to_boundary(cell)]
    return [(float(lon), float(lat)) for lon, lat in h3.h3_to_geo_boundary(cell, geo_json=True)]
