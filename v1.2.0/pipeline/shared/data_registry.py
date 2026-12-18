#!/usr/bin/env python3
"""
Local dataset registry utilities for V4 scoring.

V4 scoring is intentionally local-data-only: download scripts may reach out to
source systems, but build/scoring code must verify registered local artifacts
and fail with actionable messages when they are absent or stale.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
import hashlib
import json
from pathlib import Path
import socket
from typing import Dict, Iterable, Iterator, List, Optional, Tuple
import urllib.request


REQUIRED_MANIFEST_FIELDS = [
    "manifest_id",
    "peril",
    "source_name",
    "source_url_or_page",
    "retrieval_date",
    "checksum",
    "license_terms_note",
    "raw_path",
    "processed_path",
    "expected_schema",
    "freshness_policy",
    "manual_download_notes",
]
V4_MANIFEST_GLOB = "v4_*.json"


class DataRegistryError(RuntimeError):
    """Raised when local V4 data registry requirements are not satisfied."""


@dataclass(frozen=True)
class RegistryCheck:
    manifest_id: str
    path: str
    status: str
    errors: List[str]
    warnings: List[str]


@dataclass(frozen=True)
class ManifestContractCheck:
    manifest_id: str
    path: str
    status: str
    errors: List[str]
    warnings: List[str]


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve(path: str | Path, root: Optional[Path] = None) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    return (root or repo_root()) / p


def load_manifest(path: str | Path, root: Optional[Path] = None) -> Dict[str, object]:
    manifest_path = _resolve(path, root)
    manifest = json.loads(manifest_path.read_text())
    manifest["_manifest_path"] = str(manifest_path)
    missing = [field for field in REQUIRED_MANIFEST_FIELDS if field not in manifest]
    if missing:
        raise DataRegistryError(f"{manifest_path} missing manifest fields: {missing}")
    return manifest


def discover_manifests(
    peril: Optional[str] = None,
    root: Optional[Path] = None,
) -> List[Dict[str, object]]:
    root = root or repo_root()
    patterns: Iterable[Path]
    if peril:
        patterns = sorted((root / peril / "manifests").glob(V4_MANIFEST_GLOB))
    else:
        patterns = sorted(root.glob(f"*/manifests/{V4_MANIFEST_GLOB}"))
    manifests = []
    for path in patterns:
        try:
            manifest = load_manifest(path, root)
        except DataRegistryError:
            raise
        if peril is None or manifest.get("peril") == peril:
            manifests.append(manifest)
    return manifests


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _checksum_value(manifest: Dict[str, object]) -> Optional[str]:
    checksum = manifest.get("checksum")
    if isinstance(checksum, dict):
        return str(checksum.get("value") or "").strip() or None
    if isinstance(checksum, str):
        return checksum.strip() or None
    return None


def validate_manifest_contract(
    manifest: Dict[str, object],
    root: Optional[Path] = None,
) -> ManifestContractCheck:
    """Validate manifest metadata only; do not touch local artifacts."""
    root = root or repo_root()
    errors: List[str] = []
    warnings: List[str] = []
    manifest_id = str(manifest.get("manifest_id", "<unknown>"))
    manifest_path = str(manifest.get("_manifest_path", ""))
    display_path = manifest_path
    if manifest_path:
        try:
            display_path = str(Path(manifest_path).relative_to(root))
        except ValueError:
            display_path = manifest_path

    missing = [field for field in REQUIRED_MANIFEST_FIELDS if field not in manifest]
    if missing:
        errors.append(f"missing manifest fields: {missing}")

    string_fields = [
        "manifest_id",
        "peril",
        "source_name",
        "source_url_or_page",
        "retrieval_date",
        "license_terms_note",
        "raw_path",
        "processed_path",
        "manual_download_notes",
    ]
    for field in string_fields:
        value = manifest.get(field)
        if not isinstance(value, str) or not value.strip():
            errors.append(f"{field} must be a non-empty string")

    peril = manifest.get("peril")
    if manifest_path and isinstance(peril, str):
        expected_peril = Path(manifest_path).parent.parent.name
        if expected_peril != peril:
            errors.append(f"peril '{peril}' does not match manifest directory '{expected_peril}'")

    checksum = manifest.get("checksum")
    if not isinstance(checksum, dict):
        errors.append("checksum must be an object with algorithm and value")
    else:
        algorithm = str(checksum.get("algorithm", "")).lower()
        value = str(checksum.get("value", "")).strip()
        if algorithm != "sha256":
            errors.append("checksum.algorithm must be sha256")
        if len(value) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in value):
            errors.append("checksum.value must be a 64-character sha256 hex digest")

    try:
        date.fromisoformat(str(manifest.get("retrieval_date")))
    except ValueError:
        errors.append("retrieval_date must be ISO format YYYY-MM-DD")

    processed_path = manifest.get("processed_path")
    if isinstance(processed_path, str):
        if Path(processed_path).is_absolute():
            errors.append("processed_path must be repo-relative")
        if Path(processed_path).suffix.lower() != ".parquet":
            errors.append("processed_path must point to a parquet artifact")
        if "level7" not in Path(processed_path).name:
            warnings.append("processed_path does not include level7 in the artifact name")

    raw_path = manifest.get("raw_path")
    if isinstance(raw_path, str) and Path(raw_path).is_absolute():
        errors.append("raw_path must be repo-relative")

    expected_schema = manifest.get("expected_schema")
    if not isinstance(expected_schema, list) or not expected_schema:
        errors.append("expected_schema must be a non-empty list")
    elif not all(isinstance(col, str) and col.strip() for col in expected_schema):
        errors.append("expected_schema values must be non-empty strings")
    elif "h3_cell" not in expected_schema:
        errors.append("expected_schema must include h3_cell")

    freshness = manifest.get("freshness_policy")
    if not isinstance(freshness, dict):
        errors.append("freshness_policy must be an object")
    elif freshness.get("max_age_days") is not None:
        try:
            if int(str(freshness["max_age_days"])) <= 0:
                errors.append("freshness_policy.max_age_days must be positive")
        except ValueError:
            errors.append("freshness_policy.max_age_days must be an integer")

    if manifest.get("v4_role") != "local_h3_feature_table":
        warnings.append("v4_role is not local_h3_feature_table")
    if manifest.get("required_for_build") is not True:
        warnings.append("required_for_build is not true")

    return ManifestContractCheck(
        manifest_id,
        display_path,
        "fail" if errors else "pass",
        errors,
        warnings,
    )


def _schema_columns(path: Path) -> List[str]:
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        try:
            import pyarrow.parquet as pq
        except ModuleNotFoundError as exc:
            raise DataRegistryError("pyarrow is required for Parquet schema checks") from exc

        return list(pq.read_schema(path).names)
    if suffix in {".csv", ".txt"}:
        import pandas as pd

        return list(pd.read_csv(path, nrows=0).columns)
    if suffix == ".gz" and path.name.endswith(".csv.gz"):
        import pandas as pd

        return list(pd.read_csv(path, nrows=0).columns)
    return []


def check_manifest(
    manifest: Dict[str, object],
    root: Optional[Path] = None,
    *,
    check_checksum: bool = True,
    require_processed: bool = True,
    check_schema: bool = True,
) -> RegistryCheck:
    root = root or repo_root()
    errors: List[str] = []
    warnings: List[str] = []
    manifest_id = str(manifest["manifest_id"])
    rel_path = str(manifest["processed_path"] if require_processed else manifest["raw_path"])
    artifact = _resolve(rel_path, root)

    if not artifact.exists():
        errors.append(
            f"missing local artifact {rel_path}; {manifest.get('manual_download_notes', 'download or build it first')}"
        )
        return RegistryCheck(manifest_id, rel_path, "fail", errors, warnings)

    checksum = _checksum_value(manifest)
    if check_checksum and checksum:
        algorithm = "sha256"
        checksum_meta = manifest.get("checksum")
        if isinstance(checksum_meta, dict):
            algorithm = str(checksum_meta.get("algorithm", "sha256")).lower()
        if algorithm != "sha256":
            warnings.append(f"unsupported checksum algorithm {algorithm}; expected sha256")
        else:
            actual = sha256_file(artifact)
            if actual != checksum:
                errors.append(f"checksum mismatch for {rel_path}: expected {checksum}, got {actual}")
    elif check_checksum:
        errors.append(f"missing checksum value for {manifest_id}")

    expected = manifest.get("expected_schema") or []
    if expected:
        if check_schema:
            try:
                actual_cols = set(_schema_columns(artifact))
            except DataRegistryError as exc:
                warnings.append(f"schema check skipped for {rel_path}: {exc}")
            except Exception as exc:  # pragma: no cover - defensive audit path
                errors.append(f"could not inspect schema for {rel_path}: {exc}")
            else:
                missing_cols = [col for col in expected if col not in actual_cols]
                if missing_cols:
                    errors.append(f"schema drift for {rel_path}; missing columns: {missing_cols}")

    freshness = manifest.get("freshness_policy") or {}
    if isinstance(freshness, dict) and freshness.get("max_age_days"):
        try:
            retrieved = date.fromisoformat(str(manifest.get("retrieval_date")))
            age_days = (date.today() - retrieved).days
            if age_days > int(freshness["max_age_days"]):
                warnings.append(
                    f"{manifest_id} retrieval_date is {age_days} days old; review policy: "
                    f"{freshness.get('review_note', 'refresh source if material')}"
                )
        except Exception as exc:
            errors.append(f"invalid retrieval_date/freshness_policy for {manifest_id}: {exc}")

    return RegistryCheck(manifest_id, rel_path, "fail" if errors else "pass", errors, warnings)


def require_local_artifacts(
    peril: str,
    root: Optional[Path] = None,
    *,
    roles: Optional[Iterable[str]] = None,
    check_checksum: bool = True,
    check_schema: bool = True,
) -> Tuple[List[Dict[str, object]], List[RegistryCheck]]:
    root = root or repo_root()
    manifests = discover_manifests(peril, root)
    if roles is not None:
        wanted = set(roles)
        manifests = [m for m in manifests if str(m.get("v4_role", "")) in wanted]
    if not manifests:
        raise DataRegistryError(f"No V4 manifests found for peril '{peril}' under {root / peril / 'manifests'}")

    checks = [
        check_manifest(m, root, check_checksum=check_checksum, check_schema=check_schema)
        for m in manifests
    ]
    failures = [c for c in checks if c.errors]
    if failures:
        lines = [f"V4 local data check failed for {peril}:"]
        for check in failures:
            lines.extend(f"  - {err}" for err in check.errors)
        raise DataRegistryError("\n".join(lines))
    return manifests, checks


def manifest_ids(manifests: Iterable[Dict[str, object]]) -> str:
    return ";".join(str(m["manifest_id"]) for m in manifests)


def source_names(manifests: Iterable[Dict[str, object]]) -> str:
    return "; ".join(str(m["source_name"]) for m in manifests)


@contextmanager
def no_runtime_downloads() -> Iterator[None]:
    """Block common Python network paths inside local scoring/build code."""
    original_create_connection = socket.create_connection
    original_socket_connect = socket.socket.connect
    original_urlopen = urllib.request.urlopen
    try:
        import requests

        original_request = requests.sessions.Session.request
    except Exception:  # pragma: no cover - requests is present in this repo
        requests = None
        original_request = None

    def _blocked(*args, **kwargs):
        raise RuntimeError("V4 scoring is local-data-only; run download_v4_data.py before building scores")

    socket.create_connection = _blocked  # type: ignore[assignment]
    socket.socket.connect = _blocked  # type: ignore[assignment]
    urllib.request.urlopen = _blocked  # type: ignore[assignment]
    if requests is not None and original_request is not None:
        requests.sessions.Session.request = _blocked  # type: ignore[assignment]
    try:
        yield
    finally:
        socket.create_connection = original_create_connection  # type: ignore[assignment]
        socket.socket.connect = original_socket_connect  # type: ignore[assignment]
        urllib.request.urlopen = original_urlopen  # type: ignore[assignment]
        if requests is not None and original_request is not None:
            requests.sessions.Session.request = original_request  # type: ignore[assignment]
