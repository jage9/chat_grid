"""World Builder stores and explicit effects supplied by application composition."""

from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass

from ..ambiance_service import AmbianceService
from ..channel_service import ChannelService
from ..client import ClientConnection, RateLimitName
from ..delivery import Delivery
from ..door_runtime import DoorRuntime
from ..elevator_runtime import ElevatorRuntime
from ..elevator_service import ElevatorService
from ..incline_service import InclineService
from ..platform_service import PlatformService
from ..protocol_models.items import WorldItem
from ..protocol_models.spaces import WallStructure
from ..region_service import RegionService
from ..sound_library import SoundLibrary
from ..structure_service import StructureService
from ..travelator_service import TravelatorService


@dataclass(frozen=True)
class BuilderServices:
    """Resolve live stores after restore; callbacks retain cross-domain coordination."""

    delivery: Delivery
    platform_service: PlatformService
    structure_service: StructureService
    region_service: RegionService
    channel_service: ChannelService
    ambiance_service: AmbianceService
    travelator_service: TravelatorService
    incline_service: InclineService
    elevator_service: ElevatorService
    elevator_runtime: ElevatorRuntime
    sound_library: SoundLibrary
    door_runtime: DoorRuntime
    grid_size: int
    clients: Callable[[], Iterable[ClientConnection]]
    items: Callable[[], Mapping[str, WorldItem]]
    resting_positions: Callable[[], Mapping[str, tuple[int, int, int]]]
    validate_item_placement: Callable[[WorldItem, PlatformService], bool]
    active_teleports: Callable[[], bool]
    can_edit: Callable[[ClientConnection, str], bool]
    consume: Callable[[ClientConnection, RateLimitName], bool]
    save: Callable[[], None]
    persist_position: Callable[[ClientConnection], None]
    sync_carried: Callable[[ClientConnection], Awaitable[None]]
    publish_wall: Callable[[WallStructure], Awaitable[None]]
