"""FEMA coastal classes and NHC SLOSH depth bins. No eligibility rules."""

from __future__ import annotations

import math

# NHC National Storm Surge Risk Maps Version 4: class 1 is 0–1 ft, class 21 is above 20 ft, 99 is leveed.
SLOSH_LEVEE_CLASS = 99
SLOSH_ABOVE_20_CLASS = 21
BFE_MISSING_SENTINEL = -9999.0

QUANTITY_SLOSH = "nhc_slosh_mom_v4_hightide_inundation_bin_ft"
QUANTITY_FEMA_POINT = "fema_nfhl_point_intersection_not_hex_fraction"
QUANTITY_FEMA_HEX = "nfhl_hex_area_fraction_epsg5070"

SLOSH_SENTENCE = (
    "Centroid sample of the NOAA NHC National Storm Surge Risk Map Version 4 high-tide "
    "SLOSH MOM inundation GeoTIFF. Class 1 is the 0 to 1 foot bin, class 2 is 1 to 2 feet, "
    "and class 21 is above 20 feet. Class 99 is a leveed area, not a depth. "
    "Null is outside the raster or nodata, not a depth of zero. "
    "NHC states this is a city or community education screen, not a parcel-level or "
    "grid-cell determination, and not a substitute for an evacuation map."
)


def static_bfe_ft(value: object) -> float | None:
    """Return a base flood elevation in feet. The local extract uses -9999 as missing."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= BFE_MISSING_SENTINEL:
        return None
    return number


def coastal_class(fld_zone: object, zone_subty: object) -> str:
    """VE, coastal AE, or other. Coastal AE is an AE zone whose subtype contains COASTAL."""
    zone = "" if fld_zone is None else str(fld_zone).strip().upper()
    subtype = "" if zone_subty is None else str(zone_subty).upper()
    if zone == "VE":
        return "VE"
    if zone == "AE" and "COASTAL" in subtype:
        return "coastal_ae"
    return "other"


def slosh_class(value: object) -> dict:
    """Decode one NHC inundation class. Zero and null are not a measured depth."""
    if value is None:
        return {"class_value": None, "leveed": False, "depth_low_ft": None, "depth_high_ft": None, "reason": "nodata"}
    try:
        number = int(value)
    except (TypeError, ValueError):
        return {"class_value": None, "leveed": False, "depth_low_ft": None, "depth_high_ft": None, "reason": "nodata"}
    if number <= 0 or number == 255:
        return {"class_value": None, "leveed": False, "depth_low_ft": None, "depth_high_ft": None, "reason": "nodata"}
    if number == SLOSH_LEVEE_CLASS:
        return {
            "class_value": number,
            "leveed": True,
            "depth_low_ft": None,
            "depth_high_ft": None,
            "reason": "leveed_area_class_99",
        }
    if number == SLOSH_ABOVE_20_CLASS:
        return {
            "class_value": number,
            "leveed": False,
            "depth_low_ft": 20,
            "depth_high_ft": None,
            "reason": "above_20_ft",
        }
    if 1 <= number <= 20:
        return {
            "class_value": number,
            "leveed": False,
            "depth_low_ft": number - 1,
            "depth_high_ft": number,
            "reason": "one_foot_bin",
        }
    return {"class_value": number, "leveed": False, "depth_low_ft": None, "depth_high_ft": None, "reason": "nodata"}


def interpret_slosh_pixel(value: object, inside_mosaic: bool) -> dict:
    """One centroid sample. Outside the mosaic is not a depth of zero."""
    if not inside_mosaic:
        decoded = slosh_class(None)
        decoded["reason"] = "outside_mosaic"
        return decoded
    return slosh_class(value)
