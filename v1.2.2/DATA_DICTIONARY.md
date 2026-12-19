# Open Hazard expansion dictionary

Edition `open-hazard-v1.2.2`. Model version `open_hazard_expansion_v1.2.0`.

This file describes the expansion products staged under `data/open_hazard/expansion/v1.2.0/`. It does not replace `open_hazard/DATA_DICTIONARY.md`, which is the locked v1.0.0 dictionary and is left byte-for-byte as published.

These products are measurements. There is no `score` column. A stored zero means the cell or station was tested and the count was zero. A missing row means it was not in the tested set. Null is missing, not a fabricated zero.

In the staging area nothing was copied into `release/` or uploaded. This copy ships inside the v1.2.2 release directory (unchanged from v1.2.0 apart from this edition label).

## Track 1 — NCEI wind

Source: `hail/data/StormEvents_details_1996.csv.gz` through `2024.csv.gz`. Baseline rates use 2005–2024 (20 files). Magnitude is knots. `MG` is a measured gust, `EG` is an estimated gust, any other token is `OTHER`, blank is `NULL`.

`wind/wind_events_raw.parquet` keeps every row whose event type is Thunderstorm Wind, Marine Thunderstorm Wind, High Wind, Strong Wind, Marine High Wind, or Marine Strong Wind. Families are never merged. Unlocated rows stay in this file and are not given a county centroid. `location_status` is `located`, `missing_coordinates`, or `invalid_coordinates` (`0,0` and out-of-range).

`wind/<family>/radius_<miles>mi/cells.parquet` is one row per CONUS H3 resolution-7 land cell (1,466,386). The inland baseline is `thunderstorm_wind` at 25 statute miles. Extra radii are 10, 15, and 50 miles, in their own directories. `high_wind` and `strong_wind` are the non-convective evaluations. Marine families are separate and use 25 miles only.

Distance is the cell centroid to the event begin coordinate on a sphere of radius 6,371,008.8 m, inclusive. One mile is 1,609.344 m. It is not a hexagon intersection and not a damage footprint.

Cell columns include `n_located_events`, `n_distinct_days_ge_50kt`, `n_distinct_days_ge_65kt`, `mean_distinct_days_per_year_ge_50kt`, `mean_distinct_days_per_year_ge_65kt` (the counts divided by 20), `n_events_ge_50kt`, `n_events_ge_65kt`, `n_events_below_50kt`, `n_obs_mg`, `n_obs_eg`, `n_obs_other`, `n_obs_null`, the matching `share_obs_*` (null when `n_located_events` is 0), `n_years_with_located_event`, and `max_magnitude_kt` (null when none).

`annual.parquet` repeats those counts by year and omits cell-years with no located usable event. That omission means zero for a cell that exists in `cells.parquet`.

Quantity id: `ncei_<family>_gust_days_within_radius_2005_2024`. The raw file's id is `ncei_wind_event_extract_not_a_cell_rate`. The 50 kt and 65 kt cuts are named measurement cuts, not eligibility rules.

## Track 2 — shoreline and tidal distance

Source files, read and not rewritten: `open_hazard/shoreline-tidal/open-hazard-shoreline-tidal-v1.0.0/`.

Eight NHD foreshore polygons on the Lake Erie shore of northwest Pennsylvania are removed from query layers: `130030651`, `130030653`, `130030655`, `130030657`, `130030659`, `130030661`, `130030663`, `130030665`. The other Pennsylvania tidal features, on the Delaware River, stay. `shoreline/EXCLUSION.json` records the source sha256.

A query result has distances in meters and statute miles for:

| Layer | Features |
|---|---|
| `open_ocean` | NOAA CUSP `ocean_shoreline` |
| `connected_tidal_waterway` | NHD `bay_inlet`, `estuary`, `tidal_river`, `tidal_canal`, `tidal_lake_pond`, `tidal_creek_line`, `tidal_canal_line` |
| `foreshore` | remaining foreshore polygons |
| `tidal_water_including_ocean` | every remaining tidal feature, including NHD ocean polygons |

Each layer keeps `nearest_lat`, `nearest_lon`, `feature_id`, `feature_class`, `connectivity`, `horizontal_accuracy`, and `source`. `horizontal_accuracy` is the CUSP `hor_acc` on a shoreline segment and null on NHD water. `feature_id` is the NHD `permanent_identifier`, or the row index of `ocean_shoreline.parquet`.

`distance_method` is `local_azimuthal_equidistant_wgs84`, centered on the query. Source coordinates are NAD83 stored as EPSG:4326. In the United States those differ by less than about 2 m. `query_kind` is `point` or `footprint`. A footprint that intersects a feature has distance 0. A footprint whose bounding-box diagonal exceeds 50 km is rejected. The footprint result also carries the centroid distance so the difference is visible.

