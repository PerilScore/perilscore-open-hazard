"""LANDFIRE FBFM40 burnable classes for a neighborhood sample. Not a burn probability."""

from __future__ import annotations

import math

QUANTITY_ID = "landfire_fbfm40_neighborhood_sample_not_burn_probability"

# LANDFIRE numeric FBFM40. 91-99 are the non-burnable NB codes.
NONBURNABLE = frozenset(range(91, 100))
BURNABLE = frozenset(
    list(range(101, 105))
    + list(range(121, 125))
    + list(range(141, 150))
    + list(range(161, 166))
    + list(range(181, 190))
    + list(range(201, 205))
)


def fuel_class(code: object) -> str:
    try:
        number = int(code)
    except (TypeError, ValueError):
        return "unknown"
    if number in BURNABLE:
        return "burnable"
    if number in NONBURNABLE:
        return "nonburnable"
    return "unknown"


def neighborhood_summary(codes: list[object], slopes_deg: list[object]) -> dict:
    """Share of known samples that are burnable, and the max slope among those.

    Unknown codes, including nodata, leave the denominator. A null slope does
    not become zero. If no sample is burnable, the max slope is null.
    """
    labels = [fuel_class(code) for code in codes]
    known = [index for index, label in enumerate(labels) if label != "unknown"]
    burnable = [index for index in known if labels[index] == "burnable"]
    slopes = []
    for index in burnable:
        try:
            value = float(slopes_deg[index])
        except (TypeError, ValueError):
            continue
        if math.isfinite(value):
            slopes.append(value)
    return {
        "n_samples": len(codes),
        "n_samples_known": len(known),
        "n_samples_burnable": len(burnable),
        "n_samples_unknown": len(codes) - len(known),
        "burnable_fuel_share": (len(burnable) / len(known)) if known else None,
        "max_burnable_slope_deg": max(slopes) if slopes else None,
        "quantity_id": QUANTITY_ID,
        "sampling": "centroid_vertices_and_neighbor_centroids",
    }
