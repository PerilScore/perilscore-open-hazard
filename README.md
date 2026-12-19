# Open hazard measurements

Edition v1.0.6, plus the companion Ocean Shoreline & Tidal Water v1.0.0 dataset. Physical hazard measurements on H3 cells for earthquake, flood, wildfire, hurricane wind, hail, and tornado. Not a score, not a rating, and not a loss estimate. A companion list of U.S. fire stations (USFA National Fire Department Registry, geocoded, with H3 cells) is also in the data bundle.

The Parquet, GeoParquet, and GeoPackage data files are not in this repository.

- Source repository: https://github.com/PerilScore/perilscore-open-hazard
- Dataset: https://huggingface.co/datasets/PerilScore/open-hazard
- Full pack (v1.0.6): https://huggingface.co/datasets/PerilScore/open-hazard/resolve/main/open-hazard-v1.0.6.zip (1,272,879,180 bytes, sha256 `90974dbf2a43e2ebd5241224ceea893120759b3d5c7a2ebbcc81ef684971f76a`; checksum file `open-hazard-v1.0.6.zip.sha256`)
- Earlier full packs (`open-hazard-v1.0.0.zip` through `open-hazard-v1.0.5.zip`) stay available.
- Homepage: https://perilscore.com/data/

## Expansion edition v1.2.2

