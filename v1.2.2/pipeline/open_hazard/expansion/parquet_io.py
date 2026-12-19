"""Parquet writer with an expansion footer. Refuses live-release paths."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from open_hazard.expansion.safety import assert_writable
from open_hazard.expansion.version import EDITION, MODEL_VERSION
from open_hazard.expansion.wind.geometry import RADIUS_METHOD


def write_parquet(frame, path: Path, footer: dict) -> None:
    target = assert_writable(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    table = pa.Table.from_pandas(frame, preserve_index=False)
    payload = {
        "edition": EDITION,
        "model_version": MODEL_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "radius_method": RADIUS_METHOD,
        **footer,
    }
    meta = dict(table.schema.metadata or {})
    meta[b"open_hazard_expansion"] = json.dumps(payload, sort_keys=True).encode()
    table = table.replace_schema_metadata(meta)
    pq.write_table(table, target, compression="zstd")


def read_footer(path: Path) -> dict:
    schema = pq.read_schema(path)
    raw = (schema.metadata or {}).get(b"open_hazard_expansion")
    if raw is None:
        raise KeyError(f"{path} has no open_hazard_expansion footer")
    return json.loads(raw)
