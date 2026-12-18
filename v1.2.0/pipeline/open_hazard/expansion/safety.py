"""Refuse writes that would touch a live release or the app repo."""

from __future__ import annotations

from pathlib import Path

from shared.local_data import repo_root

LIVE_RELEASES = tuple(f"open-hazard-v1.0.{index}" for index in range(7))


def assert_writable(path: Path) -> Path:
    """Return the resolved path, or raise if it is a protected location."""
    resolved = Path(path).expanduser().resolve()
    parts = resolved.parts
    for name in LIVE_RELEASES:
        if name in parts:
            raise RuntimeError(f"refusing to write inside live release {name}: {resolved}")
    if "perilscore-app" in parts:
        raise RuntimeError(f"refusing to write inside perilscore-app: {resolved}")
    release_root = repo_root() / "release"
    try:
        resolved.relative_to(release_root)
    except ValueError:
        return resolved
    raise RuntimeError(
        f"refusing to write under {release_root} until a publish gate is opened: {resolved}"
    )
