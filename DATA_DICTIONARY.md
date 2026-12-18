<!-- open hazard dictionary --edition v1.0.5; do not edit -->

# Open hazard pack v1

Edition v1.0.5. Physical H3 measurements. There is no blended score, no quantile band, and no composite.

## Edition v1.0.5 changes

- Wildfire (added in v1.0.3/v1.0.4 tile builds, in the full Parquet bundle from v1.0.5): four columns from USDA Forest Service Wildfire Risk to Communities, 2nd edition, 2024 (RDS-2020-0016-2): `whp_mean`, `whp_pixel_count`, `burn_probability_mean`, and `burn_probability_pixel_count`. See Wildfire, resolution 8.
- Coastal and boundary coverage (v1.0.5): H3 cells whose polygons intersect U.S. Census land (`state_method = census_cb_2021_largest_overlap`) were added to all six hazard layers, filling shoreline and island gaps along CONUS coasts. Row counts in v1.0.5: earthquake 10,296,106; flood 10,296,115; wildfire 10,296,115 (resolution 8); hail 1,476,350; tornado 1,476,350; hurricane 301,209 (resolution 7). Fire stations stay at 31,892 rows.
- Some counts later in this dictionary describe earlier editions and are labeled that way, for example "This edition has 10,264,674 earthquake rows" and hurricane "296,606 cells" (both v1.0.2 counts). `COVERAGE.json` is unchanged from v1.0.2.
- Probability and share columns are stored as fractions from 0 to 1 in the Parquet files (`burn_probability_mean`, `blended_estimate_p_report_ge_1in`, `blended_estimate_p_report_ge_2in`, `centerline_touch_probability`, `sfha_fraction`). The browser tool in this repository displays them as percentages.
- Companion dataset: Ocean Shoreline & Tidal Water v1.0.0 under `shoreline-tidal/v1.0.0/` on the Hugging Face dataset. It is a set of reference layers, not H3 cells, and is described in the README and in `shoreline-tidal/v1.0.0/README.md`.

The release bundle stores each layer under `layers/`. `RELEASE_MANIFEST.json` records the path, row count, resolution, sha256, and source vintage of each file.

## Quantity contract

Every row carries `quantity_id`, one dictionary-encoded token for what the numbers are. The Parquet footer repeats that token and the full `quantity_sentence`, plus `edition`, `coverage_sentence`, `h3_resolution`, and `sampling`. `sampling` is `centroid`, `polygon_intersection`, `v2_extract`, or `catalog_rebuild`. Open the schema metadata with pyarrow. The repository is not required.

`provisional` is an extra footer key, `true` or `false`. `true` means a later edition replaces this quantity. The sentence describes the bytes in the file. Earthquake, hurricane, flood, wildfire, hail, and tornado are not provisional.

`state_method` records which rule labeled `state`. A value already on the row is left as it is.

Resolution 8 is the H3 index of the row, not the source grid. An earthquake or wildfire value is the raster pixel at the cell centroid. Neighboring resolution-8 cells can share one source pixel. The index does not make the measurement finer than that pixel.

Charleston resolution-7 8744d071dffffff is not the parent of resolution-8 8844d070adfffff. The neighbor 8744d070affffff is not the containing cell.

Centroid sample of the 0.05 degree (0.05°) USGS revised 2023 NSHM (2023.R2, DOI 10.5066/P14VGAV4) CONUS uniform-hazard grids for site class BC (Vs30 = 760 m/s), in g. Neighboring resolution-8 cells share one source pixel (up to 43 res-8 cells per pixel). The ground motion is not multiplied by vs30_slope_m_s. This is not a fault-distance model.

quantity_id: `nshm2023r2_conus_0p05deg_vs760_centroid_g`

H3 resolution: 8

## Earthquake, resolution 8

Each `*_site_class_bc_g` number is ground motion in g for site class BC at the 0.05 degree pixel under the cell centroid. This file stores no null and no 0 on those six columns. A cell with no earthquake row had a 475-year PGA sample that was missing or not greater than 0, and that absence is not 0 g. This edition has 10,264,674 earthquake rows, 28 fewer than the flood and wildfire grid. All 28 are Florida island cells west of Key West, in the Marquesas Keys and the Dry Tortugas, for example `88441436b1fffff`. 0 g is not stored.

