#!/usr/bin/env python3
"""
shared/h3_utils.py

Centralized, production-grade utilities for H3 grid generation across all PerilScore-H3 modules.

Eliminates massive code duplication present in the 8 generate_h3_cells*.py scripts
(earthquake, flood, tornado, hail, wildfire, hurricane, crime, nri).

Key reusable patterns extracted and improved:
- TIGER US county boundary download (requests-based, robust temp cleanup, caching)
- Recursive MultiPolygon handling in polygon_to_h3_cells (h3 v3 polyfill API)
- Efficient state geometry via geopandas .dissolve() (crime gold pattern)
- Consistent county attribution via sjoin + FIPS + full metadata
- Centroid (lat/lon) computation
- Standardized output DataFrame schema compatible with all downstream calculate_*.py,
  process_*.py, and UI (h3_cell, state, state_abbrev, county, state_fips, county_fips, lat, lon)

Supported:
- Resolutions: 4, 5, 7, 8 (and others per h3)
- Full CONUS (48 states + DC) or arbitrary targeted state subsets
- Both full-name and abbreviation state lists via mapping dicts

Usage example (in a peril generator):

    from pathlib import Path
    from shared.h3_utils import (
        CONUS_STATE_ABBREVS,
        CONUS_STATE_FIPS,
        download_us_counties,
        generate_h3_grid,
        generate_conus_h3_grid,
    )

    # For targeted states (e.g. tornado/hail/eq/wildfire/hurricane)
    STATE_ABBREVS = {'TX': 'Texas', ...}
    data_dir = Path(__file__).parent / "data" / "reference"
    df, counts = generate_h3_grid(
        list(STATE_ABBREVS.keys()),
        STATE_ABBREVS,
        resolution=7,
        data_dir=data_dir,
        include_fips=True
    )

    # For CONUS (flood/crime/nri)
    df, counts = generate_conus_h3_grid(resolution=7, data_dir=data_dir)

    output_dir = Path(__file__).parent / "output"
    output_dir.mkdir(exist_ok=True)
    df.to_parquet(output_dir / "h3_<peril>_grid_level7.parquet", index=False)

The resulting DataFrame is rich and consistent. Extra columns (fips etc.) are harmless
to modules that only need h3_cell/state/county/lat/lon.

All functions use verbose progress prints consistent with existing project style.
Robust error handling, Path-based, type hints, minimal dependencies (matches requirements.txt).

Version: 1.0 (Phase 0 shared extraction)
"""

from __future__ import annotations

import warnings
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import geopandas as gpd
import h3
import pandas as pd
import requests
import shutil
import zipfile
from shapely.geometry import Point

warnings.filterwarnings("ignore", message="Unverified HTTPS request")

# =============================================================================
# CONSTANTS - CONUS reference data (used by flood, crime, nri; importable by all)
# =============================================================================

CONUS_STATE_ABBREVS: Dict[str, str] = {
    "AL": "Alabama",
    "AZ": "Arizona",
    "AR": "Arkansas",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DE": "Delaware",
    "DC": "District of Columbia",
    "FL": "Florida",
    "GA": "Georgia",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "IA": "Iowa",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "ME": "Maine",
    "MD": "Maryland",
    "MA": "Massachusetts",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MS": "Mississippi",
    "MO": "Missouri",
    "MT": "Montana",
    "NE": "Nebraska",
    "NV": "Nevada",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NY": "New York",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VT": "Vermont",
    "VA": "Virginia",
    "WA": "Washington",
    "WV": "West Virginia",
    "WI": "Wisconsin",
    "WY": "Wyoming",
}

CONUS_STATE_FIPS: Dict[str, str] = {
    "AL": "01",
    "AZ": "04",
    "AR": "05",
    "CA": "06",
    "CO": "08",
    "CT": "09",
    "DE": "10",
    "DC": "11",
    "FL": "12",
    "GA": "13",
    "ID": "16",
    "IL": "17",
    "IN": "18",
    "IA": "19",
    "KS": "20",
    "KY": "21",
    "LA": "22",
    "ME": "23",
    "MD": "24",
    "MA": "25",
    "MI": "26",
    "MN": "27",
    "MS": "28",
    "MO": "29",
    "MT": "30",
    "NE": "31",
    "NV": "32",
    "NH": "33",
    "NJ": "34",
    "NM": "35",
    "NY": "36",
    "NC": "37",
    "ND": "38",
    "OH": "39",
    "OK": "40",
    "OR": "41",
    "PA": "42",
    "RI": "44",
    "SC": "45",
    "SD": "46",
    "TN": "47",
    "TX": "48",
    "UT": "49",
    "VT": "50",
    "VA": "51",
    "WA": "53",
    "WV": "54",
    "WI": "55",
    "WY": "56",
}


