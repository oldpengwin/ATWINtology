"""Semantic grid: deterministic 2D projection plus a growing square-ish plate."""

from __future__ import annotations

from typing import Any

import numpy as np


def grid_dimensions(count: int) -> tuple[int, int]:
    """Return width, height for the observed growth sequence.

    1: 1x1, 2: 1x2, 3-4: 2x2, 5-6: 3x2, 7-9: 3x3, 10-12: 4x3, 13-16: 4x4.
    The plate adds its second row first, then a width, then alternates width
    and height so it expands rightwards and downwards without empty bands.
    """
    if count <= 1:
        return 1, 1
    width, height = 1, 2
    if count <= 2:
        return width, height
    width = 2
    if count <= 4:
        return width, height
    axis = "width"
    while width * height < count:
        if axis == "width":
            width += 1
            axis = "height"
        else:
            height += 1
            axis = "width"
    return width, height


def build_grid(points: list[dict[str, Any]]) -> dict[str, Any]:
    """Project points with PCA and place each on its own cell of the plate."""
    if not points:
        return {
            "width": 1,
            "height": 1,
            "capacity": 1,
            "count": 0,
            "empty": 1,
            "projection": "pca2",
            "nodes": [],
        }
    vectors: list[np.ndarray] = []
    for point in points:
        vector = point.get("vector")
        if vector is None:
            raise ValueError("every grid point needs a vector")
        array = np.asarray(vector, dtype=np.float64)
        if array.ndim != 1 or array.size == 0:
            raise ValueError("each grid vector must be one-dimensional")
        if not np.all(np.isfinite(array)):
            raise ValueError("grid vectors must be finite")
        vectors.append(array)
    dim = {item.size for item in vectors}
    if len(dim) != 1:
        raise ValueError("grid vectors must share a dimension")
    matrix = np.vstack(vectors)
    centered = matrix - matrix.mean(axis=0, keepdims=True)
    if len(points) == 1:
        coords = np.array([[0.0, 0.0]], dtype=np.float64)
    else:
        try:
            u, singular, vt = np.linalg.svd(centered, full_matrices=False)
        except np.linalg.LinAlgError as exc:
            raise ValueError("could not project the vectors") from exc
        if len(singular) < 2:
            coords = np.column_stack(
                [u[:, 0] * singular[0], np.zeros(len(points))]
            )
            columns = 1
        else:
            coords = u[:, :2] * singular[:2]
            columns = 2
        # The SVD basis is defined up to sign. Anchor each component to the
        # largest-magnitude loading so the same vectors always land the same
        # way on the plate.
        for column in range(columns):
            pivot = int(np.argmax(np.abs(vt[column])))
            if vt[column, pivot] < 0:
                coords[:, column] *= -1
    for column in range(2):
        values = coords[:, column]
        low = float(np.min(values))
        high = float(np.max(values))
        if high - low <= 1e-12:
            coords[:, column] = 0.5
        else:
            coords[:, column] = (values - low) / (high - low)
    ordered = sorted(
        range(len(points)),
        key=lambda index: (
            round(float(coords[index, 1]), 9),
            round(float(coords[index, 0]), 9),
            str(points[index].get("id", index)),
        ),
    )
    width, height = grid_dimensions(len(points))
    nodes: list[dict[str, Any]] = []
    for cell_index, point_index in enumerate(ordered):
        row, column = divmod(cell_index, width)
        node = dict(points[point_index])
        node["x"] = round(float(coords[point_index, 0]), 6)
        node["y"] = round(float(coords[point_index, 1]), 6)
        node["column"] = column
        node["row"] = row
        node["cell"] = row * width + column
        nodes.append(node)
    capacity = width * height
    return {
        "width": width,
        "height": height,
        "capacity": capacity,
        "count": len(points),
        "empty": capacity - len(points),
        "projection": "pca2",
        "nodes": nodes,
    }
