# Changelog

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