Example row, Los Angeles:

| h3_index | pga_10pct_50yr_site_class_bc_g | vs30_slope_m_s | site_class_from_vs30 |
|---|---|---|---|
| 8829a1d757fffff | 0.4433193504810333 | 310.8283386230469 | D |

`site_class_from_vs30` in that row is the slope-based class, not the BC site of that PGA.

Resolution 8 is the H3 index. The hazard grid is the 0.05° raster below. `nshm_row` and `nshm_col` are that source pixel for the cell centroid, taken from the 475-year PGA raster. Fault distance and the historical catalog are not inputs.

Join on `parent_state_abbrev`. That is the only join key. `census_cartographic_state` is the display name (Census cartographic county, or the parent land-cell name on a miss). It is not the site the PGA applies to and it is not the join key. The file name stays `h3_earthquake_open_v1_level8.parquet`.

| Column | Unit |
|---|---|
| `pga_10pct_50yr_site_class_bc_g` | Peak ground acceleration, 10% in 50 years (475-year), site class BC, g |
| `pga_2pct_50yr_site_class_bc_g` | Peak ground acceleration, 2% in 50 years (2475-year), site class BC, g |
| `sa_0p2s_10pct_50yr_site_class_bc_g` | Spectral acceleration at 0.2 s, 10% in 50 years, site class BC, g |
| `sa_1p0s_10pct_50yr_site_class_bc_g` | Spectral acceleration at 1.0 s, 10% in 50 years, site class BC, g |
| `sa_0p2s_2pct_50yr_site_class_bc_g` | Spectral acceleration at 0.2 s, 2% in 50 years, site class BC, g |
| `sa_1p0s_2pct_50yr_site_class_bc_g` | Spectral acceleration at 1.0 s, 2% in 50 years, site class BC, g |
| `vs30_slope_m_s` | USGS global slope-based Vs30, m/s. A different grid from the PGA. Not a multiplier. |
| `site_class_from_vs30` | A–E from `vs30_slope_m_s` at the NEHRP breaks 1500 / 760 / 360 / 180 m/s. Not the BC site of the PGA. |
| `census_cartographic_state` | Display state name. Not the join key. |
| `nshm_row` | Row of the shared 0.05° source pixel |
| `nshm_col` | Column of the shared 0.05° source pixel |

### Source grid

Measured on the six revised GeoTIFFs. Bounds are the raster edges, west, south, east, north.

| Field | Value |
|---|---|
| CRS | EPSG:4326 |
| Width × height | 1166 × 504 |
| Pixel | 0.05° |
| Bounds | −125.025, 24.375, −66.725, 49.575 |
| Pixel count | 587,664 |
| Nodata | −9999 |
| Site class | BC (Vs30 = 760 m/s) |

The six rasters, and no others:

- `pga_10pct_50yr_vs760.tif`
- `pga_2pct_50yr_vs760.tif`
- `sa_0p2s_10pct_50yr_vs760.tif`
- `sa_0p2s_2pct_50yr_vs760.tif`
- `sa_1p0s_10pct_50yr_vs760.tif`
- `sa_1p0s_2pct_50yr_vs760.tif`

`vs30_slope_m_s` is a separate USGS global slope-based grid at about 30 arc-seconds (`the USGS global slope-based Vs30 grid`). It is not the NSHM pixel. The ground motion is not multiplied by `vs30_slope_m_s`. `site_class_from_vs30` is labeled from that Vs30 sample, so the class can change inside one NSHM pixel, and it is not the site class BC condition of the PGA columns.

Area of the H3 polygon intersected with the union of loaded NFHL polygons, divided by the H3 polygon area, in EPSG:5070. The NFHL polygons were fetched with server-side generalization (maxAllowableOffset = 0.001 degrees, about 100 m), so polygon edges are approximate at this resolution. The number is a share of the cell area, not a FEMA flood zone determination. Null means the loaded map does not show a special flood hazard area polygon here, or FEMA has no digital flood map polygon in the area; sfha_reason says which. 0 is not used. Absence of a row means the parent state had no usable GeoPackage, and is not a zero.

