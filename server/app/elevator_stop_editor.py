"""Project and apply the elevator stop list through the shared ordered-list editor.

The stop list reuses the effects editor's screen and packets: a list page of
stops in travel order, and a page per stop with its X, Y and Z, Bypass, Move
up, Move down and Remove. Every edit is a whole elevator candidate, so
the model, the shared-stop check and the busy guard all apply.
"""

from __future__ import annotations

from collections.abc import Callable
from math import hypot
from typing import TYPE_CHECKING
import uuid

from .protocol_models.common import COORDINATE_LIMIT
from .protocol_models.spaces import MAX_ELEVATOR_STOPS, Elevator, ElevatorStop
from .ordered_list import (
    MOVE_LABELS,
    STEPS,
    entry_actions,
    entry_index,
    from_list,
    list_result,
    move,
    move_controls,
    number_actions,
)
from .property_controls import resolve_adjustment, stepped_number

if TYPE_CHECKING:
    from .client import ClientConnection
    from .protocol_models.effects import EffectEditorPacket
    from .server import SignalingServer

AXES = ("x", "y", "z")
RANGE: dict[str, float] = {"min": -COORDINATE_LIMIT, "max": COORDINATE_LIMIT, "step": 1}
COORDINATE: dict[str, object] = {"valueType": "number", "range": RANGE}


AXIS_HELP = {
    "x": "Move this stop east or west.",
    "y": "Move this stop north or south.",
    "z": "Raise or lower this stop.",
}


def menu(
    elevator: Elevator, page: str, name: Callable[[ElevatorStop], str]
) -> list[dict[str, object]]:
    """Offer the rows that apply to this stop list and page."""
    rows: list[dict[str, object]] = []

    def row(action: str, label: str, help_text: str, **keys: object) -> None:
        rows.append(dict(id=action, label=label, tooltip=help_text, **keys))

    stops = elevator.stops
    if page == "chain":
        for index, stop in enumerate(stops):
            label = f"{index + 1}. {name(stop)}, {stop.x}, {stop.y}, {stop.z}"
            row(
                f"open:{index}",
                label + (", bypassed" if stop.bypass else ""),
                "Open this stop to rename it, move it, change its order or make it a waypoint.",
            )
        if len(stops) < MAX_ELEVATOR_STOPS:
            row(
                "add",
                "Add stop",
                "Add a stop where you stand, at the end of the route. The car travels to it in a straight line from the stop before.",
            )
    else:
        index = _index(stops, page)
        stop = stops[index]
        row(
            "name",
            f"Name, {stop.name or 'none'}",
            "Announce this stop by a name such as Lobby. Leave it empty to use the floor's name.",
            valueType="text",
            name="Name",
            value=stop.name,
            displayValue=stop.name or "none",
            maxLength=100,
            edit="name:set",
        )
        for axis in AXES:
            value = getattr(stop, axis)
            row(
                axis,
                f"{axis.upper()}, {value}",
                AXIS_HELP[axis],
                **COORDINATE,
                name=axis.upper(),
                value=value,
                displayValue=str(value),
                **number_actions(axis),
            )
        row(
            "bypass",
            "Serve" if stop.bypass else "Bypass",
            "Let riders call the car here and choose this stop again."
            if stop.bypass
            else "Make this stop a waypoint the car passes without stopping.",
        )
        for direction, label, tooltip in move_controls(
            index,
            len(stops),
            "Visit this stop before the previous one.",
            "Visit this stop after the next one.",
        ):
            row(direction, label, tooltip)
        row(
            "remove",
            "Remove stop",
            "Remove this stop. The car then travels straight between the stops on either side.",
        )
    for entry in rows:
        selected = (
            str(entry["id"]).split(":", 1)[1]
            if page == "chain" and str(entry["id"]).startswith("open:")
            else page
        )
        actions: list[dict[str, str]] = []
        if selected.isascii() and selected.isdecimal():
            if page == "chain":
                actions.append(
                    dict(
                        id="controls",
                        label="Edit",
                        tooltip="Edit this stop's name, position and order.",
                        page="chain",
                        action=str(entry["id"]),
                    )
                )
            index = int(selected)
            actions.extend(
                entry_actions(
                    index,
                    len(stops),
                    selected,
                    (
                        (action, label, label)
                        for action, label in (
                            ("bypass", "Serve" if stops[index].bypass else "Bypass"),
                            *MOVE_LABELS.items(),
                            ("remove", "Remove stop"),
                        )
                    ),
                    on_list=page == "chain",
                )
            )
        elif page == "chain":
            actions.append(
                dict(
                    id=str(entry["id"]),
                    label=str(entry["label"]),
                    tooltip=str(entry["tooltip"]),
                    page=page,
                    action=str(entry["id"]),
                )
            )
        entry["contextActions"] = actions
    return rows


