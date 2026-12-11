"""Project and apply shared effect menus for world sources, environments and local voice."""

from __future__ import annotations

from typing import TYPE_CHECKING
import hashlib
import json
from pathlib import Path

from .builder_authoring import revision
from .builder_list import with_list_entry
from .item_editor import editor_fields
from .ordered_list import (
    STEPS,
    entry_actions,
    entry_index,
    from_list,
    list_result,
    move,
    move_controls,
    number_actions,
)
from .protocol_models.audio import EffectStage
from .protocol_models.builder import AmbianceUpsertPacket
from .protocol_models.effects import EffectEditorPacket, EffectEditorResultPacket
from .rectangle_editor import public_entity
from .protocol_models.builder import PlatformUpsertPacket, RegionUpsertPacket
from .protocol_models.spaces import Platform, NamedRegion
from .property_controls import resolve_adjustment, stepped_number

if TYPE_CHECKING:
    from .client import ClientConnection
    from .server import SignalingServer

PRESETS = {
    preset["id"]: preset
    for preset in json.loads(
        Path(__file__).with_name("effect_presets.json").read_text()
    )
}


def _effect_help(preset: dict, voice: bool) -> str:
    if voice and preset["id"] == "delay":
        return "Play your voice after a fixed delay."
    return preset["description"]


def _control(stage: EffectStage, key: str) -> tuple[float, dict]:
    """Expose delay in milliseconds while retaining saved normalized stage levels."""
    scale = (10 if key == "value" else 0.1) if stage.effect == "delay" else 1
    return round(getattr(stage, key) * scale, 8), {
        "valueType": "number",
        "range": {
            "min": 0,
            "max": 100 * scale,
            "step": 0.01 if stage.effect == "delay" else 1,
        },
    }


def _display(stage: EffectStage, key: str) -> str:
    """Format the same accepted value for a control and its chain summary."""
    value = getattr(stage, key)
    if stage.effect == "delay":
        ms, _ = _control(stage, key)
        unit = "millisecond" if ms == 1 else "milliseconds"
        return f"{ms:g} {unit}" + (" per square" if key == "amount" else "")
    if key == "value" and stage.effect in {"ring_modulation", "wah", "tremolo"}:
        base = 20 if stage.effect == "ring_modulation" else 0.25
        return f"{value:g} percent, {base * 2 ** (6 * value / 100):.2f} Hz"
    return f"{value:g} percent"