quantity_id: `nfhl_hex_area_fraction_epsg5070`

H3 resolution: 8

## Flood, resolution 8

`sfha_fraction` is the share of the cell area that intersects the loaded special flood hazard area polygons. Null means the loaded map shows no such polygon here, or FEMA has no digital flood map polygon in the area, and `sfha_reason` says which. 0 is not stored.

Example row, Miami:

| h3_index | sfha_fraction | sfha_reason |
|---|---|---|
| 8844a11285fffff | 0.6279005066754975 | null |

Area fractions from FEMA NFHL polygons, not a zone name stamped on the centroid.

Join on `parent_state_abbrev`. That is the only join key. `census_cartographic_state` is the display name and is not the join key.

The number is a share of the cell area, not a FEMA zone determination. Null means the loaded map does not show a special flood hazard area polygon here, or FEMA has no digital flood map polygon in the area. 0 is not used.

| Column | Unit |
|---|---|
| `sfha_fraction` | Share of the cell area intersecting loaded special flood hazard area polygons, or null |
| `sfha_reason` | Plain reason when `sfha_fraction` is null, or null when the share is positive |
| `census_cartographic_state` | Display state name. Not the join key. |

`sfha_fraction` is the area of the H3 cell polygon intersected with the union of loaded special flood hazard area polygons, divided by the area of that cell polygon. Both areas are measured in EPSG:5070. Overlapping polygons are unioned before the ratio, so they are not counted twice. It is not a FEMA flood-zone determination.

`sfha_reason` has two values. `no special flood hazard area polygon in the loaded map`: the cell's county has loaded NFHL polygons, and no special flood hazard area polygon meets the cell. `unmapped: no FEMA digital flood map polygon in this area`: the cell's Census 2021 cartographic county has no loaded NFHL polygon of any zone (AREA NOT INCLUDED does not count), or the cell lies outside the extent of its parent state's polygons. Unmapped means FEMA has no digital flood map there. It does not mean low flood risk. In v1.0.2 the counts are: positive share 2,624,747 cells, `no special flood hazard area polygon in the loaded map` 6,024,521, and `unmapped: no FEMA digital flood map polygon in this area` 1,615,434. The v1.0.0 and v1.0.1 reason `not checked against a state flood map` is no longer used. A cell is tested against its parent state flood map when its centroid falls inside that GeoPackage's total bounds plus 0.03 degrees. The loaded zone filter is `SFHA_TF = T OR FLD_ZONE IN (AE, VE)`. Polygons outside that filter are not loaded, so an empty intersection is not proof the cell was mapped and found to be outside the special flood hazard area. `FLOAT_SLACK` is 1e-4, the tolerance for a value outside `[0, 1]`. A positive share inside `(0, 1]` is stored as computed, including values within 1e-4 of 1. A share further outside `[0, 1]` fails the build. 0 is not stored.

Florida is included only when `the Florida NFHL GeoPackage` exists and `nfhl_FL.gpkg.receipt.json` matches the file's byte size and sha256. Include mode publishes every parent-FL grid cell. A null fraction is not a stored zero. Omission mode publishes no parent-FL row. The clause `Florida is absent` is written on every flood row if and only if Florida was omitted. `COVERAGE.json` records `florida` as `included` or `omitted_no_nfhl_FL_gpkg` from the written Parquet. Miami and Tampa in the report are the containing-cell share, or an explicit omission sentence. Other states use state GeoPackages fetched from the same service in May 2026. In v1.0.2, 109 county flood map files (`DFIRM_ID`) in 40 states that were short or missing in those files were re-fetched in full on 2026-12-14 and replaced in their state file, with a receipt per county giving the expected and fetched feature counts.

