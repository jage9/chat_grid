"""Environment selection is reusable, deterministic and bounded by nearby volumes."""

from app.acoustic_environments import EnvironmentIndex, EnvironmentVolume
from app.acoustics import AcousticPoint
from app.models import EffectStage
from app.spatial_volumes import Bounds

FX = (EffectStage(effect="reverb", value=50, amount=50, bypass=False),)


def test_priority_stable_id_boundaries_zones_and_unconfigured_defaults():
    index = EnvironmentIndex()
    bounds = Bounds(-5, -5, -5, 5, 5, 5)
    index.upsert(EnvironmentVolume("region:b", bounds, 1, FX))
    index.upsert(EnvironmentVolume("region:a", bounds, 1, FX))
    point = AcousticPoint(5, 5, 5, "elevator:cabin")
    assert index.at(point) == "region:a"
    index.upsert(EnvironmentVolume("platform:default", bounds, 1000, ()))
    assert index.at(point) == "region:a"
    index.upsert(EnvironmentVolume("zone:other", bounds, 2, FX, "elevator:other"))
    assert index.at(point) == "region:a"
    index.upsert(EnvironmentVolume("zone:cabin", bounds, 2, FX, "elevator:cabin"))
    assert index.at(point) == "zone:cabin"
    index.remove("zone:cabin")
    assert index.at(AcousticPoint(6, 5, 5, "floor:5")) is None
    index.upsert(
        EnvironmentVolume("region:a", Bounds(100, 100, 100, 101, 101, 101), 1, FX)
    )
    assert index.at(point) == "region:b"


def test_selection_does_not_scan_distant_environment_records(monkeypatch):
    index = EnvironmentIndex()
    for identity in range(10000):
        x = identity * 100
        index.upsert(
            EnvironmentVolume(str(identity), Bounds(x, 0, 0, x + 5, 5, 0), 0, FX)
        )
    checked = 0
    original = Bounds.contains

    def contains(self, x, y, z):
        nonlocal checked
        checked += 1
        return original(self, x, y, z)

    monkeypatch.setattr(Bounds, "contains", contains)
    assert index.at(AcousticPoint(2, 2, 0, "floor:0")) == "0"
    assert checked <= 2
