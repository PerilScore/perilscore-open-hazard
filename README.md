# Open hazard measurements

Edition v1.0.1. Physical hazard measurements on H3 cells for earthquake, flood, wildfire, hurricane wind, hail, and tornado. Not a score, not a rating, and not a loss estimate. A companion list of U.S. fire stations (USFA National Fire Department Registry, geocoded, with H3 cells) is also in the data bundle.

The Parquet layers are not in this repository.

- Source repository: https://github.com/PerilScore/perilscore-open-hazard
- Dataset: https://huggingface.co/datasets/PerilScore/open-hazard
- Full pack: https://huggingface.co/datasets/PerilScore/open-hazard/resolve/main/open-hazard-v1.0.1.zip
- Homepage: https://perilscore.com/data/

## Check a downloaded bundle

`tools/verify_bundle.py` checks a directory that already contains `RELEASE_MANIFEST.json`, `SHA256SUMS`, `layers/*.parquet`, and the `fire_stations/` folder. Point it at a downloaded copy of the data bundle. This text tree has no Parquet files, so the verifier is not pointed at this directory.

```bash
python3 tools/verify_bundle.py /path/to/open-hazard-v1.0.1
```

## Look up one cell

```bash
python3 tools/lookup.py --latitude 25.76 --longitude -80.19 \
  --parquet /path/to/layers/h3_hurricane_open_v1_level7.parquet
```

An https URL is accepted in place of a local file. The script uses the h3 library and pyarrow.

## Browser

Open `browser/index.html` from a local web server. The page reads
`https://huggingface.co/datasets/PerilScore/open-hazard/resolve/main/layers/` and can use a local Parquet file instead.
A `file://` open shows a visible message when the CDN modules cannot load.

## License

Released under CC BY 4.0. See LICENSE, NOTICE, and CITATION.cff. This bundle does not relicense the upstream works. There is no warranty.