Server-side generalization stays `maxAllowableOffset` 0.001 degrees, about 100 m. At resolution 8 that offset is material, so polygon edges are approximate. The same offset is what the downloader requests for every state; the May state files have no receipts. The Florida fetch and the v1.0.2 county re-fetch have receipts. The county re-fetch skipped 0 features; 16 of its 759,044 features came back with no geometry after the server-side generalization and are not loaded. Source rings are stored as one Polygon, so holes are not separate rings. Alaska and Hawaii GeoPackages are on disk and are not on this CONUS grid. A null fraction is not a finding that the cell is low risk, and this share is not a flood-zone determination.

LANDFIRE LF2024 FBFM40 fuel-model code at the H3 resolution-8 centroid, plus slope in degrees at that centroid from a slope raster derived from the USGS 3DEP 1-arc-second DEM, using per-row geodesic pixel spacing. This is not a burn probability and not an FSim product. A slope_deg of 0 is flat ground. Null slope means the centroid is outside the 3DEP mosaic or next to a DEM void; it is not flat terrain.

quantity_id: `landfire_fbfm40_centroid_code_and_slope_not_burn_probability`

H3 resolution: 8

## Wildfire, resolution 8

`fuel_model_fbfm40` is the fuel-model code at the centroid, not a burn probability, and 0 is not stored. `fuel_model_name` is the Scott and Burgan short name for the code. Codes 105, 106, 107, and 108 are the LANDFIRE FBFM40 grass models GR5, GR6, GR7, and GR8 (33,088, 34,660, 13,224, and 38,743 rows). v1.0.0 left those 119,715 names null. v1.0.1 fills them, so this file has no null `fuel_model_name`. `slope_deg` of 0 is flat ground (123,889 rows). Null `slope_deg` would mean the centroid is outside the mosaic or on a void, and this file has no null slope.

Example row, Paradise, California:

| h3_index | fuel_model_fbfm40 | fuel_model_name | slope_deg |
|---|---|---|---|
| 882814a23bfffff | 186 | TL6 | 1.4741177558898926 |

LANDFIRE LF2024 FBFM40 fuel-model code at the H3 resolution-8 centroid, plus slope in degrees at that centroid. `fuel_model_fbfm40` is a fuel-model code, not a burn probability. `fuel_model_name` is the Scott and Burgan short code. An unknown code is null, not a guessed name. This is not a burn probability and not an FSim product.

Join on `parent_state_abbrev`. `census_cartographic_state` is the display name and is not the join key. The file name stays `h3_wildfire_open_v1_level8.parquet`.

| Column | Unit |
|---|---|
| `fuel_model_fbfm40` | LANDFIRE LF2024 FBFM40 integer code at the centroid. A fuel-model code, not a burn probability. |
| `fuel_model_name` | Scott and Burgan short code for that integer (`GR2`, `NB1`). Null when the code is unknown. |
| `slope_deg` | Slope in degrees from the USGS 3DEP 1-arc-second DEM, at the centroid |
| `slope_in_domain` | True if and only if `slope_deg` is finite |
| `whp_mean` | Mean 30 m Wildfire Hazard Potential index across pixels whose center falls in the H3 resolution-8 cell (USFS Wildfire Risk to Communities, 2nd edition, 2024, RDS-2020-0016-2). Null when no valid WHP pixel center falls in the cell (846 rows in v1.0.5). |
| `whp_pixel_count` | Count of valid 30 m WHP pixels whose center falls in the cell. |
| `burn_probability_mean` | Mean 30 m annual burn probability across pixels whose center falls in the H3 resolution-8 cell (USFS Wildfire Risk to Communities, 2nd edition, 2024, RDS-2020-0016-2). Null when no valid pixel center falls in the cell (846 rows in v1.0.5). |
| `burn_probability_pixel_count` | Count of valid 30 m burn-probability pixels whose center falls in the cell. |
| `census_cartographic_state` | Display state name. Not the join key. |

