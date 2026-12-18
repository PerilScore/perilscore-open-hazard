"""Wind families, thresholds, and the quantity sentence. Families are never merged."""

from __future__ import annotations

from open_hazard.expansion.version import BASELINE_END_YEAR, BASELINE_START_YEAR, MODEL_VERSION

EVENT_TYPE_TO_FAMILY = {
    "Thunderstorm Wind": "thunderstorm_wind",
    "Marine Thunderstorm Wind": "marine_thunderstorm_wind",
    "High Wind": "high_wind",
    "Strong Wind": "strong_wind",
    "Marine High Wind": "marine_high_wind",
    "Marine Strong Wind": "marine_strong_wind",
}

CONVECTIVE_FAMILIES = frozenset({"thunderstorm_wind", "marine_thunderstorm_wind"})
INLAND_BASELINE_FAMILY = "thunderstorm_wind"
NONCONVECTIVE_FAMILIES = frozenset({"high_wind", "strong_wind"})

BASELINE_RADIUS_MILES = 25.0
EXTRA_RADIUS_MILES = (10.0, 15.0, 50.0)
ALL_RADIUS_MILES = (10.0, 15.0, 25.0, 50.0)

THRESHOLD_50_KT = 50.0
THRESHOLD_65_KT = 65.0
IMPLAUSIBLE_MAGNITUDE_KT = 900.0

SOURCE_URL = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
SOURCE_VINTAGE = (
    f"NOAA NCEI Storm Events details, local files hail/data/StormEvents_details_1996.csv.gz "
    f"through StormEvents_details_2024.csv.gz. Baseline rates use {BASELINE_START_YEAR}-"
    f"{BASELINE_END_YEAR} only. Wind MAGNITUDE is knots. MAGNITUDE_TYPE MG is a measured gust "
    "and EG is an estimated gust. ES, MS, and any other token stay OTHER. Blank stays NULL."
)

QUANTITY_SENTENCE = (
    "Count of NOAA NCEI Storm Events wind reports whose begin coordinate lies within "
    "radius_statute_mi statute miles of the H3 resolution-7 land-cell centroid, on the "
    f"sphere of radius 6371008.8 m, inclusive. Baseline years are {BASELINE_START_YEAR}-"
    f"{BASELINE_END_YEAR} ({BASELINE_END_YEAR - BASELINE_START_YEAR + 1} files). "
    "Distinct days use the NCEI local begin date. A day counts at 50 knots when the "
    "usable magnitude is at least 50 knots, and at 65 knots when it is at least 65 knots. "
    "Usable magnitude is finite, greater than 0, and below 900. MG and EG are separate "
    "observation counts. Other tokens, including ES and MS, are OTHER. A blank type is NULL. "
    "event_family is one NCEI event type and is never added to another family. "
    "A zero is a tested cell with no located usable report inside the radius. It is not "
    "a statement that wind did not occur. Reports with no begin coordinate are excluded "
    "from the cell and counted in the coverage file. This is not a damage footprint, "
    "not an ASCE gust, and not an underwriting threshold."
)


def quantity_id(family: str) -> str:
    if family not in EVENT_TYPE_TO_FAMILY.values():
        raise KeyError(family)
    return f"ncei_{family}_gust_days_within_radius_{BASELINE_START_YEAR}_{BASELINE_END_YEAR}"


def source_vintage_for(family: str) -> str:
    return f"{SOURCE_VINTAGE} event_family={family}. model_version={MODEL_VERSION}."
