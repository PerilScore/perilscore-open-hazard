# Hurricane notes for open-hazard v1.2.0

The hurricane layer is the published v1.0.6 file `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet`, sha256 `5df7ed2abb8bb5ba4bbc24894ddfa0c0f8884fab14cf75da01d3bf7617662bd6`, model `hurricane_open_v2.0`. This edition adds no wind values.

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
