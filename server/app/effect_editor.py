"""Project and apply live effect menus for world emitters and local voice preferences."""

from __future__ import annotations

from typing import TYPE_CHECKING
import hashlib
import json
from pathlib import Path

from .builder_authoring import revision
from .builder_list import with_sort_key
from .item_editor import editor_fields
from .models import AmbianceUpsertPacket, EffectEditorPacket, EffectStage

if TYPE_CHECKING:
    from .client import ClientConnection
    from .server import SignalingServer

PRESETS = {
    preset["id"]: preset
    for preset in json.loads(
        Path(__file__).with_name("effect_presets.json").read_text()
    )
}


def menu(
    chain: list[EffectStage], page: str, voice: bool = False
) -> list[dict[str, str]]:
    """Offer only actions that apply to this chain and selected stage."""
    rows: list[dict[str, str]] = []

    def row(action: str, label: str, help_text: str, **keys: str) -> None:
        rows.append(dict(id=action, label=label, tooltip=help_text, **keys))

    if page == "chain":
        for index, stage in enumerate(chain):
            label = PRESETS[stage.effect]["label"] + (
                ", bypassed" if stage.bypass else ""
            )
            row(
                f"open:{index}", f"{index + 1}. {label}", "Open this effect's controls."
            )
        if len(chain) < 12:
            row(
                "open:add",
                "Add effect",
                "Choose an effect to add at the end of the chain.",
            )
    elif page == "add":
        for key, preset in PRESETS.items():
            name = preset["label"]
            row(f"add:{key}", name, f"Add {name} to the end of the chain.")
    else:
        if not page.isascii() or not page.isdecimal() or int(page) >= len(chain):
            raise ValueError("This effect is no longer available.")
        index = int(page)
        stage = chain[index]
        preset = PRESETS[stage.effect]
        primary, secondary = preset["primary"], preset["secondary"]
        if voice and stage.effect == "delay":
            secondary = ""
        for key, label in (("value", primary), ("amount", secondary)):
            if label:
                value = getattr(stage, key)
                display = f"{value:g} percent"
                if key == "value" and stage.effect in {
                    "ring_modulation",
                    "wah",
                    "tremolo",
                }:
                    base = 20 if stage.effect == "ring_modulation" else 0.25
                    display = f"{base * 2 ** (6 * value / 100):.2f} Hz"
                if stage.effect == "delay":
                    ms = value * 10 if key == "value" else value / 10
                    unit = "millisecond" if ms == 1 else "milliseconds"
                    display = f"{ms:g} {unit}" + (
                        " per square" if key == "amount" else ""
                    )
                row(
                    key,
                    f"{label}, {display}",
                    "Use Left or Right to adjust, or use the page keys for a larger change.",
                    left=f"{key}:-1",
                    right=f"{key}:1",
                    pageUp=f"{key}:10",
                    pageDown=f"{key}:-10",
                )
        row(
            "bypass",
            "Enable" if stage.bypass else "Bypass",
            "Toggle this effect in the chain.",
        )
        if index:
            row(
                "earlier",
                "Move earlier",
                "Apply this effect before the previous effect.",
            )
        if index + 1 < len(chain):
            row("later", "Move later", "Apply this effect after the next effect.")
        row("remove", "Remove effect", "Remove this effect from the chain.")
    return rows


def change(
    chain: list[EffectStage], page: str, action: str, voice: bool = False
) -> str:
    """Recheck the offered operation and return the resulting menu page."""
    if not action:
        menu(chain, page, voice)
        return page
    offered = {
        v
        for row in menu(chain, page, voice)
        for k, v in row.items()
        if k not in ("label", "tooltip") and (k != "id" or "left" not in row)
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
    if action in {"earlier", "later"}:
        target = index + (-1 if action == "earlier" else 1)
        chain.insert(target, chain.pop(index))
        return str(target)
    if action == "bypass":
        stage.bypass = not stage.bypass
    elif ":" in action:
        key, delta = action.split(":")
        setattr(stage, key, max(0.0, min(100.0, getattr(stage, key) + int(delta))))
    return page


async def handle(
    server: SignalingServer, actor: ClientConnection, packet: EffectEditorPacket
) -> None:
    """Apply only current, authorized edits and return server-ordered controls."""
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
        page = packet.page
        edits = bool(packet.action and not packet.action.startswith("open:"))
        if packet.action and packet.revision != token:
            reply["message"] = "Effects changed. Review the current chain."
            page = "chain"
        else:
            if edits and not server._consume_rate_limit(actor, "item_updates"):
                raise ValueError("Wait a moment before adjusting effects again.")
            page = change(chain, page, packet.action, packet.target == "voice")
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
                elif ambiance:
                    ambiance.effects = chain
                    token = revision(ambiance)
                    server._request_state_save()
                    await server.delivery.broadcast(
                        AmbianceUpsertPacket(
                            type="ambiance_upsert", ambiance=with_sort_key(ambiance)
                        )
                    )
                else:
                    token = _chain_revision(chain)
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
            title=title,
            revision=token,
            chain=[s.model_dump() for s in chain],
        )
    except (ValueError, IndexError) as exc:
        reply["message"] = str(exc)
    await server.delivery.send(actor, reply)


def _chain_revision(chain: list[EffectStage]) -> str:
    return hashlib.sha256(
        json.dumps([s.model_dump() for s in chain]).encode()
    ).hexdigest()
