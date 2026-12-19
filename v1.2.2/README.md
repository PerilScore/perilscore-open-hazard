# PerilScore open-hazard v1.2.2 — expansion edition

Publisher: PerilScore.com. License: CC BY 4.0 for the PerilScore compilation, with the upstream notices in `base-v1.0.6/NOTICE` and `base-v1.0.6/SOURCE_NOTICES.json`.

This edition adds measurements beside open-hazard v1.0.6. It does not replace v1.0.0 through v1.0.6 or the shoreline-tidal v1.0.0 companion. `base-v1.0.6/` is a copy of the v1.0.6 release in which only the hurricane layer `layers/h3_hurricane_open_v1_level7.parquet` is replaced by the open-hazard v1.0.7 hurricane file (see "v1.2.2 hurricane probability change" below); every other file in `base-v1.0.6/` is byte-identical to v1.0.6. `shoreline-tidal-v1.0.0/` holds the shoreline-tidal v1.0.0 Parquet sources the query tool reads (GeoPackage copies stay at the original shoreline-tidal location).

Everything here is a physical measurement with units, source, and vintage. There is no score, no insurance eligibility rule, and no underwriting threshold. The 50 kt and 65 kt wind cuts, the hail size cuts, and the freeze thresholds are named measurement cuts.

## Layout

| Path | Contents |
|---|---|
| `expansion/` | New expansion products (built as v1.2.0, carried unchanged into v1.2.1) and their gate JSON files |
| `base-v1.0.6/` | v1.0.6 layers, dictionary, notices; hurricane layer replaced by the v1.0.7 hurricane file |
| `shoreline-tidal-v1.0.0/` | NOAA CUSP ocean shoreline and USGS NHD tidal water sources for distance queries |
| `tools/expansion_query.py` | Point and building-footprint query tool |
| `examples/` | Documented example queries and their saved results |
| `pipeline/` | Expansion pipeline source used to build and query these products, with only the shared utilities it imports (`pipeline/shared/h3_compat.py`, `pipeline/shared/local_data.py`) |
| `DATA_DICTIONARY.md` | Column definitions for the expansion products |
| `GAPS.md` | What credible open data cannot support in this edition |
| `HURRICANE_NOTES.md` | Hurricane coverage, reproducibility, and uncertainty notes |
| `validation/` | Independent audit of the staged products |
| `SHA256SUMS` | Checksums of every file in this directory |

## New products

| Track | Product | Grid |
|---|---|---|
| 1 Inland thunderstorm wind | `expansion/wind/thunderstorm_wind/radius_{10,15,25,50}mi/{cells,annual}.parquet`, raw extract `expansion/wind/wind_events_raw.parquet` | CONUS H3 res 7, 1,466,386 cells |
| 1 Non-convective and marine evaluation | `expansion/wind/{high_wind,strong_wind}/radius_*`, `expansion/wind/marine_*` | same |
| 1 Non-convective wind located by NWS forecast zone | `expansion/wind/zone_located_nonconvective/` | same |
| 2 Coastal and tidal water distance | Query tool plus `expansion/shoreline/{EXCLUSION,VALIDATION}.json` | point or footprint query |
| 3 Storm surge | `expansion/surge/slosh_hightide_centroid.parquet`, `expansion/surge/fema_nfhl_centroid_res7.parquet` | CONUS H3 res 7 centroid |
| 4 Freeze | `expansion/freeze/{stations,cells}.parquet` | GHCN-Daily stations; cells with a station |
| 5 Hail | `expansion/hail/{cells,reports_deduped}.parquet` | CONUS H3 res 7 |
| 5 Tornado | `expansion/tornado/ef2plus_within_10mi.parquet` | CONUS H3 res 7 |
| 5 Wildfire | `expansion/wildfire/neighborhood.parquet` | CONUS H3 res 7 |
| 5 Hurricane | `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet` (v1.0.7 hurricane file) and `expansion/hurricane/COVERAGE_INVENTORY.json` | 21 jurisdictions, H3 res 7 |
| 5 Flood | `expansion/flood/POINT_VERSUS_HEX.json` plus the query tool | point versus hex |