Slope is derived from USGS 3DEP 1-arc-second tiles with source dates from 2013-09-11 through 2026-06-10 (1,244 tiles; filename years 2013 through 2026). The mosaic is `the USGS 3DEP 1-arc-second slope mosaic` in EPSG:4269. Each slope pixel uses per-row geodesic spacing on GRS80, not a fixed 30 m pixel. Cell centroids are WGS84. The sampler reprojects those centroids to EPSG:4269 and reads the pixel there. A slope_deg of 0 is flat ground. This edition has no null `slope_deg`, and `slope_in_domain` is true on every row. A null slope would mean the centroid is outside that mosaic or next to a DEM void, not flat terrain, and `slope_in_domain` would be false. Since v1.0.3 (and included in v1.0.5), `whp_mean`, `whp_pixel_count`, `burn_probability_mean`, and `burn_probability_pixel_count` are included from USDA Forest Service Wildfire Risk to Communities, 2nd edition (2024, RDS-2020-0016-2, 30 m).

Holland 1980 parametric sustained wind in knots, copied from the Holland return-period model run, after land friction 0.85, water friction 0.88, the storm-class Holland B table from 1.10 to 2.50, and translational asymmetry 0.65. This release did not refit those knobs. Not an ASCE 7-22 3-second gust. Known-storm residuals of about 19 to 50 kt are documented in the Holland method notes and are not re-validated here. The footprint is the eight coastal states in the Holland return-period model run.

quantity_id: `holland1980_sustained_kt_not_asce_3s_gust`

H3 resolution: 7

## Hurricane, resolution 7

The six `wind_*_sustained_kt` numbers are sustained wind in knots. Null means the wind was withheld, and `wind_withheld_reason` says which case: no hurricane exposure was modelled, the 200 knot model ceiling was withheld, or the return-period winds were not increasing. This file stores no 0 knot wind.

Coverage: eight states only (AL, FL, GA, LA, MS, NC, SC, TX), 296,606 cells. Other states are not rows. About 25% of these cells have null winds by design, for the three reasons above: "no hurricane exposure modelled" (all six winds null, most of the nulls), "return period winds were not increasing" (all six null), and "wind at the 200 knot model ceiling was withheld" (the 500-year wind is null on all of them and a shorter return period on a few). Counts per reason are in COVERAGE.json. "No hurricane exposure modelled" means no storm on record reached tropical-storm wind (34 kt) at that cell in this model, mostly inland and west Texas. It does not mean the cell is safe from hurricanes.

Few-storm cells: 24,109 cells have `n_storms_sampled` 1 and 25,194 have 2. Their return-period winds are fit from one or two storms, and every one of them has a 10-year wind under 34 kt. Short return-period winds under 34 kt in those cells are not meaningful. Dallas `8726cb912ffffff` (n = 1) is 4.8 kt at 10 years and a flat 35.2 kt at 100, 250, and 500 years. For most uses, filter on `n_storms_sampled` >= 3 (175,148 cells). The values are not changed.

Example row, Miami:

| h3_index | n_storms_sampled | wind_100yr_sustained_kt | wind_500yr_sustained_kt | wind_withheld_reason |
|---|---|---|---|---|
| 8744a1128ffffff | 31 | 97.6 | 112.8 | null |

Copied from the Holland return-period model run. Not upsampled.

| Column | Unit |
|---|---|
| `wind_10yr_sustained_kt` … `wind_500yr_sustained_kt` | Return-period sustained wind, knots (10, 20, 50, 100, 250, and 500 years) |
| `wind_withheld_reason` | Plain reason when a sustained wind is null, or null when every sustained wind is published |
| `n_storms_sampled` | Storms in that artifact for which the cell saw tropical-storm wind or greater (`storm_exposure_count`) |
| `state_abbrev` | Postal abbreviation of the source `state` name |

Gust convention: these are Holland 1980 parametric sustained winds in knots after that model's land-friction surface reduction. They are not ASCE 7-22 3-second gusts.

The climate-delta placeholder and the surge proxy are not copied.

Null sustained winds with `n_storms_sampled` 0 mean no hurricane exposure was modelled. This file does not store a 0 knot wind at any sample count. Null with `wind_withheld_reason` "wind at the 200 knot model ceiling was withheld" means that return period was withheld. When the remaining winds are not non-decreasing, every sustained wind is null and `wind_withheld_reason` is "return period winds were not increasing".

