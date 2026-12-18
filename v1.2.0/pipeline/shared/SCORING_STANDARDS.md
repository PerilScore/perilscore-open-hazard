# Scoring Standards - Cross-Peril Consistency Guide

This document defines the common standards all peril scores should follow to ensure a consistent experience when displayed together in the unified product.

## Score Scale (Dual 0-10 / 0-100)

All perils expose **both scales** (enforced by `shared/output_schema.py`):
- **score (0-100)**: Primary product / UI / percentile-based display score.
- **{peril}_score (0-10)** or `score_0_10`: Legacy/actuarial scale preserved for backward compatibility and rating engines.

Use `from shared.output_schema import dual_scale_scores, enforce_schema` to guarantee both are present + bands + metadata.

Scores are relative within each peril.

## Risk Bands

**v2 default: quantile-based bands** (`shared.output_schema.quantile_bands`).
Each peril gets approximately the same proportional cohort in each band,
computed from the non-zero score distribution within its coverage region:

| Band | Quantile cohort | Display Color | Description |
|------|-----------------|---------------|-------------|
| Very Low | bottom 20% (or score == 0) | Green (#22c55e) | Minimal risk |
| Low | 20-50 percentile | Yellow-Green (#84cc16) | Below average risk |
| Moderate | 50-80 percentile | Yellow (#eab308) | Average risk |
| High | 80-95 percentile | Orange (#f97316) | Above average risk |
| Very High | top 5% | Red (#ef4444) | Severe risk |

This replaces the legacy absolute-threshold cuts (0-20-40-60-80-100). The
absolute score column is preserved unchanged; only the `band` is now
relative. Underwriters reading multi-peril reports interpret bands as
*within-peril tiers* rather than cross-peril absolute risk levels.

### Legacy absolute bands

The legacy `shared.output_schema.band_for_score(score)` function still
returns absolute bands (0-20-40-...-100) and is kept for backward
compatibility. To re-enable absolute bands, call
`dual_scale_scores(df, use_quantile_bands=False)`.

## Normalization Approach

Each peril should normalize scores using a consistent methodology:

1. **Calculate raw risk metric** - Sum/combine relevant factors
2. **Output `<peril>_score` (0-10) on its native actuarial scale**
3. **`score` (0-100) is `<peril>_score × 10` clipped**
4. **`band` is recomputed from `score` via `quantile_bands` in v2 ship**

Per-peril coverage is intentionally non-uniform (hurricane = 8 coastal
states; wildfire = 12 western states; tornado = 20 alley + dixie states;
earthquake = 16 seismic states; hail = 17 Hail Belt states; flood + crime =
CONUS-wide). Bands are computed relative to each peril's coverage area, so
"Very High" in hurricane has the same cohort meaning as "Very High" in
wildfire — both are the top 5% of the peril's scored cells.

## Required Output Fields

Every peril's output parquet **must** pass `shared/output_schema.validate_output_schema()` (and preferably `enforce_schema()`).

Canonical required columns (see shared/output_schema.py:REQUIRED_COLUMNS):
- h3_cell, h3_id, resolution, state, county
- score (0-100), band
- version, model_version, last_updated
- **data_sources** (string) — top-level provenance summary; populated by `ship_v2_parquets.DATA_SOURCES_STRINGS`. Identical across all cells within a peril.

Dual-scale guarantee: both the legacy 0-10 `{peril}_score` and the 0-100 `score` + `band` must be present.

Use the validator in all calculate_*_v2.py, validate_*_v2.py, server.py, and db import.

## Calibration source string (per-cell, optional)

For perils where calibration varies by cell (e.g., hail blends GPD with SPC
climatology by credibility weight), expose a per-cell column named
`<peril>_calibration_source` (string). Example values:

- `"NOAA/SPC reports with state prior"` — cell-level GPD only.
- `"SPC climatology (Brooks 1986-2015) blended with state prior"` — hybrid.

This is finer-grained than `data_sources` (peril-level) and supports
underwriter audit trails. Hail is the reference implementation; other perils
follow as their calibration approaches develop.

## Model version naming

`model_version` is a hyphenated identifier that captures the v2 methodology:

| Peril | model_version |
|---|---|
| Earthquake | `v2_nshm_vs30_physics` |
| Flood | `v2_atlas14_hand_compound` |
| Tornado | `v2_path_climatology_returnperiods` |
| Wildfire | `v2_fuel_terrain_fireweather` |
| Hurricane | `v2_holland_returnperiods` |
| Crime | `v2_freq_sev_credibility` |
| Hail | `v2_underwriting_physics_actuarial` |

Bumping `model_version` requires bumping the peril's V2.md doc, the ship
script's `MODEL_VERSIONS` dict, and the validator's expected version
assertion (where applicable).

## Display Text Standards

### Band Labels
Use consistent capitalization: "Very Low", "Low", "Moderate", "High", "Very High"

### Score Display
- Show as integer (no decimals): "Score: 73"
- Or show band with score: "High Risk (73)"

### Peril Names
Use consistent naming in UI:
- Hurricane (not "Tropical Cyclone" or "Windstorm")
- Wildfire (not "Fire" or "Brush Fire")
- Hail (not "Hailstorm")
- Tornado (not "Windstorm" or "Severe Storm")
- Earthquake (not "Seismic")
- Flood (not "Flooding" or "Water Damage")

## Multi-Peril Display

When showing multiple perils for a single location:

### Composite View
- Show each peril's band as a colored indicator
- Sort by score descending (highest risk first)
- Consider a "primary peril" indicator for the dominant risk

### Summary Options
- **Max score**: Highlight the worst peril
- **Average score**: Overall risk profile
- **Weighted average**: If some perils are more relevant to use case

## Versioning Convention

Table/file naming: `{peril}_{version}_{YYYY}_{MM}`

Examples:
- `hurricane_v1_2024_12`
- `wildfire_v2_2025_06`

Version increments:
- **Major (v1 → v2)**: Methodology change, new data sources, score recalibration
- **Minor (within same version)**: Bug fixes, small corrections (append date suffix)

## API Response Format

When served via API, use consistent JSON structure:

```json
{
  "h3_id": "842a107ffffffff",
  "location": {
    "state": "Florida",
    "county": "Miami-Dade"
  },
  "scores": {
    "hurricane": {
      "score": 87,
      "band": "Very High",
      "version": "v1",
      "context": {
        "coastal_distance_km": 2.3,
        "historical_storm_count": 12
      }
    },
    "flood": {
      "score": 72,
      "band": "High",
      "version": "v1",
      "context": {
        "fema_zone": "AE"
      }
    }
  },
  "meta": {
    "resolution": 7,
    "retrieved_at": "2024-12-28T10:30:00Z"
  }
}
```

## Quality Checks

Before releasing any peril score:

1. [ ] Score distribution is reasonable (not all clustered at extremes)
2. [ ] Band distribution roughly matches expectations for the peril
3. [ ] Known high-risk areas score appropriately high
4. [ ] Known low-risk areas score appropriately low
5. [ ] No null/missing scores in coverage area
6. [ ] Version and metadata fields populated
7. [ ] Output schema matches standard + peril-specific fields
