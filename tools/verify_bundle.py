#!/usr/bin/env python3
"""Check a downloaded bundle directory.

Stdlib and pyarrow only. No repository imports. Point this script at a
directory that contains RELEASE_MANIFEST.json and the Parquet layers.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _unsafe(rel: str) -> bool:
    if rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        return True
    if "\\" in rel or ".." in Path(rel).parts:
        return True
    return False


def locate(root: Path, rel: str) -> Path | None:
    """Nested path, else the flat basename, else a sibling text tarball."""
    if _unsafe(rel):
        return None
    name = Path(rel).name
    candidates = [root / rel]
    if name != rel:
        candidates.append(root / name)
    else:
        candidates.append(root / "layers" / name)
    if name.endswith("-text.tar.gz"):
        candidates.append(root.parent / name)
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _decode(meta: dict, key: str) -> str | None:
    raw = meta.get(key.encode("utf-8"))
    if raw is None:
        return None
    if isinstance(raw, bytes):
        return raw.decode("utf-8")
    return str(raw)


def _sums_rows(text: str) -> list[tuple[int, str, str]]:
    rows: list[tuple[int, str, str]] = []
    for line_no, raw in enumerate(text.splitlines(), start=1):
        if not raw.strip():
            continue
        digest, sep, rel = raw.partition("  ")
        rows.append((line_no, digest, rel))
    return rows


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: verify_bundle.py DIR", file=sys.stderr)
        return 2
    root = Path(args[0])
    failed = 0

    def check(ok: bool, label: str) -> bool:
        nonlocal failed
        if ok:
            print(f"PASS {label}")
        else:
            failed += 1
            print(f"FAIL {label}")
        return ok

    manifest_path = root / "RELEASE_MANIFEST.json"
    if not check(manifest_path.is_file(), "RELEASE_MANIFEST.json exists"):
        return 1
    try:
        doc = json.loads(manifest_path.read_text())
    except json.JSONDecodeError as exc:
        print(f"FAIL manifest json: {exc}")
        return 1
    check(isinstance(doc, dict) and isinstance(doc.get("files"), list), "manifest files list")
    files = doc.get("files") if isinstance(doc.get("files"), list) else []

    sums_path = root / "SHA256SUMS"
    if check(sums_path.is_file(), "SHA256SUMS exists"):
        for line_no, digest, rel in _sums_rows(sums_path.read_text()):
            label = f"SHA256SUMS line {line_no} {rel}"
            if len(digest) != 64 or not rel or _unsafe(rel):
                check(False, label)
                continue
            target = locate(root, rel)
            if target is None:
                check(False, f"{label} missing")
                continue
            check(sha256_file(target) == digest, label)

    assets_path = root / "SHA256SUMS.assets"
    if assets_path.is_file():
        for line_no, digest, rel in _sums_rows(assets_path.read_text()):
            label = f"SHA256SUMS.assets line {line_no} {rel}"
            if len(digest) != 64 or not rel or _unsafe(rel) or "/" in rel:
                check(False, label)
                continue
            target = locate(root, rel)
            if target is None:
                check(False, f"{label} missing")
                continue
            check(sha256_file(target) == digest, label)

    for entry in files:
        if not isinstance(entry, dict):
            check(False, "manifest entry object")
            continue
        peril = str(entry.get("peril"))
        rel = str(entry.get("path", ""))
        relative_ok = (
            rel.startswith("layers/")
            and not rel.startswith("/")
            and ("/" + "home" + "/") not in rel
            and ".." not in Path(rel).parts
            and not (len(rel) >= 2 and rel[1] == ":")
        )
        check(relative_ok, f"path {peril} {rel}")
        target = locate(root, rel) if relative_ok else None
        if target is None:
            check(False, f"file {peril} present")
            continue
        check(target.stat().st_size == int(entry.get("bytes", -1)), f"bytes {peril}")
        try:
            schema = pq.read_schema(target)
            rows = int(pq.ParquetFile(target).metadata.num_rows)
            footer = schema.metadata or {}
        except Exception as exc:
            check(False, f"parquet {peril} readable: {exc}")
            continue
        check(rows == int(entry.get("rows", -1)), f"rows {peril}")
        check(sha256_file(target) == entry.get("sha256"), f"sha256 {peril}")
        footer_id = _decode(footer, "quantity_id")
        footer_sentence = _decode(footer, "quantity_sentence")
        check(footer_id == entry.get("quantity_id"), f"footer quantity_id {peril}")
        check(footer_sentence == entry.get("quantity_sentence"), f"footer quantity_sentence {peril}")
        try:
            table = pq.read_table(target, columns=["quantity_id", "source_vintage"])
        except Exception as exc:
            check(False, f"columns {peril} readable: {exc}")
            continue
        q_values = {
            str(value)
            for value in table.column("quantity_id").drop_null().unique().to_pylist()
            if value is not None
        }
        check(q_values == {footer_id}, f"quantity_id column {peril}")
        vintages = {
            str(value)
            for value in table.column("source_vintage").drop_null().unique().to_pylist()
            if value is not None
        }
        expect = {str(entry.get("source_vintage"))}
        check(len(vintages) == 1 and vintages == expect, f"source_vintage {peril}")

    dictionary = root / "DATA_DICTIONARY.md"
    if dictionary.is_file():
        text = dictionary.read_text()
        for entry in files:
            if not isinstance(entry, dict):
                continue
            sentence = str(entry.get("quantity_sentence", ""))
            peril = entry.get("peril")
            check(bool(sentence) and sentence in text, f"dictionary sentence {peril}")

    coverage = root / "COVERAGE.json"
    if coverage.is_file():
        try:
            payload = json.loads(coverage.read_text())
        except json.JSONDecodeError as exc:
            check(False, f"COVERAGE.json json: {exc}")
        else:
            keys = sorted(payload) if isinstance(payload, dict) else []
            check(isinstance(payload, dict), f"COVERAGE.json keys {', '.join(keys)}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