### Track 1 — thunderstorm wind

Source: NOAA NCEI Storm Events details, 1996–2024, https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/. Baseline 2005–2024 (20 years). For each land cell the product counts distinct local event days per year within the radius of the cell centroid, separately at ≥50 kt and ≥65 kt, with raw event counts, measured (MG) versus estimated (EG) observation counts and shares, years with a located event, maximum magnitude, and the annual history. `MAGNITUDE_TYPE` values other than MG and EG stay `OTHER`; blank stays null.

Most inland High Wind and Strong Wind reports are NWS zone reports with no begin coordinate: in 2005–2024, 65,782 of 65,808 High Wind rows and 21,172 of 21,178 Strong Wind rows have no coordinate. The point-radius `high_wind` and `strong_wind` directories therefore rest on 18 and 3 located reports. `zone_located_nonconvective/` places each zone report on its NWS public forecast zone polygon (NWS `z_16ap26`, fallback `z_18mr25`) and counts it when the cell centroid is within the radius of the zone polygon. 81.24% of High Wind and 92.37% of Strong Wind zone reports match a current zone id; retired or renumbered zone ids are listed in `zone_report_placement.parquet` and are not placed. Zone distance is planar in EPSG:5070. Treat these as an evaluation of non-convective wind, separate from the thunderstorm-wind baseline.

### Track 2 — coastal and tidal water distance

The expansion plan defines Track 2 as a query result, not a national H3 dump. `tools/expansion_query.py` answers point and building-footprint queries with separate distances to the open ocean (NOAA CUSP) and to connected tidal waterways (USGS NHD bays, estuaries, tidal rivers, intracoastal canals), plus foreshore and all tidal water. Each layer returns the nearest coordinate, feature id, feature class, connectivity basis, and CUSP horizontal accuracy where available. Footprint queries measure from the footprint edge and also return the centroid distance. The eight Lake Erie foreshore polygons in northwest Pennsylvania are excluded from queries; the published shoreline-tidal v1.0.0 bytes are unchanged. No national centroid-distance table ships in this edition: the exact local azimuthal equidistant query takes seconds per inland point, so a national table is left for a later edition.

```
python tools/expansion_query.py point --lat 47.6062 --lon -122.3321 --layers shoreline
python tools/expansion_query.py footprint --geojson examples/baltimore_footprint.geojson
python tools/expansion_query.py examples
```

Exact FEMA point intersections need FEMA NFHL state GeoPackages, which are not redistributed here. Pass `--nfhl-dir` to a directory of `nfhl_XX.gpkg` files. Without it, the tool still returns the resolution-7 centroid NFHL result and the published hex fraction.

### Track 3 — storm surge and coastal flood

`slosh_hightide_centroid.parquet` samples NOAA NHC National Storm Surge Risk Maps Version 4 high-tide SLOSH MOM inundation for categories 1–5 at each land-cell centroid. NHC describes these maps as a community-scale screen, not a parcel or grid-cell determination.

`fema_nfhl_centroid_res7.parquet` records the FEMA NFHL polygon that contains each land-cell centroid: `fld_zone`, `zone_subty`, `sfha_tf`, `static_bfe_ft`, `depth_ft`, coastal high-hazard class (`VE`, `coastal_ae`, `other`), and a `zone_v_flag`. A centroid with no polygon is null with reason `no_nfhl_polygon_at_centroid`, which is not zone X. LiMWA, vertical datum, and vertical uncertainty are not in the local NFHL extract and stay null with reason `not_in_local_nfhl_extract`.

### Track 4 — freeze