Notices on every result: NOAA CUSP is not for use in litigation, has no warranty, and is not for navigation. Credit NOAA National Geodetic Survey, Continually Updated Shoreline Product. Credit U.S. Geological Survey, National Hydrography Dataset (high resolution).

## Track 3 — SLOSH screen and FEMA point

`surge/slosh_hightide_centroid.parquet` samples NOAA NHC SLOSH MOM Version 4 high-tide categories 1–5 at the land-cell centroid. Class 1 is 0–1 ft, class 2 is 1–2 ft, class 21 is above 20 ft (`depth_high_ft` null), class 99 is a leveed area and not a depth. Class 0, 255, and null are nodata, not a depth of zero. A centroid outside a raster has reason `outside_mosaic`. The mosaic is Atlantic and Gulf. It does not cover the Pacific, the Great Lakes, Alaska, or Hawaii.

Quantity id: `nhc_slosh_mom_v4_hightide_inundation_bin_ft`. NHC states this is a community education screen, not a parcel-level or grid-cell determination, and not for navigation, permitting, legal, or regulatory use. Column `screening_limitation` is `community_screen_not_parcel_or_grid_cell`.

FEMA point fields come from `flood/data/nfhl/nfhl_<STATE>.gpkg`. `coastal_class` is `VE` when `FLD_ZONE` is VE, `coastal_ae` when `FLD_ZONE` is AE and `ZONE_SUBTY` contains `COASTAL`, and `other` otherwise. `static_bfe_ft` and `depth_ft` store `-9999` as null. `limwa`, `vertical_datum`, and `vertical_uncertainty` are null with reason `not_in_local_nfhl_extract`. Quantity id: `fema_nfhl_point_intersection_not_hex_fraction`. No polygon at the point is `no_nfhl_polygon_at_point`, which is not a Zone X determination and not a zero.

## Track 4 — freeze

Source: NOAA GHCN-Daily `ghcnd-stations.txt` and `by_year/1991.csv.gz` through `2024.csv.gz`. Files have no header. `TMIN` and `TMAX` are tenths of a degree Celsius. `-9999` is missing. A blank `Q_FLAG` is accepted. Any other flag is rejected and breaks a run the same way a missing day does.

Stations whose id starts with `US` or `RQ` are kept. Alaska and Hawaii use `US`. Puerto Rico uses `RQ`. `freeze/stations.parquet` has every one of those stations. `on_conus_land_grid` is false for stations whose H3 cell is not in the CONUS land grid, including Alaska, Hawaii, and Puerto Rico. Those stations are not dropped.

Climatology is 1991–2020. A station-year is eligible when it has at least 300 accepted TMIN days. `mean_freezing_days_per_eligible_year` is null when no year is eligible. The extreme minimum uses every accepted TMIN in the window, including incomplete years (`extreme_min_includes_incomplete_years` is true). `p01_tmin_c_eligible_years` is the empirical 1st percentile of accepted TMIN in eligible years. `return_period_fit` is `not_fit`.

A freezing day is `TMIN <= 0 °C` (32 °F). Consecutive-run columns are `max_consecutive_tmin_le_0c_days` and `max_consecutive_tmax_le_0c_days`. Hard-freeze thresholds are parameters, not underwriting cutoffs: `hard_freeze_min_days` is 3, and the thresholds are 20 °F, 24 °F, and 28 °F (`threshold_c_le_20f`, `threshold_c_le_24f`, `threshold_c_le_28f`). Day counts and run counts are `days_le_20f` and `runs_at_least_3d_le_20f`, and the same for 24 °F and 28 °F.

`n_accepted_tmin_days_2021_2024` counts accepted days after the climatology. Those days are not in the rates.

`freeze/cells.parquet` keeps, for each occupied H3 resolution-7 land cell, the station with the most eligible TMIN years (`station_selection=most_complete_tmin_years`). Ties break on accepted TMIN days, then station id. `n_stations_in_cell` is the count. Cells with no station are absent.

Quantity id: `ghcn_daily_freeze_metrics_1991_2020`.

## Track 5 — counts beside the published layers

Published v1 Parquet files are not rebuilt.

Hail, `hail/cells.parquet`. Quantity id `noaa_storm_events_hail_report_counts_not_blended_probability`. Containing-cell counts of deduped NOAA hail reports, 1996–2024 (29 years). The dedupe key is local date, latitude and longitude rounded to 0.01 degree, and size rounded to 0.25 inch. `credibility_weight_unrounded` is `1 - exp(-n/20)`. `credibility_weight_rounded_3dp` is that value rounded to three decimals. Zero reports stay 0. State priors `prior_p_<threshold>_annual` are the Poisson rates from `hail.return_periods.state_prior_rates`, and `prior_p_<threshold>_annual_percent` is that probability times 100 for display. They are not a blended cell probability. `mrms_mesh` is `not_on_disk`. A stored zero is a tested land cell.

