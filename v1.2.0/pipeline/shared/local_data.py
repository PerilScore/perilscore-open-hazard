"""Local data-root helpers for PerilScore-H3.

Large raw/source datasets should live in local-only, gitignored storage. The
default is repo-local ``data/`` for a self-contained checkout, while
``/storage/perilscore-h3-data`` remains available as explicit overflow storage.
These helpers centralize that convention without downloading data or changing
scoring behavior.
"""

from __future__ import annotations

import os
from pathlib import Path


ENV_VAR = "PERILSCORE_H3_DATA_ROOT"
DEFAULT_STORAGE_ROOT = Path("/storage/perilscore-h3-data")
FALLBACK_REPO_DIR = "data"
LAYERS = frozenset({"raw", "processed", "manifests"})


def repo_root() -> Path:
    """Return the repository root for this checkout."""

    return Path(__file__).resolve().parents[1]


def repo_local_data_root() -> Path:
    """Return the default repo-local gitignored data root."""

    return repo_root() / FALLBACK_REPO_DIR


def overflow_storage_root() -> Path:
    """Return the supported explicit overflow storage root."""

    return DEFAULT_STORAGE_ROOT


def local_data_root() -> Path:
    """Resolve the local data root.

    Resolution order:
    1. ``PERILSCORE_H3_DATA_ROOT`` when set.
    2. Repo-local ``data/``, which is gitignored.

    ``/storage/perilscore-h3-data`` remains supported by setting
    ``PERILSCORE_H3_DATA_ROOT`` explicitly.
    """

    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override).expanduser().resolve()

    return repo_local_data_root()


def ensure_dir(path: Path) -> Path:
    """Create a directory if needed and return it."""

    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_local_data_root() -> Path:
    """Create the resolved local data root when needed and return it."""

    return ensure_dir(local_data_root())


def peril_data_dir(peril: str, *, create: bool = False) -> Path:
    """Return the local data directory for a peril."""

    path = local_data_root() / peril
    return ensure_dir(path) if create else path


def peril_layer_dir(peril: str, layer: str, *, create: bool = False) -> Path:
    """Return a per-peril local ``raw``, ``processed``, or ``manifests`` dir."""

    if layer not in LAYERS:
        valid = ", ".join(sorted(LAYERS))
        raise ValueError(f"Unsupported local data layer {layer!r}; expected one of: {valid}")

    path = peril_data_dir(peril) / layer
    return ensure_dir(path) if create else path


def raw_dir(peril: str, *, create: bool = False) -> Path:
    """Return the per-peril raw/source-data directory."""

    return peril_layer_dir(peril, "raw", create=create)


def processed_dir(peril: str, *, create: bool = False) -> Path:
    """Return the per-peril processed/intermediate-data directory."""

    return peril_layer_dir(peril, "processed", create=create)


def manifests_dir(peril: str, *, create: bool = False) -> Path:
    """Return the per-peril local data-manifest/checksum directory."""

    return peril_layer_dir(peril, "manifests", create=create)
