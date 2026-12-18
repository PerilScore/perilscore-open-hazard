# Open hazard measurements

Edition v1.0.5, plus the companion Ocean Shoreline & Tidal Water v1.0.0 dataset. Physical hazard measurements on H3 cells for earthquake, flood, wildfire, hurricane wind, hail, and tornado. Not a score, not a rating, and not a loss estimate. A companion list of U.S. fire stations (USFA National Fire Department Registry, geocoded, with H3 cells) is also in the data bundle.

The Parquet, GeoParquet, and GeoPackage data files are not in this repository.

- Source repository: https://github.com/PerilScore/perilscore-open-hazard
- Dataset: https://huggingface.co/datasets/PerilScore/open-hazard
- Full pack (v1.0.5): https://huggingface.co/datasets/PerilScore/open-hazard/resolve/main/open-hazard-v1.0.5.zip (1,265,755,329 bytes, sha256 `40e53d7fbcdd5d75af42abfbd32358a9c513087b816db1fc57df21b7bd2f9388`; checksum file `open-hazard-v1.0.5.zip.sha256`)
- Earlier full packs (`open-hazard-v1.0.0.zip`, `open-hazard-v1.0.1.zip`, `open-hazard-v1.0.2.zip`) stay available.
- Homepage: https://perilscore.com/data/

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
