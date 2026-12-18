# Known gaps in open-hazard v1.2.1

These are limits of the open data on hand. None of them is filled with invented values.

| Gap | Status |
|---|---|
| Hail radar validation (MRMS / NEXRAD MESH) | Not on disk. `hail/cells.parquet` carries `mrms_mesh = not_on_disk`. |
| Pacific hurricane states (Alaska and others outside the 21 published jurisdictions) | Absent from the published hurricane file. Recorded in `hurricane/COVERAGE_INVENTORY.json`. A wider footprint needs a new wind reconstruction. |
| Freeze return period | Not fitted. `return_period_fit = not_fit`. |
| Wildfire | `burnable_fuel_share` and `max_burnable_slope_deg` are LANDFIRE / 3DEP neighborhood samples. They are not a burn probability. |
| FEMA LiMWA, vertical datum, vertical uncertainty | Not in the local NFHL extract. Null with reason `not_in_local_nfhl_extract`. |
| Non-convective zone reports with retired zone ids | 12,338 High Wind and 1,615 Strong Wind zone reports (2005–2024) do not match the 2025 or 2026 NWS zone files and are not placed. |
| County-coded non-convective reports without coordinates | 8 High Wind and 3 Strong Wind rows. Not placed. |
| National shoreline distance table | Not shipped. Track 2 is a point and footprint query; see README. |
| Shoreline distance coverage | Uses shoreline-tidal v1.0.0 sources. Queries outside those sources return the nearest feature in the source, which can be far away. |
| Parcel or building-level surge | Not supported. SLOSH is a regional screen; NFHL centroid results are not parcel determinations. |