Tornado, `tornado/ef2plus_within_10mi.parquet`. Quantity id `spc_ef2plus_tracks_within_10mi_not_cell_crossing`. Distinct SPC tornadoes, 1950–2024, numeric magnitude at least 2 and not -9, whose recorded centerline comes within 10 statute miles of the centroid. `sg=2` segments replace the `sg=1` chord when any segment exists. A missing end `(0, 0)` is the start point only. `tracks_per_year` is the count divided by 75. This does not replace `ef2_plus_paths_crossing_count`. No path width.

Wildfire, `wildfire/neighborhood.parquet` (sentinels in `neighborhood_sentinels.parquet` until the full grid is sampled). Quantity id `landfire_fbfm40_neighborhood_sample_not_burn_probability`. Samples are the centroid, the cell vertices, and the neighbor centroids. A normal hex has six vertices and six neighbors, 13 samples. A cell whose boundary crosses an icosahedron face edge keeps the extra vertices, so some cells have 14 or 15 samples. `burnable_fuel_share` is burnable samples divided by known samples. Unknown codes, including nodata, leave the denominator. `max_burnable_slope_deg` is the maximum finite 3DEP slope among burnable samples, and is null when none are burnable. Not a burn probability and not a 30 m census.

Hurricane, `hurricane/COVERAGE_INVENTORY.json`. Quantity id `holland_hurricane_coverage_inventory_no_new_winds`. State counts, null winds, and withheld reasons from the published v1.0.6 file. No wind value is copied and the Holland model is not rerun. The published file's sha256 is checked before and after the read.

Flood, `flood/POINT_VERSUS_HEX.json`. The same coordinate returns `nfhl_hex_area_fraction_epsg5070` from the published resolution-8 layer (`hex_sfha_fraction`, null when the published row is absent or null) and `fema_nfhl_point_intersection_not_hex_fraction` from the local NFHL polygon. The v1 flood Parquet is not rebuilt.

## Provenance footer

Expansion Parquet files carry an `open_hazard_expansion` footer with `edition`, `model_version`, `generated_at_utc`, `quantity_id`, and `quantity_sentence`. `gate_status` in that footer is the build's own check. The validation JSON next to the product is the gate record.


## Additions made during the independent audit (2026-12-18)

### Zone-located non-convective wind

`expansion/wind/zone_located_nonconvective/<high_wind|strong_wind>/radius_<10|15|25|50>mi/{cells,annual}.parquet`

Same columns as the point-radius wind cell files, plus `location_method = nws_public_forecast_zone_polygon`. Quantity id `ncei_<family>_zone_located_gust_days_within_radius_2005_2024`. A zone report counts for a cell when the EPSG:5070 planar distance from the cell centroid to the report's NWS public forecast zone polygon is at most the radius. Reports that carry coordinates use centroid-to-point distance. `zone_report_placement.parquet` lists each zone report, its zone key, whether it matched, and which zone shapefile matched. `ZONE_VALIDATION.json` holds match shares and gates.

### FEMA NFHL at the resolution-7 centroid

`expansion/surge/fema_nfhl_centroid_res7.parquet`, quantity id `fema_nfhl_centroid_polygon_intersection_not_hex_fraction`.

| Column | Meaning |
|---|---|
| `centroid_nfhl_polygon_hit` | true when an NFHL polygon contains the cell centroid |
| `fld_zone`, `zone_subty`, `sfha_tf` | NFHL attributes of the chosen polygon |
| `static_bfe_ft`, `depth_ft` | feet; -9999 stored as null |
| `coastal_high_hazard_class` | `VE`, `coastal_ae` (AE with COASTAL in the subtype), or `other`; null when no polygon |
| `zone_v_flag` | true when `fld_zone` is V |
| `n_polygons_containing_centroid` | polygons containing the centroid; coastal class then smallest source-CRS area wins |
| `reason` | `polygon_hit` or `no_nfhl_polygon_at_centroid` |
| `limwa`, `vertical_datum`, `vertical_uncertainty` | null, reason `not_in_local_nfhl_extract` |

This is a centroid sample. It is not the published resolution-8 `sfha_fraction` and not a parcel determination.

### Query tool

`tools/expansion_query.py` returns shoreline distances, the flood point-versus-hex comparison, and the containing resolution-7 cell measurements. See README and `examples/example_results.json`.