# =============================================================================
# CORE REUSABLE FUNCTIONS
# =============================================================================


def download_us_counties(data_dir: Path) -> gpd.GeoDataFrame:
    """
    Download (or reuse cached) US county boundaries from US Census TIGER/Line.

    - Stores zip persistently in data_dir / "cb_2021_us_county_500k.zip"
    - Extracts to temporary subdir, reads with pyogrio engine (fast)
    - Returns GeoDataFrame in EPSG:4326 (WGS84)
    - Robust cleanup of temp files (even on partial failure)
    - Uses requests (listed in requirements.txt) instead of fragile subprocess curl

    Args:
        data_dir: Directory for storing the zip (e.g. Path(__file__).parent / "data" / "reference").
                  Will be created if necessary.

    Returns:
        GeoDataFrame with columns including STUSPS, NAME, STATEFP, COUNTYFP, geometry
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    zip_filename = "cb_2021_us_county_500k.zip"
    zip_path = data_dir / zip_filename

    if not zip_path.exists():
        print("  Downloading US county boundaries from Census TIGER...")
        url = "https://www2.census.gov/geo/tiger/GENZ2021/shp/cb_2021_us_county_500k.zip"

        try:
            resp = requests.get(url, timeout=180)
            resp.raise_for_status()
            zip_path.write_bytes(resp.content)
            print(f"    Downloaded {zip_filename} ({zip_path.stat().st_size / 1024 / 1024:.1f} MB)")
        except Exception as e:
            raise RuntimeError(f"Failed to download county boundaries: {e}") from e
    else:
        print(f"  Using cached {zip_filename}")

    # Extract to temp
    temp_dir = data_dir / "temp_counties"
    temp_dir.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(temp_dir)

        # Locate shapefile
        shp_files = list(temp_dir.glob("*.shp"))
        if not shp_files:
            raise FileNotFoundError(f"No .shp file found after extracting {zip_path}")

        shp_path = shp_files[0]
        print(f"  Reading {shp_path.name} with pyogrio...")
        counties = gpd.read_file(shp_path, engine="pyogrio")

        # Ensure consistent CRS early
        if counties.crs is None or counties.crs.to_epsg() != 4326:
            counties = counties.to_crs(epsg=4326)

        print(f"    Loaded {len(counties):,} US counties")
        return counties

    finally:
        # Always attempt robust cleanup
        if temp_dir.exists():
            for f in temp_dir.glob("*"):
                try:
                    f.unlink(missing_ok=True)
                except Exception:
                    pass
            try:
                temp_dir.rmdir()
            except Exception:
                pass


def filter_counties_to_states(
    counties: gpd.GeoDataFrame, state_abbrevs: List[str]
) -> gpd.GeoDataFrame:
    """Filter counties GeoDataFrame to the requested state abbreviations (STUSPS)."""
    state_abbrevs = [s.upper() for s in state_abbrevs]
    filtered = counties[counties["STUSPS"].isin(state_abbrevs)].copy()
    if filtered.crs is None or filtered.crs.to_epsg() != 4326:
        filtered = filtered.to_crs(epsg=4326)
    print(f"  Filtered to {len(filtered):,} counties across {len(state_abbrevs)} states")
    return filtered


def polygon_to_h3_cells(geometry, resolution: int) -> Set[str]:
    """
    Convert a shapely Polygon or MultiPolygon to a set of H3 cell IDs (strings) at given resolution.

    Recursively handles MultiPolygon by union of child polygons.
    Uses the h3==3.7.7 polyfill API (geo_json_conformant=False) for consistency with all existing modules.

    Returns empty set for non-polygon or empty geometries.
    """
    if geometry is None or geometry.is_empty:
        return set()

    geom_type = geometry.geom_type

    if geom_type == "MultiPolygon":
        cells: Set[str] = set()
        for poly in geometry.geoms:
            cells.update(polygon_to_h3_cells(poly, resolution))
        return cells

    if geom_type != "Polygon":
        return set()

    # h3 v3 polyfill expects [lat, lng] pairs in GeoJSON-style
    exterior_coords = list(geometry.exterior.coords)
    geojson_coords = [[lat, lng] for lng, lat in exterior_coords]

    try:
        h3_cells = h3.polyfill(
            {"type": "Polygon", "coordinates": [geojson_coords]},
            resolution,
            geo_json_conformant=False,
        )
        return set(h3_cells)
    except Exception as e:
        print(f"    Warning: polyfill failed for a polygon at res {resolution}: {e}")
        return set()


def h3_cell_to_latlon(h3_cell: str) -> Tuple[float, float]:
    """Return (lat, lon) for an H3 cell string using h3.h3_to_geo."""
    lat, lon = h3.h3_to_geo(h3_cell)
    return lat, lon


def generate_h3_grid(
    state_abbrevs: List[str],
    state_name_map: Dict[str, str],
    resolution: int = 7,
    data_dir: Optional[Path] = None,
    include_fips: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """
    High-level reusable function: generate attributed H3 grid for a list of states.

    This is the primary extraction target — replaces ~150-200 lines of duplicated logic
    in each of the 8 generators with a single, well-tested call.

    Uses efficient .dissolve() for state geometries (best pattern from crime module).
    Produces rich, consistent schema:
        h3_cell, state_abbrev, state, county, state_fips, county_fips, lat, lon

    Args:
        state_abbrevs: e.g. ['TX', 'OK', ...] or list(CONUS_STATE_ABBREVS.keys())
        state_name_map: e.g. {'TX': 'Texas', ...} or CONUS_STATE_ABBREVS
        resolution: H3 resolution (4=coarse, 7=~5.16km2 standard, 8=fine)
        data_dir: Path to store/reuse TIGER zip (recommended: <peril>/data/reference)
        include_fips: Include state_fips / county_fips columns (recommended True for flood/NFHL joins etc.)

    Returns:
        (grid_df, state_cell_counts_dict)
        grid_df is sorted by h3_cell, ready for .to_parquet(index=False)
    """
    if data_dir is None:
        data_dir = Path("data") / "reference"

    print(f"\nGenerating H3 grid at resolution {resolution} for {len(state_abbrevs)} states...")

    # 1. Download / cache counties
    counties = download_us_counties(data_dir)

    # 2. Filter to requested states
    filtered_counties = filter_counties_to_states(counties, state_abbrevs)

    # 3. Efficient state geometries via dissolve (gold pattern)
    print("  Dissolving counties into state geometries (efficient)...")
    state_geoms_gdf = filtered_counties.dissolve(by="STUSPS").reset_index()[["STUSPS", "geometry"]]

    # 4. Generate cells per state
    all_cells: Set[str] = set()
    state_cell_counts: Dict[str, int] = {}

    print("\n  Generating H3 cells by state:")
    for _, row in state_geoms_gdf.iterrows():
        st_abbr = row["STUSPS"]
        state_name = state_name_map.get(st_abbr, st_abbr)
        print(f"    {state_name} ({st_abbr})...", end=" ", flush=True)

        cells = polygon_to_h3_cells(row["geometry"], resolution)
        state_cell_counts[state_name] = len(cells)
        all_cells.update(cells)
        print(f"{len(cells):,} cells")

    print(f"\n  Total unique cells: {len(all_cells):,}")

    if not all_cells:
        raise ValueError("No H3 cells generated. Check state geometries and resolution.")

    # 5. Build cells with centroids (lat/lon) — required by nearly all scorers
    print("  Computing cell centroids (lat/lon)...")
    cells_list = sorted(all_cells)
    lats = []
    lons = []
    for cell in cells_list:
        lat, lon = h3_cell_to_latlon(cell)
        lats.append(lat)
        lons.append(lon)

    cells_df = pd.DataFrame({"h3_cell": cells_list, "lat": lats, "lon": lons})

    # 6. GeoDataFrame for spatial join
    cell_gdf = gpd.GeoDataFrame(
        cells_df,
        geometry=gpd.points_from_xy(cells_df["lon"], cells_df["lat"]),
        crs="EPSG:4326",
    )

    # 7. Spatial join for state/county/FIPS attribution
    print("  Performing spatial join for state/county attribution...")
    sjoin_cols = ["STUSPS", "NAME", "STATEFP", "COUNTYFP", "geometry"]
    if not include_fips:
        sjoin_cols = ["STUSPS", "NAME", "geometry"]

    joined = gpd.sjoin(
        cell_gdf,
        filtered_counties[sjoin_cols],
        how="left",
        predicate="within",
    )

    # 8. Assemble final rich DataFrame (standardized schema)
    result = pd.DataFrame(
        {
            "h3_cell": joined["h3_cell"],
            "state_abbrev": joined["STUSPS"],
            "state": joined["STUSPS"].map(state_name_map).fillna(joined["STUSPS"]),
            "county": joined["NAME"],
            "lat": joined["lat"],
            "lon": joined["lon"],
        }
    )

    if include_fips:
        result["state_fips"] = joined["STATEFP"].astype(str).str.zfill(2)
        result["county_fips"] = joined["COUNTYFP"].astype(str).str.zfill(3)

    # 9. Clean: deduplicate border cells (keep first), fill nulls
    result = result.drop_duplicates(subset=["h3_cell"], keep="first")

    for col in ["state", "state_abbrev", "county"]:
        result[col] = result[col].fillna("")
    if include_fips:
        result["state_fips"] = result["state_fips"].fillna("")
        result["county_fips"] = result["county_fips"].fillna("")

    # Ensure consistent column order
    cols = ["h3_cell", "state_abbrev", "state", "county", "lat", "lon"]
    if include_fips:
        cols = ["h3_cell", "state_abbrev", "state", "county", "state_fips", "county_fips", "lat", "lon"]
    result = result[cols]

    print(f"  Final grid: {len(result):,} rows after dedup")
    return result, state_cell_counts


def generate_conus_h3_grid(
    resolution: int = 7,
    data_dir: Optional[Path] = None,
    include_fips: bool = True,
) -> Tuple[pd.DataFrame, Dict[str, int]]:
    """Convenience wrapper for full CONUS (48 states + DC) at given resolution."""
    return generate_h3_grid(
        list(CONUS_STATE_ABBREVS.keys()),
        CONUS_STATE_ABBREVS,
        resolution=resolution,
        data_dir=data_dir,
        include_fips=include_fips,
    )


# =============================================================================
# LOWER-LEVEL HELPERS (for advanced / partial reuse if needed)
# =============================================================================


def add_centroids(df: pd.DataFrame, h3_col: str = "h3_cell") -> pd.DataFrame:
    """Add or overwrite 'lat' and 'lon' columns using H3 cell centroids. Idempotent-ish."""
    df = df.copy()
    df["lat"] = df[h3_col].apply(lambda x: h3.h3_to_geo(x)[0])
    df["lon"] = df[h3_col].apply(lambda x: h3.h3_to_geo(x)[1])
    return df


def create_h3_cells_gdf(h3_cells: Set[str] | List[str]) -> gpd.GeoDataFrame:
    """Helper: turn set/list of H3 ids into a point GeoDataFrame with lat/lon."""
    cells_list = sorted(set(h3_cells))
    lats, lons = zip(*[h3_cell_to_latlon(c) for c in cells_list])
    df = pd.DataFrame({"h3_cell": cells_list, "lat": lats, "lon": lons})
    return gpd.GeoDataFrame(
        df, geometry=gpd.points_from_xy(df["lon"], df["lat"]), crs="EPSG:4326"
    )


# =============================================================================
# If run directly: quick self-test / demo (uses CONUS but small res for speed)
# =============================================================================

if __name__ == "__main__":
    print("=" * 70)
    print("shared/h3_utils.py self-test (small CONUS subset at res 5)")
    print("=" * 70)

    # Demo with a tiny subset to avoid long run
    test_states = ["TX", "OK", "CA"]
    test_map = {k: CONUS_STATE_ABBREVS[k] for k in test_states}

    test_data_dir = Path(__file__).parent.parent / "flood" / "data" / "reference"  # reuse if exists

    df, counts = generate_h3_grid(
        test_states, test_map, resolution=5, data_dir=test_data_dir, include_fips=True
    )

    print("\nSelf-test results:")
    print(f"  Rows: {len(df):,}")
    print(f"  Columns: {list(df.columns)}")
    print(f"  Sample:\n{df.head(3)}")
    print(f"  By state: {counts}")
    print("\nshared/h3_utils.py is ready for use by all peril modules.")
    print("=" * 70)
