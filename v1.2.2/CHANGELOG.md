# Changelog

## open-hazard-v1.2.2 (expansion edition, hurricane probability fix)

- Replaces `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet` with the open-hazard v1.0.7 hurricane file, sha256 `c7fe3bdea179a9df7bceaff39e8334767e8b37e933b7037d3188abca19256dd9` (was `5df7ed2abb8bb5ba4bbc24894ddfa0c0f8884fab14cf75da01d3bf7617662bd6`).
- `p_ts_annual`, `p_cat1_annual` ... `p_cat5_annual` change from empirical 76-year annual probabilities to exact modeled Poisson-GPD annual exceedance probabilities consistent with the 10-500 yr return-period wind curves, matching R2 `open-hazard/v1.0.7`. `n_storms_ts` ... `n_storms_cat5` remain historical counts. All other columns are unchanged.
- Updates the matching hurricane metadata: `base-v1.0.6/SHA256SUMS`, `base-v1.0.6/RELEASE_MANIFEST.json` (hurricane sha256 and bytes), `base-v1.0.6/DATA_DICTIONARY.md` (probability description and Miami example), `HURRICANE_NOTES.md`, README, and `SHA256SUMS`.
- Carries everything else from v1.2.1 byte for byte, including the cleaned `pipeline/shared/` without internal scoring or underwriting files.
- Edition labels in the README, dictionary, notes, query tool output, and examples read v1.2.2.
- v1.2.0 and v1.2.1 stay published beside v1.2.2 and are unchanged.

## open-hazard-v1.2.1 (expansion edition, cleaned packaging)

- Removes internal scoring and underwriting files from `pipeline/shared/`: `underwriting_v4.py`, `SCORING_STANDARDS.md`, `v4_native_models.py`, `v4_output_schema.py`, `v5_output_schema.py`, `output_schema.py`, `credibility.py`, `return_periods.py`, `physics_utils.py`, `data_registry.py`, `h3_utils.py`, and the web-UI files `server.py`, `index.html`, `test.html`, `logo-icon-blue.png`. Also removes the unused `open_hazard_schema.py` compatibility shim, which imports an `open_hazard.layers` package that is not part of this release.
- `pipeline/shared/` now holds only `h3_compat.py`, `local_data.py`, and a minimal `__init__.py`. These are the only shared modules the expansion pipeline and `tools/expansion_query.py` import.
- Carries physical measurement layers identical to v1.2.0: `expansion/`, `base-v1.0.6/`, and `shoreline-tidal-v1.0.0/` are byte-for-byte the same. The `model_version` values stored in the data stay `open_hazard_expansion_v1.2.0`, the build that produced them.
- Edition labels in the README, dictionary, notes, query tool output, and examples read v1.2.1.
- v1.2.0 stays published beside v1.2.1 and is unchanged.

## open-hazard-v1.2.0 (expansion edition)

Adds, beside the unchanged v1.0.6 layers:

- Inland thunderstorm wind: distinct event days per year within 10, 15, 25, and 50 miles at >=50 kt and >=65 kt, 2005-2024, with measured versus estimated counts, annual history, and raw event extract.
- Non-convective High Wind and Strong Wind, and marine wind families, evaluated separately. Zone-located non-convective evaluation using NWS public forecast zones.
- Coastal and tidal water distance query tool for points and building footprints, with the eight Lake Erie foreshore polygons excluded from queries.
- NOAA NHC SLOSH MOM v4 high-tide centroid screen, categories 1-5.
- FEMA NFHL polygon at each resolution-7 centroid, including coastal high-hazard class and static base flood elevation.
- GHCN-Daily freeze climatology, 1991-2020.
- Hail raw counts, credibility weights, and state priors; tornado EF2+ tracks within 10 miles; wildfire neighborhood burnable fuel share and maximum burnable slope; hurricane coverage inventory; flood point-versus-hex comparison.
- Documentation: data dictionary, gaps, hurricane notes, independent audit.

Earlier editions v1.0.0 through v1.0.6 and shoreline-tidal v1.0.0 are unchanged.
