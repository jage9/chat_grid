"""Compose property metadata defaults without importing catalogs or item plugins."""

from collections.abc import Mapping


def merge_property_metadata(
    *sources: Mapping[str, Mapping[str, object]],
) -> dict[str, dict[str, object]]:
    """Merge defaults per field in source order; later authored properties win."""
    result: dict[str, dict[str, object]] = {}
    for source in sources:
        for key, metadata in source.items():
            result.setdefault(key, {}).update(metadata)
    return result
