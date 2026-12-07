"""Widget dimension display from canonical inclusive geometry."""

from ....item_geometry import ITEM_DIMENSIONS, item_bounds
from ....protocol_models.items import WorldItem


def project_display(item: WorldItem) -> dict[str, str]:
    """Project the three authored spans independently of item runtime state."""
    bounds = item_bounds(item)
    return {
        name: str(end - start + 1)
        for (name, _, _), start, end in zip(ITEM_DIMENSIONS, bounds[:3], bounds[3:])
    }