open-hazard v1.2.2 is published beside v1.2.1 and carries the cleaned v1.2.1 packaging. Its one data change: the hurricane layer `base-v1.0.6/layers/h3_hurricane_open_v1_level7.parquet` is replaced by the open-hazard v1.0.7 hurricane file (sha256 `c7fe3bdea179a9df7bceaff39e8334767e8b37e933b7037d3188abca19256dd9`), in which `p_ts_annual` through `p_cat5_annual` are exact modeled Poisson-GPD annual exceedance probabilities consistent with the 10-500 yr return-period wind curves instead of empirical 76-year annual probabilities. `n_storms_*` remain historical counts. Docs, the query tool, examples, and checksums are in [`v1.2.2/`](v1.2.2/README.md). The data files are on Hugging Face under [`v1.2.2/`](https://huggingface.co/datasets/PerilScore/open-hazard/tree/main/v1.2.2); the full pack is `v1.2.2/open-hazard-v1.2.2.zip` (5,154,953,883 bytes, sha256 `6e0ebd6010b03ebdcfe49ed4eebe8be7d8f6eeeaf11af8187d6ace4333e5e497`). v1.2.1 and v1.2.0 stay available and are unchanged.

## Expansion edition v1.2.1

open-hazard v1.2.1 adds thunderstorm wind, non-convective wind, coastal and tidal water distance queries, storm surge and FEMA coastal flood centroid measurements, freeze climatology, and transparency additions for hail, tornado, wildfire, hurricane, and flood. It sits beside v1.0.6 and does not replace it. v1.2.1 carries the same physical measurement layers as v1.2.0 and ships only the shared pipeline utilities those products use, without internal scoring or underwriting files. Docs, the query tool, examples, and checksums are in [`v1.2.1/`](v1.2.1/README.md). The data files are on Hugging Face under [`v1.2.1/`](https://huggingface.co/datasets/PerilScore/open-hazard/tree/main/v1.2.1).

## What is new in v1.0.6

- Hurricane v2 (`layers/h3_hurricane_open_v1_level7.parquet`, filename retained for consumer compatibility, `model_version = hurricane_open_v2.0`): upgraded from Holland 1980 knots-only v1 (8 states, 301,209 cells) to a calibrated Willoughby, Darling & Rahn (2006) dual-exponential wind field over the 76-year 1950-2025 HURDAT2 record (North Atlantic + East/Central North Pacific) with 15-minute track steps, NOAA IBTrACS RMW, continuous NOAA CUSP coastal internal boundary layer friction, and land-mask-aware Kaplan-DeMaria inland decay.
- Expanded Hurricane coverage to **21 jurisdictions** (19 Gulf + Atlantic states/DC + Puerto Rico + Hawaii, **389,725** H3 res-7 cells, preserving all v1.0.5 coastal-gap-fixed shoreline cells), with primary **mph** (1-min sustained + WMO TD-1555 3-second gusts) alongside **knots**, hierarchical Empirical-Bayes pooled L-moments GPD return periods (10-500 yr, 0 monotonicity violations, 0 ceiling nulls), six annual exceedance probabilities (`p_ts_annual`, `p_cat1_annual`-`p_cat5_annual`), historical threshold storm counts, peak historical winds, and peak storm attribution (`peak_storm_name`, `peak_storm_year`, `peak_storm_id`).
- Documentation & browser: fixed `DATA_DICTIONARY.md` so the four USFS wildfire columns appear under Wildfire (not Earthquake), documented all Hurricane v2 columns, and updated `browser/index.html` to Edition v1.0.6 with mph/gust labels and percentage formatting for all six hurricane annual exceedance probabilities.

## What is new in v1.0.5

- Wildfire (v1.0.3 to v1.0.5): four columns from USDA Forest Service Wildfire Risk to Communities, 2nd edition, 2024 (RDS-2020-0016-2): `whp_mean`, `whp_pixel_count`, `burn_probability_mean` (annual burn probability), and `burn_probability_pixel_count`, alongside the LANDFIRE LF2024 FBFM40 fuel model and USGS 3DEP slope.
- Coastal and boundary coverage (v1.0.5): H3 cells whose polygons intersect U.S. Census land (`census_cb_2021_largest_overlap`) were added to all six hazard layers, filling shoreline and island gaps along CONUS coasts. Rows: earthquake 10,296,106 (+31,432), flood 10,296,115 (+31,413), wildfire 10,296,115 (+31,413), hail 1,476,350 (+9,964), tornado 1,476,350 (+9,964), hurricane 301,209 (+4,603).
- Companion dataset: Ocean Shoreline & Tidal Water v1.0.0 (see below).

See CHANGELOG.md for details and DATA_DICTIONARY.md for column meanings.

## Check a downloaded bundle

`tools/verify_bundle.py` checks a directory that already contains `RELEASE_MANIFEST.json`, `SHA256SUMS`, `layers/*.parquet`, and the `fire_stations/` folder. Point it at a downloaded copy of the data bundle. This text tree has no Parquet files, so the verifier is not pointed at this directory.

```bash
python3 tools/verify_bundle.py /path/to/open-hazard-v1.0.5
```

## Look up one cell

```bash
python3 tools/lookup.py --latitude 25.76 --longitude -80.19 \
  --parquet /path/to/layers/h3_hurricane_open_v1_level7.parquet
```

An https URL is accepted in place of a local file. The script uses the h3 library and pyarrow. It prints the stored values as they are; probability and share columns are stored as fractions from 0 to 1.

## Browser

Open `browser/index.html` from a local web server. The page reads
`https://huggingface.co/datasets/PerilScore/open-hazard/resolve/main/layers/` (edition v1.0.5) and can use a local Parquet file instead.
A `file://` open shows a visible message when the CDN modules cannot load.

The browser shows probability and share columns as percentages (%): wildfire `burn_probability_mean`, hail `blended_estimate_p_report_ge_1in` and `blended_estimate_p_report_ge_2in`, tornado `centerline_touch_probability`, and flood `sfha_fraction`. Hover a percentage to see the stored fraction.

## Ocean Shoreline & Tidal Water (companion dataset v1.0.0)

Reference layers for measuring how far a point is from the open ocean and from tidal water. They are separate from the open-hazard H3 layers and do not change any open-hazard release.

- Hugging Face: https://huggingface.co/datasets/PerilScore/open-hazard/tree/main/shoreline-tidal/v1.0.0
- R2 mirror: https://tiles.perilscore.com/open-hazard/shoreline-tidal/v1.0.0/ (append a file name, for example `https://tiles.perilscore.com/open-hazard/shoreline-tidal/v1.0.0/ocean_shoreline.parquet`)

| File | What it is | Features |
|---|---|---|
| `ocean_shoreline.parquet` / `ocean_shoreline.gpkg` | NOAA CUSP shoreline segments classed as open-ocean coast. Use this for distance to the ocean. | 323,670 line segments |
| `coastal_shoreline_classified.parquet` / `coastal_shoreline_classified.gpkg` | All NOAA CUSP shoreline segments, each tagged with `shore_class` (`open_ocean`, `bay_estuary`, `tidal_river_lake_other`, `unmatched_other`). | 1,273,198 line segments |
| `tidal_water.parquet` / `tidal_water.gpkg` | USGS NHD high-resolution tidal water polygons and tidal creek and canal centerlines. Ocean polygons are included with `tidal_class = ocean`, so a pin on the beach is 0 miles from tidal water; filter out `tidal_class = ocean` for inland tidal water only. | 327,323 features |
| `README.md` | Full methodology, sources, licenses, and validation distances | |
| `SHA256SUMS` | SHA-256 checksums for the files in this folder | |
| `STATS.json` | Feature counts by class and state | |
| `validation.csv` | Sample-point distances in miles | |

GeoParquet files are GeoParquet 1.1. Geometry is in EPSG:4326.

Coverage: CONUS coasts (Atlantic, Gulf, Pacific), Alaska, Hawaii, Puerto Rico, US Virgin Islands, Guam, American Samoa, Northern Mariana Islands, and some US minor outlying islands. The Great Lakes are excluded.

Source credits and notices:

- NOAA CUSP. Credit: NOAA National Geodetic Survey, Continually Updated Shoreline Product (CUSP). Use Constraints (NOAA InPort record 60812): Data set is not for use in litigation. While efforts have been made to ensure that these data are accurate and reliable within the state of the art, NOAA cannot assume liability for any damages, or misrepresentations, caused by any inaccuracies in the data, or as a result of the data to be used on a particular system. NOAA makes no warranty, expressed or implied. Not for navigational purposes; provided "as is".
- USGS NHD. Credit: U.S. Geological Survey, National Hydrography Dataset (high resolution). Public domain U.S. federal government work.

## License

Released under CC BY 4.0. See LICENSE, NOTICE, and CITATION.cff. This bundle does not relicense the upstream works. There is no warranty.
