"""The eight northwest Pennsylvania Lake Erie foreshore polygons.

Identified in shoreline-tidal v1.0.0 ``tidal_water.parquet``. They are the only
tidal features whose centroids fall inside the Great Lakes boxes below.
"""

from __future__ import annotations

ERIE_FORESHORE_IDS = (
    "130030651",
    "130030653",
    "130030655",
    "130030657",
    "130030659",
    "130030661",
    "130030663",
    "130030665",
)

# xmin, ymin, xmax, ymax in the stored longitude/latitude.
GREAT_LAKES_BOXES = {
    "superior": (-92.3, 46.3, -84.2, 49.1),
    "michigan": (-88.2, 41.5, -84.6, 46.2),
    "huron": (-84.9, 43.0, -79.6, 46.4),
    "erie": (-83.6, 41.2, -78.7, 42.95),
    "ontario": (-79.9, 43.1, -76.0, 44.4),
}

CONNECTED_TIDAL_CLASSES = frozenset(
    {
        "bay_inlet",
        "estuary",
        "tidal_river",
        "tidal_canal",
        "tidal_lake_pond",
        "tidal_creek_line",
        "tidal_canal_line",
    }
)

EXCLUSION_REASON = (
    "NHD foreshore polygons on the Lake Erie shore of northwest Pennsylvania. "
    "Great Lakes water is not the open ocean and is not a connected tidal waterway. "
    "The forty-two other Pennsylvania tidal features are on the Delaware River and stay."
)


def is_excluded(identifier: object) -> bool:
    return str(identifier).strip() in set(ERIE_FORESHORE_IDS)


def great_lakes_box(lon: float, lat: float) -> str | None:
    for name, (xmin, ymin, xmax, ymax) in GREAT_LAKES_BOXES.items():
        if xmin <= lon <= xmax and ymin <= lat <= ymax:
            return name
    return None