Annual probability of a hail report at or above 1 inch and at or above 2 inches, and a 100-year hail diameter in inches, on every CONUS resolution-7 land cell. Reports are NOAA Storm Events hail for 1996–2024 (29 years) and SPC hail reports for 2020–2024, deduplicated on local date, latitude and longitude to 0.01 degree, and size to 0.25 inch. Credibility is c = round(1 − exp(−n/20), 3) from the cell’s report count n. The first blend mixes the cell Poisson probability with a state prior using the unrounded credibility. The second blend mixes that result with 1 − exp(−SPC nearest-node daily rate) using the rounded c, on the 1 inch and 2 inch tiers only. A left-to-right monotonic pass then raises each tier to its right-hand neighbor and does not revisit, so the 1.5 inch state prior, which is not SPC-blended, can be copied into blended_estimate_p_report_ge_1in and can raise that 1-inch column above the SPC probability. blended_estimate_p_report_ge_1in and blended_estimate_p_report_ge_2in are blended estimates, not observed annual rates. A cell with no local reports is therefore not the SPC probability. hail_100yr_in is not the quantile of that probability. A null hail_100yr_in means the size was withheld, not that hail cannot occur. This edition does not record the SPC node spacing. Not an MRMS MESH sample and not a copy of the 17-state file. Alaska, Hawaii, Puerto Rico, and Virgin Islands reports are not rows.

quantity_id: `noaa_spc_catalog_annual_probability_not_mrms`

H3 resolution: 7

## Hail, resolution 7

Wording: the quantity sentence above starts with "Annual probability". It is kept word for word because it is stored in the Parquet footer. The two columns are a blended estimate of how likely a hail report at or above that size is in the cell, from local reports, a state prior, and the SPC climatology. They are not the annual probability that hail hits a location. Values run high in hail country (median 1-inch value 0.79), so rank cells by them rather than reading them as odds.

`blended_estimate_p_report_ge_1in` and `blended_estimate_p_report_ge_2in` are blended estimates of a hail report at or above that size, not observed rates. This file stores no null on those two columns. A stored 0 is an estimate of zero; the 2-inch column has 32 such rows and the 1-inch column has none. Null `hail_100yr_in` means the diameter was withheld (163 rows), and 0 inches is not stored.

Example row, Moore, Oklahoma:

| h3_index | blended_estimate_p_report_ge_1in | blended_estimate_p_report_ge_2in | hail_100yr_in |
|---|---|---|---|
| 8726c18dbffffff | 0.567192 | 0.26243 | 2.04 |

`blended_estimate_p_report_ge_1in` and `blended_estimate_p_report_ge_2in` are blended estimates of a hail report at or above that size somewhere in the cell. They are not observed annual rates and not the chance a building is hit. The monotonic pass can copy the unblended 1.5 inch state prior into the 1-inch column and the 2.75 inch state prior into the 2-inch column. At n = 0 the local report weight is zero, so those columns are not a count of hail reports in the cell. `hail_100yr_in` is a blended diameter in inches. It is not the quantile of the 1-inch probability. On 614 rows the 2-inch estimate is above 0.01 while the diameter is under 2 inches, for example Dallas `8726cb912ffffff` (1.41 in) and Wichita `8726e3c6cffffff` (1.42 in), so a sort by diameter and a sort by the 2-inch estimate do not agree. A null `hail_100yr_in` means the size was withheld, including where the SPC size formula stored 0 because the 1-inch rate was under 0.001, and this edition has no measured 0-inch hail. Null does not mean hail cannot occur. This edition does not record the SPC node spacing: the climatology files are a 45 by 70 Lambert grid with a 25-mile description radius, and neither the code nor the file states a node spacing. Rows are every CONUS resolution-7 land cell in the 48 states plus the District of Columbia. Not an MRMS MESH sample.

| Column | Unit | Meaning |
|---|---|---|
| `blended_estimate_p_report_ge_1in` | blended estimate, 0 to 1 | Blended estimate of a report ≥ 1.00 in. Not an observed rate. The 1.5 inch state prior can raise it. |
| `blended_estimate_p_report_ge_2in` | blended estimate, 0 to 1 | Blended estimate of a report ≥ 2.00 in. Not an observed rate. |
| `hail_100yr_in` | inches | Blended 100-year diameter. Null means withheld, not that hail cannot occur. Not the quantile of the 1-inch probability. A stored 0 is not published. |
| `state_abbrev` | abbreviation | Land-cell state. 48 states plus the District of Columbia. |

