"""Output locations for the unpublished v1.2.0 expansion."""

from __future__ import annotations

from pathlib import Path

from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import EDITION
from shared.local_data import ensure_dir, repo_root

VERSION_DIRNAME = "v1.2.0"


def expansion_root() -> Path:
    """Gitignored staging root. Never a path under ``release/``."""
    from shared.local_data import local_data_root

    path = local_data_root() / "open_hazard" / "expansion" / VERSION_DIRNAME
    return assert_writable(ensure_dir(path))


def source_storm_dir() -> Path:
    return repo_root() / "hail" / "data"


def land_grid_path() -> Path:
    return repo_root() / "flood" / "output" / "h3_flood_grid_level7.parquet"


def shoreline_v1_dir() -> Path:
    return repo_root() / "open_hazard" / "shoreline-tidal" / "open-hazard-shoreline-tidal-v1.0.0"


def edition_name() -> str:
    return EDITION
