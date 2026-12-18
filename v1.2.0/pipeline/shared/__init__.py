"""
shared package for PerilScore-H3.

Contains cross-peril utilities:
- h3_utils.py : H3 grid generation (polygon_to_h3_cells, TIGER counties, attribution, generate_h3_grid, etc.)
- return_periods.py : Unified actuarial return periods (GPD + empirical + Poisson + regional priors + credibility blending)
- credibility.py : Unified completeness/quality/credibility_weight/model_confidence/std_err + coverage notes
                   (event + pop modes; supports hail, crime, tornado, wildfire, flood, earthquake)
- SCORING_STANDARDS.md
- server.py (Flask API)
"""

# Re-export geospatial conveniences when their optional stack is installed.
# Lightweight scoring/schema imports must not require geopandas.
try:
    from .h3_utils import (
        CONUS_STATE_ABBREVS,
        CONUS_STATE_FIPS,
        download_us_counties,
        polygon_to_h3_cells,
        generate_h3_grid,
        generate_conus_h3_grid,
        add_centroids,
    )
except ImportError:  # pragma: no cover - depends on optional geospatial extras
    pass

try:
    from .return_periods import (
        compute_return_periods,
        poisson_annual_probability,
        poisson_annual_rate,
        credibility_weight,
        empirical_return_levels,
        gpd_return_levels,
        enforce_monotonic,
        compute_regional_priors,
        DEFAULT_RETURN_PERIODS,
        DEFAULT_MIN_EVENTS_GPD,
        DEFAULT_MIN_EVENTS_EMPIRICAL,
        DEFAULT_FULL_CREDIBILITY,
    )
except ImportError:  # pragma: no cover - depends on optional scipy stack
    pass

try:
    from .credibility import (
        compute_credibility,
        credibility_from_count,
        blend_with_regional_prior,
        compute_trend_stability,
        compute_generalized_event_spread,
        coverage_note,
        bounded_score,
        safe_numeric,
        # credibility_weight is already exported from return_periods (simple count-based);
        # the full compute_credibility is the primary high-level API here.
    )
except ImportError:  # pragma: no cover - depends on optional scientific stack
    pass

__all__ = [
    "CONUS_STATE_ABBREVS",
    "CONUS_STATE_FIPS",
    "download_us_counties",
    "polygon_to_h3_cells",
    "generate_h3_grid",
    "generate_conus_h3_grid",
    "add_centroids",
    # return_periods exports
    "compute_return_periods",
    "poisson_annual_probability",
    "poisson_annual_rate",
    "credibility_weight",
    "empirical_return_levels",
    "gpd_return_levels",
    "enforce_monotonic",
    "compute_regional_priors",
    "DEFAULT_RETURN_PERIODS",
    "DEFAULT_MIN_EVENTS_GPD",
    "DEFAULT_MIN_EVENTS_EMPIRICAL",
    "DEFAULT_FULL_CREDIBILITY",
    # credibility exports (pairs with return_periods for full actuarial pipeline)
    "compute_credibility",
    "credibility_from_count",
    "blend_with_regional_prior",
    "compute_trend_stability",
    "compute_generalized_event_spread",
    "coverage_note",
    "bounded_score",
    "safe_numeric",
]
