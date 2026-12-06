"""Spatial volume boundaries, bounded allocation and local query regressions."""

import random

from app.spatial_volumes import Bounds, SpatialVolumes


def test_inclusive_negative_boundaries_and_movement_cleanup():
    index = SpatialVolumes[str]()
    bounds = Bounds(-16, -16, -16, 0, 0, 0)
    index.upsert("source", bounds)
    assert index.at(-16, -16, -16) == {"source"}
    assert index.at(0, 0, 0) == {"source"}
    assert index.at(0.01, 0, 0) == set()
    index.upsert("source", Bounds(30, 30, 30, 40, 40, 40))
    assert not index.at(0, 0, 0)
    assert index.at(35, 35, 35) == {"source"}
    index.remove("source")
    assert not index._levels
    assert len(index) == 0


def test_large_rectangles_have_bounded_allocation():
    index = SpatialVolumes[str]()
    index.upsert("world", Bounds(-1_000_000, -1_000_000, 0, 1_000_000, 1_000_000, 0))
    assert sum(len(cells) for cells in index._levels.values()) <= 8
    assert index.at(900_000, -900_000, 0) == {"world"}
    assert not index.at(900_000, -900_000, 1)


def test_queries_match_brute_force_for_mixed_ranges_and_elevations():
    rng = random.Random(19)
    index = SpatialVolumes[int]()
    volumes = {}
    for identity in range(500):
        x, y, z = (rng.randint(-1000, 1000) for _ in range(3))
        radius = rng.choice([0, 1, 15, 32, 100, 1000])
        bounds = Bounds(
            x - radius, y - radius, z - radius, x + radius, y + radius, z + radius
        )
        volumes[identity] = bounds
        index.upsert(identity, bounds)
    for _ in range(500):
        point = tuple(rng.randint(-1500, 1500) for _ in range(3))
        assert index.at(*point) == {
            key for key, bounds in volumes.items() if bounds.contains(*point)
        }


def test_point_query_checks_local_candidates_instead_of_scanning_the_world(monkeypatch):
    index = SpatialVolumes[int]()
    for identity in range(10_000):
        x = identity * 100
        index.upsert(identity, Bounds(x - 15, -15, -15, x + 15, 15, 15))
    checked = 0
    original = Bounds.contains

    def contains(self, x, y, z):
        nonlocal checked
        checked += 1
        return original(self, x, y, z)

    monkeypatch.setattr(Bounds, "contains", contains)
    assert index.at(0, 0, 0) == {0}
    assert checked <= 2


def test_intersections_match_exact_bounds_including_huge_queries():
    index = SpatialVolumes[int]()
    volumes = {i: Bounds(i * 100 - 1, -1, -1, i * 100 + 1, 1, 1) for i in range(1000)}
    for identity, bounds in volumes.items():
        index.upsert(identity, bounds)
    for query in (
        Bounds(-1, -1, -1, 1, 1, 1),
        Bounds(-(10**9), -(10**9), -(10**9), 10**9, 10**9, 10**9),
        Bounds(1, 1, 1, 99, 2, 2),
    ):
        assert index.intersecting(query) == {
            identity for identity, bounds in volumes.items() if bounds.intersects(query)
        }