def menu(
    chain: list[EffectStage], page: str, voice: bool = False, *, context: bool = True
) -> list[dict[str, object]]:
    """Offer only actions that apply to this chain and selected stage."""
    rows: list[dict[str, object]] = []

    def row(action: str, label: str, help_text: str, **keys: object) -> None:
        rows.append(dict(id=action, label=label, tooltip=help_text, **keys))

    if page == "chain":
        for index, stage in enumerate(chain):
            preset = PRESETS[stage.effect]
            values = [f"{preset['primary']}, {_display(stage, 'value')}"]
            if preset["secondary"] and not (voice and stage.effect == "delay"):
                values.append(f"{preset['secondary']}, {_display(stage, 'amount')}")
            label = ", ".join(
                [preset["label"], *values, *(["bypassed"] if stage.bypass else [])]
            )
            row(f"open:{index}", f"{index + 1}. {label}", _effect_help(preset, voice))
        if len(chain) < 12:
            row(
                "open:add",
                "Add effect",
                "Choose an effect to add at the end of the chain.",
            )
    elif page == "add":
        for key, preset in PRESETS.items():
            name = preset["label"]
            row(f"add:{key}", name, _effect_help(preset, voice))
    else:
        index = entry_index(page, len(chain), "This effect is no longer available.")
        stage = chain[index]
        preset = PRESETS[stage.effect]
        primary, secondary = preset["primary"], preset["secondary"]
        if voice and stage.effect == "delay":
            secondary = ""
        for key, label in (("value", primary), ("amount", secondary)):
            if label:
                value, metadata = _control(stage, key)
                display = _display(stage, key)
                row(
                    key,
                    f"{label}, {display}",
                    preset["primaryHelp" if key == "value" else "secondaryHelp"],
                    **metadata,
                    name=f"{label} ({'ms' if stage.effect == 'delay' else 'percent'})",
                    value=value,
                    displayValue=display,
                    **number_actions(key),
                    **(
                        {
                            "shortcutUp": f"{key}:shortcutNext",
                            "shortcutDown": f"{key}:shortcutPrevious",
                        }
                        if voice and key == "value"
                        else {}
                    ),
                )
        row(
            "bypass",
            "Enable" if stage.bypass else "Bypass",
            "Apply this effect again with its saved settings."
            if stage.bypass
            else "Skip this effect while keeping its settings and position.",
        )
        for direction, label, tooltip in move_controls(
            index,
            len(chain),
            "Apply this effect before the previous effect.",
            "Apply this effect after the next effect.",
        ):
            row(direction, label, tooltip)
        row("remove", "Remove effect", "Remove this effect from the chain.")
    if context:
        for entry in rows:
            actions: list[dict[str, str]] = [
                dict(
                    id="preview",
                    label="Preview",
                    tooltip="Start or stop a private preview.",
                )
            ]
            selected_page = (
                str(entry["id"]).split(":", 1)[1]
                if page == "chain" and str(entry["id"]).startswith("open:")
                else page
            )
            if selected_page.isascii() and selected_page.isdecimal():
                if page == "chain":
                    actions.append(
                        dict(
                            id="controls",
                            label="Open controls",
                            tooltip="Edit this effect's properties.",
                            page="chain",
                            action=str(entry["id"]),
                        )
                    )
                actions.extend(
                    entry_actions(
                        int(selected_page),
                        len(chain),
                        selected_page,
                        (
                            (str(c["id"]), str(c["label"]), str(c["tooltip"]))
                            for c in menu(chain, selected_page, voice, context=False)
                            if c["id"] in {"bypass", *STEPS, "remove"}
                        ),
                        on_list=page == "chain",
                    )
                )
            elif page in {"chain", "add"}:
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
    chain: list[EffectStage],
    page: str,
    action: str,
    voice: bool = False,
    value: float | None = None,
) -> str:
    """Recheck the offered operation and return the resulting menu page."""
    if not action:
        menu(chain, page, voice)
        return page
    offered = {
        v
        for row in menu(chain, page, voice)
        for k, v in row.items()
        if k
        in (
            "id",
            "edit",
            "left",
            "right",
            "pageUp",
            "pageDown",
            "shortcutUp",
            "shortcutDown",
        )
        and (k != "id" or "left" not in row)
    }
    if action not in offered:
        raise ValueError("That effect action is no longer available.")
    if action.startswith("open:"):
        return action.split(":")[1]
    if action.startswith("add:"):
        if len(chain) >= 12:
            raise ValueError("The effect chain is full.")
        effect = action.split(":")[1]
        chain.append(
            EffectStage.model_validate(
                {
                    "effect": effect,
                    **({"value": 2, "amount": 0} if effect == "delay" else {}),
                }
            )
        )
        return str(len(chain) - 1)
    index = int(page)
    stage = chain[index]
    if action == "remove":
        chain.pop(index)
        return "chain"
    if action in STEPS:
        return str(move(chain, index, action))
    if action == "bypass":
        stage.bypass = not stage.bypass
    elif ":" in action:
        key, operation = action.split(":")
        current, metadata = _control(stage, key)
        accepted: str | bool | int | float
        if operation in {"shortcutNext", "shortcutPrevious"}:
            shortcut_scale = 10 if stage.effect == "delay" else 1
            metadata["range"].update(step=5 * shortcut_scale, anchor=current)
            operation = "next" if operation == "shortcutNext" else "previous"
        if operation == "set":
            if value is None:
                raise ValueError("Enter a number for this field.")
            accepted = stepped_number(value, metadata["range"])
        else:
            accepted = resolve_adjustment(current, metadata, operation, clamp=True)
        scale = (10 if key == "value" else 0.1) if stage.effect == "delay" else 1
        setattr(stage, key, round(float(accepted) / scale, 8))
    return page