Count of distinct SPC tornadoes, 1950–2024, with numeric mag at least 2, whose recorded centerline intersects the CONUS resolution-7 land cell, including a boundary touch. mag is the F-scale through January 2007 and the EF-scale after, treated as the same integer; mag −9 is excluded. Where the catalog has state segments (sg = 2), those segments are the path and the straight summary chord (sg = 1) is not used. Otherwise the single sg = 1 line is used. A missing end (0, 0) counts only in the cell that contains the start. Rate is count/75. centerline_touch_probability is 1 − exp(−rate). That is the chance a historical centerline touches the cell, not the chance a building is hit. years_per_historical_centerline_crossing is 75/count, or null when the count is 0. It is not a design return period. No path width and no path area. This is not the older column ef2_plus_annual_prob, which used every rating, and it is not a start-point radius. Alaska and Hawaii tracks are not rows.

quantity_id: `spc_ef2_segment_centerline_crossing`

H3 resolution: 7

## Tornado, resolution 7

`ef2_plus_paths_crossing_count` is how many distinct EF2+ centerlines touched the cell from 1950 through 2024. 0 means none touched it, and the count itself is never null. `centerline_touch_probability` is 0 when the count is 0. `years_per_historical_centerline_crossing` is null when the count is 0. Null `ef2_plus_path_km` means the length was withheld. A stored 0 on that column is a copied length of 0 km.

Example row, Moore, Oklahoma:

| h3_index | ef2_plus_paths_crossing_count | centerline_touch_probability | years_per_historical_centerline_crossing | ef2_plus_path_km |
|---|---|---|---|---|
| 8726c18dbffffff | 1 | 0.013244838192804309 | 75.0 | 1.7451 |

Years are 1950–2024 (`n_years = 75`). The catalog is `the SPC tornado catalog for 1950-2024`. An end of `(0, 0)`, a missing end, or an end within 1e-4 degrees of the start (about 11 m) is the start point only. No heading is guessed. `sg = -9` is not a track. A tornado id is `(yr, om)` when state segments exist, so two segments that touch the same cell count once. A lone whole-track row is `(yr, om, date, time, slat, slon)`, because `(yr, om)` is not unique for those rows. Cells outside the CONUS land grid are not rows.

`ef2_plus_count` and `ef2_plus_annual_prob` are not published. A zero crossing stores count 0, rate 0, and `centerline_touch_probability` 0, with `years_per_historical_centerline_crossing` null. That probability is a historical centerline touch, not a building hit. The years column is years per historical centerline crossing, not a design return period.

| Column | Unit | Formula |
|---|---|---|
| `ef2_plus_paths_crossing_count` | tornadoes | Distinct ids, 1950–2024, `mag >= 2`, whose centerline intersects the cell. Integer, 0 when none. |
| `ef2_plus_crossing_rate_per_yr` | per year | `count / 75` |
| `centerline_touch_probability` | probability | `1 − exp(−rate)`. Chance a historical centerline touches the cell, not a building hit. 0 when the count is 0. |
| `years_per_historical_centerline_crossing` | years | `75 / count` when count > 0, otherwise null. Not a design return period. Not 9999. |
| `ef2_plus_path_km` | kilometres | Copied length for the 20 path states. Null outside those states, and null when the crossing count is 0 and the copied length is positive. Null is not zero. |
| `state_abbrev` | abbreviation | From the land cell. 48 states plus DC. |

ef2_plus_path_km is the copied centerline kilometres of EF2+ tracks inside the cell for the 20 path states AL, AR, GA, IA, IL, IN, KS, KY, LA, MN, MO, MS, ND, NE, OH, OK, SD, TN, TX, and WI. It stays null outside those states. It is also null when ef2_plus_paths_crossing_count is 0 and the copied length is positive, so a zero-crossing cell does not show a length copied from somewhere else. A null path length is not zero.

That path paragraph is the second half of `coverage_sentence` in the Parquet footer. `quantity_sentence` stays the crossing definition above.

