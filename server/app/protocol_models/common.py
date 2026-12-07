"""Common packet and data contracts."""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias
from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, StrictInt, ValidateAs
from .. import wire_metadata as metadata


ItemEditorValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ItemEditorValue, lambda value: value)
]


WorldConfig: TypeAlias = Annotated[
    dict, ValidateAs(metadata.WorldConfig, lambda value: value)
]


ServerInfo: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ServerInfo, lambda value: value)
]


SessionAuth: TypeAlias = Annotated[
    dict, ValidateAs(metadata.SessionAuth, lambda value: value)
]


UiDefinitions: TypeAlias = Annotated[
    dict, ValidateAs(metadata.UiDefinitions, lambda value: value)
]


EffectRow: TypeAlias = Annotated[
    dict, ValidateAs(metadata.EffectRow, lambda value: value)
]


PublicSound: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PublicSound, lambda value: value)
]


Action: TypeAlias = Annotated[dict, ValidateAs(metadata.Action, lambda value: value)]


MenuAction: TypeAlias = Annotated[
    dict, ValidateAs(metadata.MenuAction, lambda value: value)
]


BuilderField: TypeAlias = Annotated[
    dict, ValidateAs(metadata.BuilderField, lambda value: value)
]


PlacementField: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PlacementField, lambda value: value)
]


CheckpointUi: TypeAlias = Annotated[
    dict, ValidateAs(metadata.CheckpointUi, lambda value: value)
]


AuthPolicy: TypeAlias = Annotated[
    dict, ValidateAs(metadata.AuthPolicy, lambda value: value)
]


DoorTarget: TypeAlias = Annotated[
    dict, ValidateAs(metadata.DoorTarget, lambda value: value)
]


Position: TypeAlias = Annotated[
    dict, ValidateAs(metadata.Position, lambda value: value)
]


Offset: TypeAlias = Annotated[dict, ValidateAs(metadata.Offset, lambda value: value)]


EditorValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.EditorValue, lambda value: value)
]


InspectValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.InspectValue, lambda value: value)
]


ElevatorControls: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ElevatorControls, lambda value: value)
]


PinPolicy: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PinPolicy, lambda value: value)
]


PlatformDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PlatformDraft, lambda value: value)
]


TravelatorDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.TravelatorDraft, lambda value: value)
]


InclineDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.InclineDraft, lambda value: value)
]


COORDINATE_LIMIT = 1_000_000


CHECKPOINT_LABEL_MAX_LENGTH = 100


LIVEKIT_UNAVAILABLE_MESSAGE = "Voice is unavailable on this grid."


WorldCoordinate: TypeAlias = Annotated[
    StrictInt, Field(ge=-COORDINATE_LIMIT, le=COORDINATE_LIMIT)
]


DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE = 0.10


DEFAULT_TRAVEL_TIME_MS = 200


TravelTimeMs: TypeAlias = Annotated[StrictInt, Field(ge=100, le=1000)]


TravelatorSecondsPerSquare: TypeAlias = Annotated[
    FiniteFloat, Field(strict=True, ge=0.05, le=1, multiple_of=0.01)
]


CardinalDirection: TypeAlias = Literal["north", "east", "south", "west"]


CARDINAL_VECTORS: dict[str, tuple[int, int]] = {
    "north": (0, 1),
    "east": (1, 0),
    "south": (0, -1),
    "west": (-1, 0),
}


RelativePropertyOperation: TypeAlias = Literal["previous", "next", "pageUp", "pageDown"]


FacingDeg: TypeAlias = Literal[0, 45, 90, 135, 180, 225, 270, 315]


class BasePacket(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str


CommandAccess = dict[str, Literal[True] | str]


TextCommand = Literal["editNickname", "openChat", "openPrivateChat"]


class BuilderProjection(BaseModel):
    """Current server-owned editor fields and an opaque entity revision."""

    revision: str
    fields: list[BuilderField]
