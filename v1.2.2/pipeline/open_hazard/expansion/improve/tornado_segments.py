"""Choose SPC path rows the same way the v1 tornado sentence does.

Where a tornado has sg=2 segments, those segments are the path and the sg=1
summary chord is not used. A missing end at (0, 0) is not a real endpoint.
mag -9 is not an EF rating.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

QUANTITY_ID = "spc_ef2plus_tracks_within_10mi_not_cell_crossing"
NEIGHBORHOOD_RADIUS_MILES = 10.0
CATALOG_YEARS = 75  # 1950-2024


def ef2_plus_mask(mag: pd.Series) -> pd.Series:
    number = pd.to_numeric(mag, errors="coerce")
    return number.notna() & (number >= 2) & (number != -9)


def select_path_rows(catalog: pd.DataFrame) -> pd.DataFrame:
    """Return EF2+ path pieces. One tornado with segments does not also keep its chord."""
    work = catalog.loc[ef2_plus_mask(catalog["mag"])].copy()
    if work.empty:
        return work
    has_segments = set(
        zip(
            work.loc[work["sg"] == 2, "yr"].tolist(),
            work.loc[work["sg"] == 2, "om"].tolist(),
            strict=True,
        )
    )
    keys = list(zip(work["yr"].tolist(), work["om"].tolist(), strict=True))
    keep_segment = (work["sg"] == 2).to_numpy()
    keep_chord = np.array([(sg == 1 and key not in has_segments) for sg, key in zip(work["sg"], keys, strict=True)])
    return work.loc[keep_segment | keep_chord].reset_index(drop=True)


def endpoint_missing(lat: object, lon: object) -> bool:
    try:
        return float(lat) == 0.0 and float(lon) == 0.0
    except (TypeError, ValueError):
        return True


SAMPLE_STEP_M = 2_000.0
CANDIDATE_RADIUS_MILES = 12.0


def path_distances_m(lat, lon, slat: float, slon: float, elat: float, elon: float) -> np.ndarray:
    """Meters from each point to the recorded centerline.

    The projection is a local azimuthal equidistant CRS centered on the path
    midpoint. A missing end (0, 0) is the start point only. Nothing is extrapolated
    past the recorded coordinates, and no path width is applied.
    """
    from pyproj import Transformer

    lat = np.asarray(lat, dtype=np.float64)
    lon = np.asarray(lon, dtype=np.float64)
    slat, slon, elat, elon = (float(slat), float(slon), float(elat), float(elon))
    if endpoint_missing(elat, elon):
        elat, elon = slat, slon
    mid_lat = (slat + elat) / 2.0
    mid_lon = (slon + elon) / 2.0
    transformer = Transformer.from_crs(
        "EPSG:4326",
        f"+proj=aeqd +lat_0={mid_lat} +lon_0={mid_lon} +datum=WGS84 +units=m +no_defs",
        always_xy=True,
    )
    x, y = transformer.transform(lon, lat)
    x1, y1 = transformer.transform(slon, slat)
    x2, y2 = transformer.transform(elon, elat)
    dx = float(x2 - x1)
    dy = float(y2 - y1)
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return np.hypot(np.asarray(x) - x1, np.asarray(y) - y1)
    t = np.clip(((np.asarray(x) - x1) * dx + (np.asarray(y) - y1) * dy) / length2, 0.0, 1.0)
    return np.hypot(np.asarray(x) - (x1 + t * dx), np.asarray(y) - (y1 + t * dy))
