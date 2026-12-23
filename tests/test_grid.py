from __future__ import annotations

import numpy as np
import pytest

from atwintology.grid import build_grid, grid_dimensions


EXPECTED = {
    1: (1, 1),
    2: (1, 2),
    3: (2, 2),
    4: (2, 2),
    5: (3, 2),
    6: (3, 2),
    7: (3, 3),
    8: (3, 3),
    9: (3, 3),
    10: (4, 3),
    11: (4, 3),
    12: (4, 3),
    13: (4, 4),
    14: (4, 4),
    15: (4, 4),
    16: (4, 4),
    17: (5, 4),
    20: (5, 4),
    21: (5, 5),
    25: (5, 5),
}


def test_grid_growth_sequence():
    for count, dimensions in EXPECTED.items():
        assert grid_dimensions(count) == dimensions


def test_grid_capacity_always_holds_every_word():
    for count in range(0, 300):
        width, height = grid_dimensions(count)
        assert width * height >= count


def test_grid_places_each_word_once_and_deterministically():
    points = [
        {"id": "a", "term": "a", "vector": [1.0, 0.1, 0.0]},
        {"id": "b", "term": "b", "vector": [0.9, 0.2, 0.0]},
        {"id": "c", "term": "c", "vector": [0.0, 1.0, 0.1]},
        {"id": "d", "term": "d", "vector": [0.1, 0.9, 0.2]},
        {"id": "e", "term": "e", "vector": [0.0, 0.0, 1.0]},
    ]
    first = build_grid(points)
    second = build_grid(points)
    assert first == second
    assert first["count"] == 5
    assert len(first["nodes"]) == 5
    cells = {node["cell"] for node in first["nodes"]}
    assert len(cells) == 5
    assert all(0 <= node["x"] <= 1 and 0 <= node["y"] <= 1 for node in first["nodes"])


def test_grid_empty_and_invalid_vectors():
    empty = build_grid([])
    assert empty["count"] == 0
    assert empty["nodes"] == []
    with pytest.raises(ValueError):
        build_grid([{"id": "a", "term": "a", "vector": []}])
    with pytest.raises(ValueError):
        build_grid(
            [
                {"id": "a", "term": "a", "vector": [1.0, 0.0]},
                {"id": "b", "term": "b", "vector": [1.0, 0.0, 0.0]},
            ]
        )
    with pytest.raises(ValueError):
        build_grid([{"id": "a", "term": "a", "vector": [float("nan"), 0.0]}])


def test_grid_moves_when_the_meaning_moves():
    points = [
        {"id": "a", "term": "a", "vector": [1.0, 0.0, 0.0]},
        {"id": "b", "term": "b", "vector": [0.98, 0.1, 0.0]},
        {"id": "c", "term": "c", "vector": [0.0, 1.0, 0.0]},
        {"id": "d", "term": "d", "vector": [0.0, 0.95, 0.2]},
        {"id": "e", "term": "e", "vector": [0.0, 0.0, 1.0]},
    ]
    before = {node["id"]: (node["column"], node["row"]) for node in build_grid(points)["nodes"]}
    moved = [dict(point) for point in points]
    moved[0]["vector"] = [0.0, 0.0, 1.0]
    after = {node["id"]: (node["column"], node["row"]) for node in build_grid(moved)["nodes"]}
    assert before != after
