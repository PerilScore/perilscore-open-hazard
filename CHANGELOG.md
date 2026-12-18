# Changelog

## v1.0.6 (2026-12-17)

Data (hurricane v2 upgrade):
- Upgraded Hurricane (`layers/h3_hurricane_open_v1_level7.parquet`, filename retained for consumer compatibility) from Holland 1980 knots-only v1 (8 states, 301,209 cells) to **Hurricane v2** (`model_version = hurricane_open_v2.0`, 21 jurisdictions: 19 Gulf + Atlantic states/DC + PR + HI, **389,725** H3 resolution-7 cells, 305,852 exposed / 83,873 unexposed).
- Physics & calibration: Willoughby, Darling & Rahn (2006) dual-exponential wind field, 15-minute track steps with dateline-safe longitude unwrapping for Pacific tracks, NOAA IBTrACS v04r01 observed RMW, continuous NOAA CUSP coastal internal boundary layer transition, and land-mask-aware multi-landfall Kaplan-DeMaria inland decay.
- Outputs: primary 1-minute sustained winds in mph and kt plus WMO TD-1555 3-second gusts in mph (open_water 1.17x, coastal 1.24x, inland 1.31x), hierarchical Empirical-Bayes pooled L-moments GPD return periods (10-500 yr, 0 monotonicity violations, 0 ceiling nulls, 0 sub-34 kt artifacts), six annual exceedance probabilities (p_ts_annual, p_cat1_annual-p_cat5_annual), historical threshold storm counts, peak historical winds, and peak storm name/year/ID over the 76-year 1950-2025 HURDAT2 record.
- Public Open-Hazard contract: `h3_index` + `h3_int`, no score columns, `null` (never `0.0`) for unexposed/sub-TS wind speeds with `wind_withheld_reason`.
- All other six layers (earthquake, flood, wildfire, hail, tornado, fire stations) are byte-identical to v1.0.5.

Documentation & tiles:
- Fixed `DATA_DICTIONARY.md` so the four USFS wildfire columns (`whp_mean`, `whp_pixel_count`, `burn_probability_mean`, `burn_probability_pixel_count`) appear in the Wildfire table rather than Earthquake, and documented all Hurricane v2 columns.
- Updated R2 `v1.0.6/manifest.json` attribution to `PerilScore open-hazard v1.0.6, PerilScore.com, CC BY 4.0`.

## v1.0.5 (2026-12-16)

Data (all six H3 hazard layers):
- Added coastal and boundary H3 cells whose polygons intersect U.S. Census land (`state_method = census_cb_2021_largest_overlap`), filling shoreline and island gaps along CONUS coasts:
  - Earthquake (res 8): 10,264,674 -> 10,296,106 rows (+31,432)
  - Flood (res 8): 10,264,702 -> 10,296,115 rows (+31,413)
  - Wildfire (res 8): 10,264,702 -> 10,296,115 rows (+31,413)
  - Hail (res 7): 1,466,386 -> 1,476,350 rows (+9,964)
  - Tornado (res 7): 1,466,386 -> 1,476,350 rows (+9,964)
  - Hurricane (res 7): 296,606 -> 301,209 rows (+4,603)
- Fire stations (`us_fire_stations_open_v1.parquet`, `fire_stations/us_fire_stations_open_v1.geojson`) are unchanged (31,892 rows, byte-identical to v1.0.2).
- Companion dataset added under `shoreline-tidal/v1.0.0/`: NOAA CUSP open-ocean shoreline (323,670 segments), classified coastal shoreline (1,273,198 segments), and USGS NHD high-resolution tidal water (327,323 features) in GeoParquet 1.1 and GeoPackage formats.

## v1.0.3 / v1.0.4 (2026-12-15)

Data (wildfire):
- Added 30 m Wildfire Hazard Potential (`whp_mean`, `whp_pixel_count`) and annual burn probability (`burn_probability_mean`, `burn_probability_pixel_count`) from USDA Forest Service Wildfire Risk to Communities, 2nd edition, 2024 (RDS-2020-0016-2), averaged over pixels whose centers fall inside each H3 resolution-8 cell. (Tile builds shipped as v1.0.3 / v1.0.4; full Parquet bundle published in v1.0.5.)

## v1.0.2 (2026-12-14)

Data (flood only):
- Re-fetched 109 FEMA NFHL county flood map files (`DFIRM_ID`) in 40 states that were incomplete or missing in the earlier state downloads: 759,044 features expected, 759,028 loaded, 0 skipped (16 came back with no geometry after server-side generalization). 19 of the 109 were missing entirely, including Teton ID, Hood River OR, and Garfield WA. 65 of the 109 have FIRM panels that became effective after May 2026, so most of the shortfall was FEMA map revisions, not failed downloads.
- New null reason `unmapped: no FEMA digital flood map polygon in this area` (1,615,434 cells): the cell's county has no FEMA flood map polygon, or the cell is outside every polygon of its state's complete map. Unmapped is not low risk. The reason `not checked against a state flood map` is gone.
- `sfha_fraction`: 23,281 cells went from null to a positive share, 1,416 went from positive to null, and 43,242 positive shares changed value (25,886 by more than 0.01). Largest null-to-positive gains: TX 6,018, NY 5,410, GA 2,352, ID 2,042, NE 1,839.
- Of the 204,134 cells that were `not checked` in v1.0.1: 194,897 are now unmapped, 8,792 are `no special flood hazard area polygon in the loaded map`, and 445 have a positive share. 1,420,537 cells that read `no special flood hazard area polygon in the loaded map` are now unmapped.
- Final flood reasons: positive 2,624,747; no special flood hazard area polygon in the loaded map 6,024,521; unmapped 1,615,434. Rows stay 10,264,702. Only `sfha_fraction`, `sfha_reason`, and `source_vintage` changed. The other six files are byte-identical to v1.0.1.

Documentation: flood quantity sentence, data dictionary, coverage, manifest, and notices describe the two null reasons.

File paths are unchanged. The v1.0.0 and v1.0.1 full packs stay available.

## v1.0.1 (2026-12-14)

Data:
- Fire stations: removed `fs31290`, a duplicate of `fs31289` (Fort Monmouth Fire & Emergency Services Station 2). Rows: 31,893 to 31,892. Other shared points are kept, since several departments or a headquarters and a station can list one address.
- Fire stations: fixed five names and departments that had stored UTF-8 punctuation as Latin-1 (`fs00457`, `fs13903`, `fs21233`, `fs23728`, `fs31247`). Parquet, GeoJSON, and FIRE_STATIONS_MANIFEST.json updated.
- Wildfire: `fuel_model_name` filled with GR5, GR6, GR7, and GR8 for FBFM40 codes 105 to 108 (119,715 rows that were null). Every other column is identical row by row.
- Earthquake, flood, hurricane, hail, and tornado Parquet files are byte-identical to v1.0.0.

Documentation:
- Dataset card and README: hurricane covers 8 states only, about 25% of winds are null by design, and null does not mean safe.
- Warning that hurricane cells with `n_storms_sampled` 1 or 2 are fit from very few storms. Suggested filter: `n_storms_sampled` >= 3.
- Hail columns described as blended estimates of report likelihood, not annual probabilities.
- RELEASE_MANIFEST.json: real `source_url` and `coverage_id` for the six hazard layers.
- Clarified the hurricane zero sentence, the 28 Florida cells missing from earthquake, wildfire slope nulls, thin fire station coverage in HI, PR, and DC, blank `fdid` values, and shared fire station points.

File paths are unchanged. The v1.0.0 full pack stays available.

## v1.0.0 (2026-12-14)

First public edition.