async def handle(
    server: SignalingServer, actor: ClientConnection, packet: EffectEditorPacket
) -> None:
    """Apply only current, authorized edits and return server-ordered controls."""
    if packet.target == "elevator_stops":
        from .elevator_stop_editor import handle as handle_stops

        await handle_stops(server, actor, packet)
        return
    reply: dict = dict(
        type="effect_editor_result",
        requestId=packet.requestId,
        ok=False,
        message="",
        page="chain",
        title="Effects",
        revision="",
        rows=[],
        chain=[],
    )
    try:
        if not actor.world_ready or not actor.authenticated:
            raise ValueError("Connect to the grid to edit effects.")
        item = None
        ambiance = None
        elevator = None
        environment: Platform | NamedRegion | None = None
        if packet.target == "item":
            item = server.items.get(packet.targetId)
            if (
                not item
                or item.carrierId not in (None, actor.id)
                or not server.item_runtime._item_permission(actor, item, "edit")
                or not any(row["id"] == "emitEffects" for row in editor_fields(item))
            ):
                raise ValueError("This item's effects are no longer editable.")
            chain = [
                EffectStage.model_validate(s)
                for s in item.params.get("emitEffects", [])
            ]
            token = str(item.version)
        elif packet.target in {"platform", "region"}:
            is_platform = packet.target == "platform"
            collection = (
                server.platform_service.platforms
                if is_platform
                else server.region_service.regions
            )
            permission = (
                "world.platform.edit" if is_platform else "world.structure.edit"
            )
            environment = collection.get(packet.targetId)
            if environment is None or not server._client_has_permission(
                actor, permission
            ):
                raise ValueError("This environment is no longer editable.")
            chain = [stage.model_copy() for stage in environment.effects]
            token = revision(environment)
        elif packet.target in {"elevator", "elevator_outside"}:
            elevator = server.elevator_service.elevators.get(packet.targetId)
            if elevator is None or not server._client_has_permission(
                actor, "world.structure.edit"
            ):
                raise ValueError("This elevator is no longer editable.")
            elevator_field = (
                "outsideEmitEffects"
                if packet.target == "elevator_outside"
                else "emitEffects"
            )
            chain = [s.model_copy() for s in getattr(elevator, elevator_field)]
            token = revision(elevator)
        elif packet.target == "ambiance":
            ambiance = server.ambiance_service.ambiances.get(packet.targetId)
            if not ambiance or not server._client_has_permission(
                actor, "world.structure.edit"
            ):
                raise ValueError("This ambiance is no longer editable.")
            chain = [s.model_copy() for s in ambiance.effects]
            token = revision(ambiance)
        else:
            chain = packet.voice
            token = _chain_revision(chain)
        action, on_list = from_list(packet.action)
        packet = packet.model_copy(update={"action": action})
        page = packet.page
        quick_voice_adjustment = packet.target == "voice" and packet.action in {
            "value:shortcutNext",
            "value:shortcutPrevious",
        }
        edits = bool(packet.action and not packet.action.startswith("open:"))
        if packet.action and packet.revision != token and not quick_voice_adjustment:
            reply["message"] = "Effects changed. Review and retry."
            page = "chain"
        else:
            if edits and not server._consume_rate_limit(actor, "item_updates"):
                raise ValueError("Wait a moment before adjusting effects again.")
            try:
                page = change(
                    chain, page, packet.action, packet.target == "voice", packet.value
                )
            except ValueError as exc:
                if str(exc) != "End of range.":
                    raise
                reply["message"] = str(exc)
                edits = False
            if edits:
                if item:
                    item.params["emitEffects"] = [s.model_dump() for s in chain]
                    item.updatedAt = server.item_service.now_ms()
                    item.updatedBy, item.updatedByName = (
                        server.item_runtime._item_updated_actor(actor)
                    )
                    item.version += 1
                    token = str(item.version)
                    server._request_state_save()
                    await server.item_runtime.broadcast_item(item)
                elif environment is not None:
                    environment.effects = chain
                    token = revision(environment)
                    server._request_state_save()
                    if isinstance(environment, Platform):
                        await server.delivery.broadcast(
                            PlatformUpsertPacket(
                                type="platform_upsert",
                                platform=public_entity(server, environment),
                            )
                        )
                    else:
                        await server.delivery.broadcast(
                            RegionUpsertPacket(
                                type="region_upsert",
                                region=public_entity(server, environment),
                            )
                        )
                elif elevator is not None:
                    elevator = server.elevator_service.update(
                        elevator.id, {elevator_field: [s.model_dump() for s in chain]}
                    )
                    token = revision(elevator)
                    server._request_state_save()
                    await server.delivery.broadcast(
                        server.elevator_runtime.upsert_packet(elevator)
                    )
                elif ambiance:
                    ambiance.effects = chain
                    token = revision(ambiance)
                    server._request_state_save()
                    await server.delivery.broadcast(
                        AmbianceUpsertPacket(
                            type="ambiance_upsert", ambiance=with_list_entry(ambiance)
                        )
                    )
                else:
                    token = _chain_revision(chain)
        page, selected = list_result(page, on_list)
        title = (
            "Add effect"
            if page == "add"
            else "Effects"
            if page == "chain"
            else PRESETS[chain[int(page)].effect]["label"]
        )
        reply.update(
            ok=True,
            rows=menu(chain, page, packet.target == "voice"),
            page=page,
            selectedId=selected,
            title=title,
            revision=token,
            chain=[s.model_dump() for s in chain],
        )
    except (ValueError, IndexError) as exc:
        reply["message"] = str(exc)
    await server.delivery.send(
        actor,
        EffectEditorResultPacket.model_validate(reply).model_dump(
            mode="json", exclude_none=True
        ),
    )


def _chain_revision(chain: list[EffectStage]) -> str:
    return hashlib.sha256(
        json.dumps([s.model_dump() for s in chain]).encode()
    ).hexdigest()
