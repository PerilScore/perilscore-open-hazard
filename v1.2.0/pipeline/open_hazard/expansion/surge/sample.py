"""Centroid samples of the NHC SLOSH MOM Version 4 high-tide GeoTIFFs.

The mosaic is Atlantic and Gulf only. A cell outside it is outside_mosaic, not a depth of zero.
Class 99 is leveed. This is a community screen, not a parcel or grid-cell determination.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.windows import Window

from shared.local_data import local_data_root

BLOCK = 128


def slosh_dir() -> Path:
    return (
        local_data_root()
        / "open_hazard"
        / "expansion"
        / "raw"
        / "slosh"
        / "v4"
        / "US_SLOSH_MOM_Inundation_v4_20260617"
    )


def category_path(category: int, root: Path | None = None) -> Path:
    return (root or slosh_dir()) / f"us_Category{category}_MOM_Inundation_HIGH.tif"


def sample_categories(
    lon: np.ndarray,
    lat: np.ndarray,
    categories: tuple[int, ...] = (1, 2, 3, 4, 5),
    root: Path | None = None,
) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Return category -> (pixel values, inside mask). Missing files raise."""
    sampled = {}
    for category in categories:
        path = category_path(category, root)
        if not path.is_file():
            raise FileNotFoundError(path)
        print(f"sampling SLOSH category {category}", flush=True)
        sampled[category] = _sample_one(path, lon, lat)
    return sampled


def _sample_one(path: Path, lon: np.ndarray, lat: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    values = np.full(lon.shape, 255, dtype=np.uint8)
    inside = np.zeros(lon.shape, dtype=bool)
    with rasterio.open(path) as dataset:
        rows, cols = rasterio.transform.rowcol(dataset.transform, lon, lat)
        rows = np.asarray(rows, dtype=np.int64)
        cols = np.asarray(cols, dtype=np.int64)
        inside = (rows >= 0) & (rows < dataset.height) & (cols >= 0) & (cols < dataset.width)
        if not inside.any():
            return values, inside
        block_row = np.where(inside, rows // BLOCK, -1)
        block_col = np.where(inside, cols // BLOCK, -1)
        key = np.where(inside, block_row * 10_000_000 + block_col, -1)
        order = np.argsort(key, kind="mergesort")
        ordered = key[order]
        start = int(np.searchsorted(ordered, 0))
        unique, starts, counts = np.unique(ordered[start:], return_index=True, return_counts=True)
        for item, offset, count in zip(unique, starts, counts, strict=True):
            item = int(item)
            row0 = item // 10_000_000
            col0 = item % 10_000_000
            window = Window(
                col0 * BLOCK,
                row0 * BLOCK,
                min(BLOCK, dataset.width - col0 * BLOCK),
                min(BLOCK, dataset.height - row0 * BLOCK),
            )
            data = dataset.read(1, window=window)
            chosen = order[start + int(offset) : start + int(offset) + int(count)]
            local_row = rows[chosen] - row0 * BLOCK
            local_col = cols[chosen] - col0 * BLOCK
            values[chosen] = data[local_row, local_col]
    return values, inside


def decode_columns(values: np.ndarray, inside: np.ndarray) -> dict[str, np.ndarray]:
    """Vector-shaped decode. interpret_slosh_pixel is the single-pixel contract."""
    number = values.astype(np.int16)
    class_value = np.full(number.shape, np.nan)
    depth_low = np.full(number.shape, np.nan)
    depth_high = np.full(number.shape, np.nan)
    leveed = np.zeros(number.shape, dtype=bool)
    reason = np.full(number.shape, "nodata", dtype=object)
    reason[~inside] = "outside_mosaic"
    usable = inside & (number >= 1) & (number != 255)
    leveed_mask = usable & (number == 99)
    above = usable & (number == 21)
    bins = usable & (number >= 1) & (number <= 20)
    other = usable & ~(leveed_mask | above | bins)
    leveed[leveed_mask] = True
    class_value[leveed_mask] = 99
    reason[leveed_mask] = "leveed_area_class_99"
    class_value[above] = 21
    depth_low[above] = 20
    reason[above] = "above_20_ft"
    class_value[bins] = number[bins]
    depth_low[bins] = number[bins] - 1
    depth_high[bins] = number[bins]
    reason[bins] = "one_foot_bin"
    class_value[other] = number[other]
    reason[other] = "nodata"
    return {
        "class_value": class_value,
        "depth_low_ft": depth_low,
        "depth_high_ft": depth_high,
        "leveed": leveed,
        "reason": reason,
    }
