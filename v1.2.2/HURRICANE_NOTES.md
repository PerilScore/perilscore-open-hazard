# Hurricane notes for open-hazard v1.2.2

The hurricane layer is `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet`, sha256 `c7fe3bdea179a9df7bceaff39e8334767e8b37e933b7037d3188abca19256dd9`, model `hurricane_open_v2.0`. It is the hurricane file published in open-hazard v1.0.7 and replaces the v1.0.6 file (sha256 `5df7ed2abb8bb5ba4bbc24894ddfa0c0f8884fab14cf75da01d3bf7617662bd6`) that v1.2.0 and v1.2.1 carried.

## Annual exceedance probabilities

`p_ts_annual`, `p_cat1_annual`, `p_cat2_annual`, `p_cat3_annual`, `p_cat4_annual`, and `p_cat5_annual` are exact modeled Poisson-GPD annual exceedance probabilities from the same hierarchical pooled GPD fit as the 10-500 yr return-period wind curves, consistent with those curves: where the T-year return-period sustained wind reaches a category threshold, the annual probability of that category is at least 1/T. The v1.0.6 file stored empirical 76-year annual probabilities (historical threshold storm counts over 76 years through a Poisson rate), which were 0 for rare categories at many cells. Example, Miami cell `8744a112bffffff`: `p_cat5_annual` 0.0 in v1.0.6, 0.00251 (0.25%) here. `n_storms_ts` through `n_storms_cat5` remain historical 1950-2025 storm counts. No wind, return-period, peak, or count column changed, and the schema and null pattern are the same.

## Coverage

389,725 H3 resolution-7 cells in 21 jurisdictions: AL, CT, DC, DE, FL, GA, HI, LA, MA, MD, ME, MS, NC, NH, NJ, NY, PR, RI, SC, TX, VA. Pacific states outside Hawaii are absent. State-level counts of null winds and withheld reasons are in `expansion/hurricane/COVERAGE_INVENTORY.json`.

## Reproducibility

Source vintage recorded on the file: NOAA NHC HURDAT2 North Atlantic and East/Central North Pacific, 1950–2025 (76 years); NOAA IBTrACS v04r01 radius of maximum wind, 1980–2025; NOAA CUSP `ocean_shoreline.parquet`; USGS NHD `tidal_water.parquet`. The wind field is Willoughby, Darling and Rahn (2006). The v1.0.6 changelog records the Pacific dateline fix in the track interpolation. Rebuilding requires the hurricane pipeline and its source files on the build machine; the release carries the output and its checksum, not the raw tracks.

## Uncertainty

The file carries `rp_fit_method`, `rp_confidence`, `rp_shrinkage_weight`, and `rp_quality_flag`.

| Field | Counts |
|---|---|
| `rp_fit_method` | pooled_gpd 206,344; sparse_shrunk_gpd 99,508; unexposed 83,873 |
| `rp_confidence` | high 133,286; medium 73,058; low 99,508; none 83,873 |
| `rp_quality_flag` | ok 173,755; sparse_sample_pooled\|sub_ts_at_short_rp 99,474; no_historical_ts_exposure 83,873; sub_ts_at_short_rp 32,589; sparse_sample_pooled 34 |

`rp_shrinkage_weight` ranges from 0 to 0.946 (median 0.5). Cells marked sparse or low confidence are fit from few storms and are pooled toward a regional fit. Null winds are withheld with `wind_withheld_reason`; a null is not zero wind. No independent historical validation against observed station winds is included in this edition.