def change(
    elevator: Elevator,
    page: str,
    action: str,
    value: float | str | None,
    here: tuple[int, int, int],
) -> tuple[list[ElevatorStop], str]:
    """Recheck the offered action and return the new stops and page."""
    stops = [stop.model_copy() for stop in elevator.stops]
    if not action:
        if page != "chain":
            _index(stops, page)
        return stops, page
    if action.startswith("open:"):
        if page != "chain":
            raise ValueError("That stop action is no longer available.")
        return stops, str(_index(stops, action.split(":", 1)[1]))
    if action == "add":
        if page != "chain" or len(stops) >= MAX_ELEVATOR_STOPS:
            raise ValueError("No more stops can be added.")
        x, y, z = here
        stops.append(ElevatorStop(id=uuid.uuid4().hex[:12], x=x, y=y, z=z))
        return stops, "chain"
    index = _index(stops, page)
    stop = stops[index]
    if action == "remove":
        if len(stops) == 1:
            raise ValueError(
                "An elevator keeps at least one stop. Delete the elevator instead."
            )
        stops.pop(index)
        return stops, "chain"
    if action in STEPS:
        return stops, str(move(stops, index, action))
    if action == "bypass":
        stop.bypass = not stop.bypass
        return stops, page
    if action == "name:set":
        if not isinstance(value, str):
            raise ValueError("Enter a name, or leave it empty.")
        stop.name = value.strip()[:100]
        return stops, page
    axis, _, operation = action.partition(":")
    if axis not in AXES or operation not in {
        "set",
        "previous",
        "next",
        "pageUp",
        "pageDown",
    }:
        raise ValueError("That stop action is no longer available.")
    current = getattr(stop, axis)
    if operation == "set":
        if not isinstance(value, (int, float)):
            raise ValueError("Enter a whole number.")
        if value != int(value):
            raise ValueError("Enter a whole number.")
        number = stepped_number(value, RANGE)
    else:
        adjusted = resolve_adjustment(current, COORDINATE, operation, clamp=True)
        if isinstance(adjusted, (str, bool)):
            raise ValueError("Enter a whole number.")
        number = adjusted
    setattr(stop, axis, int(number))
    return stops, page


def parked(elevator: Elevator, stops: list[ElevatorStop]) -> str:
    """The landing after an edit: the same stop, or the nearest where it was."""
    if any(stop.id == elevator.landingStopId for stop in stops):
        return elevator.landingStopId
    old = elevator.landing
    return min(
        stops, key=lambda s: (hypot(s.x - old.x, s.y - old.y, s.z - old.z), s.z)
    ).id


def _index(stops: list[ElevatorStop], page: str) -> int:
    return entry_index(page, len(stops), "This stop is no longer available.")


async def _apply(
    server: SignalingServer,
    actor: ClientConnection,
    elevator: Elevator,
    packet: EffectEditorPacket,
) -> tuple[Elevator, str]:
    """Apply one action, returning the stored elevator and the page to show."""
    from .elevator_authoring import candidate

    value = packet.text if packet.action == "name:set" else packet.value
    stops, page = change(
        elevator, packet.page, packet.action, value, (actor.x, actor.y, actor.z)
    )
    if not packet.action or packet.action.startswith("open:"):
        return elevator, page
    if not server._consume_rate_limit(actor, "item_updates"):
        raise ValueError("Wait a moment before changing stops again.")
    edited = candidate(
        {
            **elevator.model_dump(exclude={"live"}),
            "stops": [s.model_dump() for s in stops],
            "landingStopId": parked(elevator, stops),
        }
    )
    server.elevator_runtime.guard(elevator, edited)
    elevator = server.elevator_service.update(
        elevator.id, edited.model_dump(exclude={"id", "live"})
    )
    server._request_state_save()
    await server.delivery.broadcast(server.elevator_runtime.upsert_packet(elevator))
    return elevator, page


async def handle(
    server: SignalingServer, actor: ClientConnection, packet: EffectEditorPacket
) -> None:
    """Apply one current, authorized stop edit and return the editor page."""
    from .builder_authoring import revision
    from .protocol_models.effects import EffectEditorResultPacket

    reply: dict = dict(
        type="effect_editor_result",
        requestId=packet.requestId,
        ok=False,
        message="",
        page="chain",
        title="Stops",
        revision="",
        rows=[],
        chain=[],
    )
    try:
        if not actor.world_ready or not actor.authenticated:
            raise ValueError("Connect to the grid to edit elevator stops.")
        elevator = server.elevator_service.elevators.get(packet.targetId)
        if elevator is None or not server._client_has_permission(
            actor, "world.structure.edit"
        ):
            raise ValueError("This elevator is no longer editable.")
        action, on_list = from_list(packet.action)
        packet = packet.model_copy(update={"action": action})
        page = packet.page
        if packet.action and packet.revision != revision(elevator):
            reply["message"] = "Stops changed. Review and retry."
            page = "chain"
        else:
            try:
                elevator, page = await _apply(server, actor, elevator, packet)
            except ValueError as exc:
                # A refused edit keeps the editor open on the same page.
                reply["message"] = str(exc).removeprefix("Value error, ")
                if page != "chain":
                    try:
                        _index(elevator.stops, page)
                    except ValueError:
                        page = "chain"
        name = server.elevator_runtime._short_name
        page, selected = list_result(page, on_list)
        reply.update(
            ok=True,
            rows=menu(elevator, page, name),
            page=page,
            selectedId=selected,
            title="Stops" if page == "chain" else f"Stop {int(page) + 1}",
            revision=revision(elevator),
        )
    except (ValueError, IndexError) as exc:
        reply["message"] = str(exc)
    await server.delivery.send(
        actor,
        EffectEditorResultPacket.model_validate(reply).model_dump(
            mode="json", exclude_none=True
        ),
    )