GHCN-Daily 1991–2020 station climatology: mean freezing days per eligible year (daily minimum ≤ 0 °C), extreme minimum and the empirical 1st percentile, longest consecutive runs with minimum or maximum ≤ 0 °C, and counts of hard-freeze runs of at least 3 days at or below 20 °F, 24 °F, and 28 °F. No return period is fitted. Cells without a station are absent, not zero. Alaska, Hawaii, and Puerto Rico stations are kept in the station table.

## Source notices

NOAA CUSP: Credit NOAA National Geodetic Survey, Continually Updated Shoreline Product. Data set is not for use in litigation. NOAA makes no warranty, expressed or implied. Not for navigational purposes; provided "as is".

USGS NHD: Credit U.S. Geological Survey, National Hydrography Dataset (high resolution).

FEMA NFHL results are not a flood-zone determination and must not be used to rate flood insurance or enforce the mandatory purchase requirement.

NWS public forecast zones: NOAA National Weather Service, https://www.weather.gov/gis/PublicZones.

## v1.2.1 packaging change

v1.2.1 is published beside v1.2.0. It carries the same physical measurement layers as v1.2.0, byte for byte. The only change is in `pipeline/shared/`: v1.2.0 included internal scoring, underwriting, model, and web-UI files that the open-hazard pipeline and query tool never import. v1.2.1 removes them and keeps only `h3_compat.py`, `local_data.py`, and a minimal `__init__.py`. The `model_version` values stored in the data (`open_hazard_expansion_v1.2.0`) identify the build that produced the layers and are unchanged. v1.2.0 remains available as published.

## v1.2.2 hurricane probability change

v1.2.2 is published beside v1.2.1 and v1.2.0. It carries the cleaned v1.2.1 packaging unchanged, with one data change: `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet` is replaced by the hurricane file published in open-hazard v1.0.7 (R2 `open-hazard/v1.0.7`), sha256 `c7fe3bdea179a9df7bceaff39e8334767e8b37e933b7037d3188abca19256dd9` (20,491,031 bytes, 389,725 rows). The v1.2.1 copy of that file had sha256 `5df7ed2abb8bb5ba4bbc24894ddfa0c0f8884fab14cf75da01d3bf7617662bd6`.

In the replaced file, the six annual exceedance probabilities `p_ts_annual`, `p_cat1_annual`, `p_cat2_annual`, `p_cat3_annual`, `p_cat4_annual`, and `p_cat5_annual` are exact modeled Poisson-GPD annual exceedance probabilities from the same hierarchical pooled GPD fit that produces the 10-500 year return-period wind curves, so the probabilities and the return-period winds are consistent: where the T-year return-period sustained wind reaches a category threshold, the annual probability of that category is at least 1/T. In v1.0.6 and in v1.2.0/v1.2.1 these columns were empirical 76-year frequencies (historical storm count divided by 76 years, through a Poisson rate), which read 0% for rare categories at many cells, for example Miami cell `8744a112bffffff` Cat 5 `0.0` before and `0.00251` (0.25%) now. The historical threshold storm counts `n_storms_ts` through `n_storms_cat5` remain historical counts. Every other column, the schema, the row set, the null pattern, `model_version` (`hurricane_open_v2.0`), and the Parquet footer metadata are unchanged. Because full float precision is kept, some exposed cells carry very small positive tail probabilities instead of a rounded 0.

Matching metadata updated for the new file: `base-v1.0.6/SHA256SUMS`, the hurricane `sha256` and `bytes` in `base-v1.0.6/RELEASE_MANIFEST.json`, the hurricane probability description and Miami example in `base-v1.0.6/DATA_DICTIONARY.md`, `HURRICANE_NOTES.md`, and `SHA256SUMS`. `expansion/hurricane/COVERAGE_INVENTORY.json` is unchanged: it records coverage, null winds, and withheld reasons, which are identical in the new file, and its recorded sha256 is that of the v1.0.6 file it inventoried. `validation/INDEPENDENT_AUDIT.json` is the v1.2.1 audit with the edition label updated; its `base_v106_identical` check describes v1.2.1. v1.2.1 and v1.2.0 remain available as published.