The 20 path states are AL, AR, GA, IA, IL, IN, KS, KY, LA, MN, MO, MS, ND, NE, OH, OK, SD, TN, TX, WI. Outside those states `ef2_plus_path_km` is null. A null path length is not zero.

## Fire stations, resolution 8

One row per fire station or department headquarters listed in the USFA National Fire Department Registry (self-reported, downloaded 2026-12-14) that has a street address, with a latitude and longitude for that address and its resolution-8 H3 cell. Many departments list only a headquarters address. The point is a geocoded address or a mapped federal structure point, not a verified station footprint. geocode is exact for a precise address-level point and approximate for a street-segment, road or area-level point. This is a list of locations. It is not a score, rating, ISO class, response-time or coverage model.

quantity_id: `usfa_registry_station_point_geocoded`

H3 resolution: 8

This layer is a list of places, not a grid. Each row is one fire station or department headquarters and the resolution-8 H3 cell that contains its point. Several rows can share a cell. Unlike the six hazard layers, it also covers Alaska, Hawaii, and Puerto Rico.

Rows are registry addresses that could be placed on the map. 753 registry addresses could not be placed, and a department with no street address is not listed, so a missing station is not evidence that none exists. This edition has 31,892 rows. Hawaii has 9, Puerto Rico 5, and the District of Columbia 2, so those areas are thin. The 753 unplaced addresses are excluded. They are not rows with null coordinates.

Shared points: 467 points hold more than one row (951 rows). These are several departments, or a headquarters and a station, listed at one address. That is an address match, not separate buildings, and the rows are kept. v1.0.1 removed one true duplicate, `fs31290`, which repeated `fs31289` (Fort Monmouth Fire & Emergency Services Station 2), and fixed five names that had stored UTF-8 punctuation as Latin-1 (`fs00457`, `fs13903`, `fs21233`, `fs23728`, `fs31247`). Absent is not zero. There is no score, rating, ISO class, response time, or coverage area in this layer.

| Column | Type | Meaning |
|---|---|---|
| `id` | text | Row id such as `fs00001`. Stable across v1.0.0, v1.0.1, and v1.0.2. The numbers have gaps. It is not a registry id. |
| `name` | text | Station name from the registry. When the registry gives none, the department name. |
| `department` | text | Fire department name from the registry. |
| `fdid` | text | The state-assigned department id. The same id can exist in two states, so use it with `state`. An empty string, not null, on 173 rows. |
| `staffing` | text | `Career`, `Volunteer`, or `Combination`, from the department type. `Combination` covers mostly career and mostly volunteer. |
| `site` | text | `station` for a listed station. `headquarters` for a department headquarters that no listed station shares an address with. |
| `city` | text | City from the registry. |
| `state`, `state_abbrev` | text | Two-letter state, DC, or PR. Both columns are the same value. |
| `zip` | text | Five-digit ZIP from the registry. |
| `geocode` | text | `exact` is a precise address-level point. `approximate` is a point interpolated along a street segment, a road or area center, or an inexact address match. |
| `lat`, `lon` | degrees | WGS84 point, six decimal places. Never null. |
| `h3_index`, `h3_int` | text, uint64 | The resolution-8 cell of the point, as a string and as an integer. |
| `h3_index_res7` | text | The resolution-7 parent, for joining the resolution-7 layers. |
| `source_vintage` | text | The registry download date and the federal sources of the coordinates. Same on every row. |
| `model_version` | text | `open_v1_usfa_registry_census_geocode`. Same on every row. |
| `resolution` | integer | 8 on every row. |
| `quantity_id` | text | The layer token above. |

Null columns: city (1). The registry is self-reported. Many departments list only a headquarters address. A point is a geocoded address, not a verified station footprint. Some coordinates were completed with supplemental commercial geocoding, as stated in NOTICE. The files do not label which rows.

## Omitted on purpose

Atlas 14 is omitted. The previous flood product sampled it onto a handful of regional values, under the 100-distinct-value bar. HAND, NLCD, NHDPlus, MRMS, SLOSH, FSim, crime, and the composite max are not in this pack.
