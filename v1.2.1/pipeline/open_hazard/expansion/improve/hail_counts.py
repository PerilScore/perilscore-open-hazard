"""Raw NOAA hail report counts. This does not republish the blended probability."""

from __future__ import annotations

import math

import pandas as pd

QUANTITY_ID = "noaa_storm_events_hail_report_counts_not_blended_probability"
OBSERVATION_YEARS = 29  # 1996-2024, matching the v1 hail sentence.


def dedupe_hail_reports(events: pd.DataFrame) -> pd.DataFrame:
    """Same key as hail.event_catalog.deduplicate_events: date, 0.01 degree, 0.25 inch."""
    work = events.copy()
    work["dedupe_date"] = pd.to_datetime(work["event_date"]).dt.date.astype(str)
    work["dedupe_lat"] = work["lat"].astype(float).round(2)
    work["dedupe_lon"] = work["lon"].astype(float).round(2)
    work["dedupe_size"] = (work["hail_size_in"].astype(float) * 4.0).round() / 4.0
    return work.drop_duplicates(["dedupe_date", "dedupe_lat", "dedupe_lon", "dedupe_size"]).reset_index(drop=True)


def credibility_weights(report_count: float) -> tuple[float, float]:
    """Unrounded and 3-decimal weights. c = 1 - exp(-n/20). Zero reports stay 0."""
    count = float(report_count)
    if count <= 0:
        return 0.0, 0.0
    unrounded = 1.0 - math.exp(-count / 20.0)
    return unrounded, round(unrounded, 3)
