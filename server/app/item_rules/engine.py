"""Run item rules on the server when their triggers happen."""

from __future__ import annotations

import asyncio
import json
from contextlib import AbstractAsyncContextManager
from collections import deque
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping
from typing import TYPE_CHECKING, Any

from ..item_editor import editor_fields, switch_fields
import math
import zlib

from ..item_geometry import item_bounds, item_occupies_cell, list_item_point
from ..item_text import MAX_RENDERED_LENGTH, is_placeholder, render
from ..items.destination_capability import format_destination, parse_destination
from ..runtime_tasks import RuntimeTasks
from ..inventory import InventoryPlan
from .model import (
    MAX_TEXT_VARIABLE,
    label_index,
    PRESET_AUTHOR,
    case_collisions,
    coerce,
    current_values,
    find_declaration,
    rule_parts,
)
from .prompts import RulePrompts
from .kinds.conditions import VARIABLE_REFERENCE
from .registry import RULE_KINDS, RuleContext
from .targets import item_match, item_reference, recipient
from .selection import choose, cycle
from ..world_audio_sources import item_audio_source
from ..world_events import WorldEvent

if TYPE_CHECKING:
    from ..client import ClientConnection
    from ..item_runtime import ItemRuntime
    from ..protocol_models.items import WorldItem
    from ..world_gate import WorldMutationGate

ITEM_BUDGET = 10
# Actions one firing runs between accepted answers before it stops.
UNATTENDED_ACTIONS = 500
# The most recent trace lines a firing keeps; a long game drops the oldest.
TRACE_LINES = 50
STEP_TRIGGERS = frozenset({"stepped_on", "stepped_off", "came_in_range", "left_range"})
RANGE_TRIGGERS = frozenset({"came_in_range", "left_range"})
# Squares per side of an index chunk.
STEP_CHUNK = 16
ITEM_BUDGET_WINDOW_MS = 10_000
# Checking conditions is cheap but not free; bound it apart from real firings.
EVALUATION_BUDGET = 100


def _format(value: object) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class _Trace(list[str]):
    """A firing's trace that keeps only its latest `limit` lines and counts the rest.

    An interactive loop can run for as long as a player answers, so neither the
    memory it holds nor the lines sent when it ends may grow with its length.
    """

    def __init__(self, limit: int) -> None:
        super().__init__()
        self.limit, self.omitted = limit, 0

    def append(self, line: str) -> None:
        super().append(line)
        if len(self) > self.limit:
            del self[0]
            self.omitted += 1

    def lines(self) -> list[str]:
        """The kept lines, after a count of those left out."""
        shown = list(self)
        if self.omitted:
            shown.insert(0, f"{self.omitted} earlier steps not shown.")
        return shown


class _GateHold:
    """A shared hold on the world gate that a waiting rule can let go and retake."""

    def __init__(self, gate: WorldMutationGate) -> None:
        self._gate = gate
        self._held: AbstractAsyncContextManager[None] | None = None

    async def take(self) -> None:
        held = self._gate.operation()
        await held.__aenter__()
        self._held = held

    async def drop(self) -> None:
        held, self._held = self._held, None
        if held is not None:
            await held.__aexit__(None, None, None)


class RuleEngine:
    """Check and run an item's rules for a trigger, within cooldowns and budgets.

    Each firing is an owned task keyed by its item, started after the path
    that caused it has sent its own result. Deleting the item or restoring
    the world cancels it. Before every action the firing rechecks that the
    item, the stored rule and its author's permission still hold, so later
    kinds that wait can build on the same checks.
    """

    def __init__(self, runtime: ItemRuntime) -> None:
        self.runtime = runtime
        self._cooldowns: dict[tuple[str, str], int] = {}
        self._firings: dict[str, deque[int]] = {}
        # Chunk -> ids of placed items with enabled step or range rules reaching it.
        self._step_index: dict[tuple[int, int], set[str]] | None = None
        # Chunk -> placed items whose Heard rules reach it, and items always checked:
        # grid-wide listeners and carried items, which hear from their carrier.
        self._heard_index: tuple[dict[tuple[int, int], set[str]], set[str]] | None = (
            None
        )
        # Item id -> what both indexes read from it, as of their last build.
        self._index_keys: dict[str, object] = {}
        self._evaluations: dict[str, deque[int]] = {}
        self._work = RuntimeTasks()
        self._running: set[asyncio.Task[None]] = set()
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
        self.prompts = RulePrompts(runtime)

    # Lifecycle

    async def item_removed(self, item: WorldItem) -> None:
        """Stop the item's firings and forget its cooldowns."""
        self._firings.pop(item.id, None)
        self._evaluations.pop(item.id, None)
        for key in [key for key in self._cooldowns if key[0] == item.id]:
            del self._cooldowns[key]
        await self._work.cancel(item.id)

    async def shutdown(self) -> None:
        """Stop every firing and forget all timing before a world restore."""
        self._cooldowns.clear()
        self._firings.clear()
        self._evaluations.clear()
        await self._work.close()

    async def settle(self) -> None:
        """Wait for firings already started, for callers that need their effects."""
        while self._running:
            await asyncio.wait(set(self._running))

    # Services used by rule kinds

    def items(self) -> Iterable[WorldItem]:
        """Return the live items."""
        return self.runtime.items.values()

    def now_ms(self) -> int:
        """Return the grid's clock."""
        return self.runtime.item_service.now_ms()

    def state_changed(self) -> None:
        """Save rule state with the world without changing the item's version."""
        self.runtime.request_state_save()

    @staticmethod
    def reconcile_variables(item: WorldItem) -> None:
        """Keep stored values that still fit their declarations and use defaults otherwise."""
        stored = item.ruleState.get("vars", {})
        if not stored:
            return
        for declaration in item.params.get("ruleVariables", []):
            name = declaration["name"]
            if name not in stored:
                continue
            try:
                stored[name] = coerce(declaration, stored[name])
            except ValueError:
                del stored[name]
        names = {entry["name"] for entry in item.params.get("ruleVariables", [])}
        item.ruleState["vars"] = {
            key: value for key, value in stored.items() if key in names
        }

    @staticmethod
    def declaration(item: WorldItem, name: str) -> dict[str, Any] | None:
        """Return a declared variable, or None."""
        return find_declaration(item.params.get("ruleVariables", []), name)

    @staticmethod
    def variables(item: WorldItem) -> dict[str, Any]:
        """Return each declared variable's current value."""
        return current_values(item)

    @staticmethod
    def visits(actor: ClientConnection) -> set[tuple[str, str]]:
        """Return the (item, rule) pairs this session has already triggered."""
        return actor.rule_visits

    @staticmethod
    def seen(item: WorldItem, rule_id: str) -> dict[str, int]:
        """Return saved account → time memory for one rule."""
        return item.ruleState.setdefault("seen", {}).setdefault(rule_id, {})

    def render(
        self, ctx: RuleContext, template: str, limit: int = MAX_RENDERED_LENGTH
    ) -> str:
        """Fill placeholders, including current variables."""
        values = dict(ctx.values)
        for name, value in self.variables(ctx.item).items():
            values[f"var:{name}"] = _format(value)
        return render(template, values, limit)

    async def say(
        self, ctx: RuleContext, template: str, who: str, where: str
    ) -> str | None:
        """Send rendered text to the actor, or to others or everyone in `where`.

        `where` is nearby, region or grid, resolved by the item's scoped
        delivery, which reaches each player once.
        """
        # A shown text variable, such as a sign's text, is read out in full.
        message = self.render(ctx, template, limit=MAX_TEXT_VARIABLE)
        if not message.strip():
            return "there is nothing to say."
        if who == "actor":
            if ctx.actor is None or not self._live(ctx.actor):
                return "the person has left."
            await self.runtime.send_text_to(ctx.actor, message)
            return None
        await self.runtime.send_item_text(
            ctx.item,
            message,
            exclude=ctx.actor if who == "others" else None,
            scope="everyone" if where == "grid" else where,
        )
        return None

    async def teleport(
        self, ctx: RuleContext, template: str, style: str = "fade"
    ) -> str | None:
        """Send the actor to a rendered x, y, z, telling them why when it cannot start.

        The destination is offered to later actions as {result}.
        """
        if ctx.actor is None or not self._live(ctx.actor):
            return "the person has left."
        refusal: str | None
        try:
            destination = parse_destination(self.render(ctx, template))
        except ValueError as exc:
            refusal = str(exc)
        else:
            ctx.values["result"] = format_destination(destination)
            refusal = await self.runtime.teleport_actor(ctx.actor, destination, style)
        if refusal is not None:
            await self.runtime.send_text_to(ctx.actor, refusal)
        return refusal

    async def create_items(self, ctx: RuleContext, args: dict[str, Any]) -> str | None:
        """Issue copies to the actor or selected recipient after resolving the source."""
        if ctx.actor is None or not self._live(ctx.actor):
            return "the person has left."
        inventory = self.runtime.inventory
        plan = InventoryPlan()
        source_id = item_reference(ctx, args, "source")
        receiver = recipient(ctx, args.get("recipient", "actor"))
        refusal: str | None
        if source_id is None:
            refusal = "the selected source item is no longer available."
        elif receiver is None or not self._live(receiver):
            refusal = "the selected recipient is no longer available."
        else:
            refusal = inventory.plan_issue(
                plan,
                source_id,
                receiver,
                str(ctx.rule.get("authorId", "")),
                args["destination"],
                int(args["quantity"]),
                ctx.item,
            ) or await inventory.apply(plan, notify=receiver)
        if refusal is not None:
            await self.runtime.send_text_to(
                ctx.actor, f"Nothing was created: {refusal}"
            )
        return refusal

    async def exchange_items(
        self, ctx: RuleContext, args: dict[str, Any]
    ) -> str | None:
        """Take the price and give the product in one commit, or change nothing."""
        if ctx.actor is None or not self._live(ctx.actor):
            return "the person has left."
        inventory = self.runtime.inventory
        plan = InventoryPlan()
        author = str(ctx.rule.get("authorId", ""))
        # Payment is planned first, so the delivery sees the slots it frees.
        match = item_match(ctx, args)
        product = item_reference(ctx, args, "product")
        refusal: str | None
        if match is None:
            refusal = "the selected payment item is no longer available."
        elif product is None:
            refusal = "the selected product is no longer available."
        else:
            refusal = (
                inventory.plan_take(
                    plan, ctx.actor, author, match, int(args["price"]), note=True
                )
                or inventory.plan_issue(
                    plan,
                    product,
                    ctx.actor,
                    author,
                    args["destination"],
                    int(args["quantity"]),
                    ctx.item,
                    noun="product",
                )
                or await inventory.apply(plan, notify=ctx.actor)
            )
        if refusal is not None:
            await self.runtime.send_text_to(
                ctx.actor, f"Nothing was exchanged: {refusal}"
            )
        return refusal

    async def consume_items(
        self, ctx: RuleContext, args: dict[str, Any], quantity: int
    ) -> str | None:
        """Take matching units from the actor on any trigger, all or nothing."""
        if ctx.actor is None or not self._live(ctx.actor):
            return "the person has left."
        inventory = self.runtime.inventory
        plan = InventoryPlan()
        match = item_match(ctx, args)
        refusal: str | None
        if match is None:
            refusal = "the selected item is no longer available."
        else:
            refusal = inventory.plan_take(
                plan, ctx.actor, str(ctx.rule.get("authorId", "")), match, quantity
            ) or await inventory.apply(plan, notify=ctx.actor)
        if refusal is not None:
            await self.runtime.send_text_to(ctx.actor, f"Nothing was taken: {refusal}")
        return refusal

    def sound_placeholder(self, item: WorldItem, value: str) -> str:
        """Return a sound placeholder with its declared spelling, or reject it."""
        if value.casefold() == "{result}":
            return "{result}"
        variable = VARIABLE_REFERENCE.fullmatch(value)
        if not variable:
            raise ValueError("Choose this sound from the sound library.")
        name = variable.group(1)
        entry = self.declaration(item, name)
        if entry is None:
            raise ValueError(f"Variable '{name}' is not declared.")
        if entry["valueType"] not in ("text", "list"):
            raise ValueError(
                f"Variable '{name}' must be text or a list to name a sound."
            )
        return f"{{var:{entry['name']}}}"

    async def play_sound(
        self, ctx: RuleContext, value: str, mode: str, volume: int
    ) -> str | None:
        """Resolve the current library selection and play one recording at this item."""
        library = self.runtime.host.sound_library
        value = value.strip()
        if is_placeholder(value):
            try:
                value = self.sound_placeholder(ctx.item, value)
            except ValueError as exc:
                return str(exc)
            text = self.render(ctx, value).strip()
            if not text:
                return f"{value} names no sound."
            found = library.named(text)
            if len(found) > 1:
                return f"several sounds are named {text}."
            if not found:
                return f"no sound is named {text}."
            resource = found[0]
        else:
            named = library.find(value[6:]) if value.startswith("sound:") else None
            if named is None:
                return "the sound is not in the library."
            resource = named
        urls = library.one_shot_urls(resource)
        if not urls:
            if resource.kind == "playlist":
                return f"{resource.name} has no recordings with a declared length."
            return f"{resource.name} is not an available recording."
        url = (
            choose(ctx, urls, mode, playlist_id=resource.id)
            if resource.kind == "playlist"
            else urls[0]
        )
        await self.runtime.play_item_sound(
            ctx.item, url, library.gain(f"sound:{resource.id}", volume)
        )
        return None

    async def publish_shown(self, item: WorldItem) -> None:
        """Send everyone an item's shown variables after a rule-state change.

        The authored version stays the same, so open property editors stay valid.
        """
        if any(entry.get("shown") for entry in item.params.get("ruleVariables", [])):
            await self.runtime.broadcast_item(item)

    async def change_variable(
        self, ctx: RuleContext, name: str, operation: str, raw: str
    ) -> str | None:
        """Set, add to or step a declared variable; an invalid value leaves it unchanged.

        Next and Previous move a list variable through its choices, wrapping.
        """
        declaration = self.declaration(ctx.item, name)
        if declaration is None:
            return f"there is no variable named {name}."
        name = declaration["name"]
        try:
            if operation in ("next", "previous"):
                if declaration["valueType"] != "list":
                    return f"{name} is not a list."
                options = list(declaration["options"])
                current = self.variables(ctx.item)[name]
                index = options.index(current) if current in options else 0
                step = 1 if operation == "next" else -1
                value = options[cycle(index, len(options), step)]
            else:
                value = coerce(declaration, self.render(ctx, raw))
            if operation == "add":
                current = self.variables(ctx.item)[name]
                if not isinstance(current, (int, float)) or not isinstance(
                    value, (int, float)
                ):
                    return f"{name} is not a number."
                value = coerce(declaration, current + value)
        except ValueError as exc:
            return str(exc)
        ctx.item.ruleState.setdefault("vars", {})[name] = value
        self.state_changed()
        # ponytail: one broadcast per shown change; coalesce if busy rules flood.
        if declaration.get("shown"):
            await self.runtime.broadcast_item(ctx.item)
        return None

    async def switch_setting(
        self, ctx: RuleContext, key: str, state: str
    ) -> str | None:
        """Change one on/off setting through the item's ordinary edit rules."""
        item = ctx.item
        if key not in {field["id"] for field in switch_fields(item)}:
            return f"this item has no {key} setting."
        current = next(
            (row["value"] for row in editor_fields(item) if row["id"] == key), False
        )
        value = not current if state == "flip" else state == "on"
        # Later actions read the setting's new state, as a switch's use text did.
        ctx.values["result"] = "on" if value else "off"
        if value == current:
            return None
        author = str(ctx.rule.get("authorId", ""))
        try:
            self.runtime.apply_field(item, key, value, (author, "Item rules"))
        except ValueError as exc:
            return f"the change was refused: {exc}"
        self.runtime.request_state_save()
        await self.runtime.broadcast_item(item)
        return None

    def offers(self, item: WorldItem, trigger: str) -> bool:
        """Whether an enabled rule with actions runs on this trigger, whatever its conditions."""
        return any(
            rule.get("enabled", True)
            and rule["when"]["kind"] == trigger
            and rule["actions"]
            for rule in item.params.get("rules", [])
        )

    def setting_is_on(self, item: WorldItem, key: str) -> bool | None:
        """The current state of one of the item's on/off settings, or None."""
        if key not in {field["id"] for field in switch_fields(item)}:
            return None
        return next(
            (bool(row["value"]) for row in editor_fields(item) if row["id"] == key),
            None,
        )

    # Firing

    def fire(
        self,
        trigger: str,
        item: WorldItem,
        actor: ClientConnection | None,
        result: str | None = None,
        event: Mapping[str, Any] | None = None,
    ) -> None:
        """Start the item's matching rules, in order, as one owned task.

        `event` carries what a trigger's own fields can narrow, such as the
        sides a step crossed.
        """
        if not any(
            self._triggered(rule, trigger, event)
            for rule in item.params.get("rules", [])
        ):
            return
        self._spawn(item, self._fire(trigger, item, actor, result, event or {}))

    def named_actions(self, item: WorldItem) -> list[tuple[str, str, str, int]]:
        """Each offered named action as (rule id, label, tooltip, revision), in rule order.

        Only enabled rules with a label and at least one action are offered. The
        revision changes whenever the rule does, so a choice from an older menu
        can be told apart from the rule as it is now.
        """
        offered = []
        for rule in item.params.get("rules", []):
            if not self._triggered(rule, "named_action", None) or not rule["actions"]:
                continue
            try:
                args = RULE_KINDS["named_action"].resolve(rule["when"].get("args"))
            except ValueError:
                continue
            if args["label"].strip():
                revision = zlib.crc32(json.dumps(rule, sort_keys=True).encode())
                offered.append(
                    (rule["id"], args["label"].strip(), args["tooltip"], revision)
                )
        return offered

    def fire_named(
        self, item: WorldItem, rule_id: str, actor: ClientConnection
    ) -> None:
        """Run the one named action rule `actor` chose, as an ordinary firing."""
        self._spawn(
            item, self._fire("named_action", item, actor, None, {}, only=rule_id)
        )

    def run_now(self, item: WorldItem, rule_id: str, actor: ClientConnection) -> None:
        """Run one rule for real as an owned firing; its trace goes to `actor`."""
        self._spawn(item, self._fire(None, item, actor, None, {}, only=rule_id))

    def _spawn(self, item: WorldItem, work: Coroutine[Any, Any, None]) -> None:
        task = self._work.spawn(item.id, work)
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    async def _fire(
        self,
        trigger: str | None,
        item: WorldItem,
        actor: ClientConnection | None,
        result: str | None,
        event: Mapping[str, Any],
        only: str | None = None,
    ) -> None:
        """Run every enabled rule on the item whose trigger matches, or rule `only`.

        Players watching the item's rules receive each firing's trace; a
        Run now caller who is not watching receives its own.
        """
        for rule_id in [rule["id"] for rule in item.params.get("rules", [])]:
            if only is not None and rule_id != only:
                continue
            # Like other world handlers, a rule holds the shared world gate
            # while it reads and changes state, so a checkpoint or restore
            # waits for it. A wait action lets go of the gate while it waits.
            hold = _GateHold(self.runtime.host._world_gate)

            async def pause(waiting: Awaitable[Any], hold: _GateHold = hold) -> Any:
                await hold.drop()
                # Retake only to go on: a cancelled firing, as in a restore that
                # holds the gate while it waits for firings to stop, just unwinds.
                result = await waiting
                await hold.take()
                return result

            try:
                await hold.take()
                if self.runtime.items.get(item.id) is not item:
                    return
                # Earlier rules can yield to an editor; recheck the stored rule.
                rules = item.params.get("rules", [])
                index = next(
                    (i for i, r in enumerate(rules) if r["id"] == rule_id), None
                )
                if index is None:
                    continue
                rule = rules[index]
                if trigger is not None and not self._triggered(rule, trigger, event):
                    continue
                trace = await self.run_rule(
                    item, rule, actor, result, pause=pause, values=event.get("values")
                )
                readers = self.watchers(item)
                # Run now shows its trace to the caller even when not watching.
                if trigger is None and actor is not None and actor not in readers:
                    readers.append(actor)
                prefix = f"Rules, {item.title}, rule {index + 1}: "
                for client in readers:
                    if self._live(client):
                        for line in trace:
                            await self.runtime.send_text_to(client, prefix + line)
            finally:
                await hold.drop()

    @staticmethod
    def _triggered(
        rule: Mapping[str, Any], trigger: str, event: Mapping[str, Any] | None
    ) -> bool:
        when = rule["when"]
        if not rule.get("enabled", True) or when.get("kind") != trigger:
            return False
        kind = RULE_KINDS.get(trigger)
        if kind is None or kind.matches is None:
            return True
        try:
            args = kind.resolve(when.get("args"))
        except ValueError:
            return False
        return kind.matches(args, event or {})

    def items_changed(self, item_id: str | None = None) -> None:
        """Rebuild the step and Heard indexes when next needed, if they could change.

        With `item_id`, an update that leaves what the indexes read from that item
        alone, such as a shown variable or audio metadata, keeps them. Without it,
        as after a restore, they always rebuild.
        """
        if item_id is not None:
            item = self.runtime.items.get(item_id)
            key = self._index_key(item) if item is not None else None
            if self._index_keys.get(item_id) == key:
                return
        self._step_index = None
        self._heard_index = None
        self._index_keys = {}

    def _remember_index_keys(self) -> None:
        if not self._index_keys:
            self._index_keys = {
                item.id: key
                for item in self.runtime.items.values()
                if (key := self._index_key(item)) is not None
            }

    @staticmethod
    def _index_key(item: WorldItem) -> object:
        """What the step and Heard indexes read from `item`, or None if it has no such rules."""
        triggers = tuple(
            (rule.get("enabled", True), repr(rule["when"]))
            for rule in item.params.get("rules", [])
            if rule["when"]["kind"] in STEP_TRIGGERS or rule["when"]["kind"] == "heard"
        )
        if not triggers:
            return None
        return (
            triggers,
            item.carrierId,
            item_bounds(item),
            item_audio_source(item).radius,
        )

    async def chat_heard(self, event: WorldEvent) -> None:
        """Fire Heard rules for one accepted public chat line, once per matching rule."""
        speaker = self.runtime.get_client_by_id(event.entity_id)
        if speaker is None or event.text is None:
            return
        point = (speaker.x, speaker.y, speaker.z)
        for item in self._heard_candidates(point):
            if item.carrierId is not None:
                carrier = self.runtime.get_client_by_id(item.carrierId)
                on_square = (
                    carrier is not None
                    and (
                        carrier.x,
                        carrier.y,
                        carrier.z,
                    )
                    == point
                )
            else:
                on_square = item_occupies_cell(item, *point)
            where = {
                "square": on_square,
                # The same placement and range as Say to nearby and item sound.
                "nearby": self.runtime.host.world_acoustics.item_in_range(
                    speaker, item
                ),
                "grid": True,
            }
            self.fire(
                "heard",
                item,
                speaker,
                event={
                    "where": where,
                    "message": event.text,
                    "values": {"message": event.text},
                },
            )

    def _heard_candidates(self, point: tuple[int, int, int]) -> list[WorldItem]:
        """Items with enabled Heard rules that may hear someone at `point`."""
        if self._heard_index is None:
            self._remember_index_keys()
            chunks: dict[tuple[int, int], set[str]] = {}
            always: set[str] = set()
            for item in self.runtime.items.values():
                places = {
                    rule["when"].get("args", {}).get("where", "nearby")
                    for rule in item.params.get("rules", [])
                    if rule.get("enabled", True) and rule["when"]["kind"] == "heard"
                }
                if not places:
                    continue
                if "grid" in places or item.carrierId is not None:
                    always.add(item.id)
                    continue
                reach = (
                    math.ceil(item_audio_source(item).radius)
                    if "nearby" in places
                    else 0
                )
                start_x, start_y, _, end_x, end_y, _ = item_bounds(item)
                for chunk_x in range(
                    (start_x - reach) // STEP_CHUNK, (end_x + reach) // STEP_CHUNK + 1
                ):
                    for chunk_y in range(
                        (start_y - reach) // STEP_CHUNK,
                        (end_y + reach) // STEP_CHUNK + 1,
                    ):
                        chunks.setdefault((chunk_x, chunk_y), set()).add(item.id)
            self._heard_index = (chunks, always)
        chunks, always = self._heard_index
        ids = always | chunks.get(
            (point[0] // STEP_CHUNK, point[1] // STEP_CHUNK), set()
        )
        return [self.runtime.items[i] for i in sorted(ids) if i in self.runtime.items]

    def _step_candidates(
        self, origin: tuple[int, int, int], target: tuple[int, int, int]
    ) -> list[WorldItem]:
        """Placed items whose step or range rules reach either end of a movement."""
        if self._step_index is None:
            # ponytail: rebuilt whole after a relevant item change; update per item if edits get hot.
            self._remember_index_keys()
            self._step_index = {}
            for item in self.runtime.items.values():
                reach = self._step_reach(item)
                if reach is None:
                    continue
                start_x, start_y, _, end_x, end_y, _ = item_bounds(item)
                for chunk_x in range(
                    (start_x - reach) // STEP_CHUNK, (end_x + reach) // STEP_CHUNK + 1
                ):
                    for chunk_y in range(
                        (start_y - reach) // STEP_CHUNK,
                        (end_y + reach) // STEP_CHUNK + 1,
                    ):
                        self._step_index.setdefault((chunk_x, chunk_y), set()).add(
                            item.id
                        )
        ids: set[str] = set()
        for x, y, _ in (origin, target):
            ids |= self._step_index.get((x // STEP_CHUNK, y // STEP_CHUNK), set())
        return [self.runtime.items[i] for i in sorted(ids) if i in self.runtime.items]

    @staticmethod
    def _step_reach(item: WorldItem) -> int | None:
        """Squares an item's step and range rules reach past its footprint, or None."""
        if item.carrierId is not None:
            return None
        reach = None
        for rule in item.params.get("rules", []):
            kind = rule["when"]["kind"]
            if not rule.get("enabled", True) or kind not in STEP_TRIGGERS:
                continue
            squares = rule["when"].get("args", {}).get("squares", 0)
            reach = max(reach or 0, math.ceil(squares) if kind in RANGE_TRIGGERS else 0)
        return reach

    def stepped(
        self,
        actor: ClientConnection,
        origin: tuple[int, int, int],
        target: tuple[int, int, int],
        *,
        directional: bool = True,
    ) -> None:
        """Fire step and range triggers for a committed movement between two points.

        A walk or travelator step has a direction; a teleport or cabin ride has only
        its endpoints, so it satisfies only triggers set to any side.
        """
        dx, dy = target[0] - origin[0], target[1] - origin[1]
        # North is +y.
        toward = ("east" if dx > 0 else "west",) * (dx != 0) + (
            "north" if dy > 0 else "south",
        ) * (dy != 0)
        if not directional:
            toward = ()
        opposite = {"east": "west", "west": "east", "north": "south", "south": "north"}
        came_from = tuple(opposite[side] for side in toward)
        for item in self._step_candidates(origin, target):
            was = item_occupies_cell(item, *origin)
            now = item_occupies_cell(item, *target)
            if now and not was:
                self.fire("stepped_on", item, actor, event={"sides": came_from})
            elif was and not now:
                self.fire("stepped_off", item, actor, event={"sides": toward})
            if any(
                rule["when"]["kind"] in {"came_in_range", "left_range"}
                for rule in item.params["rules"]
            ):
                # Each rule's trigger compares both distances with its own range.
                event = {
                    "before": _distance(item, origin),
                    "after": _distance(item, target),
                }
                if event["before"] != event["after"]:
                    self.fire("came_in_range", item, actor, event=event)
                    self.fire("left_range", item, actor, event=event)

    def watchers(self, item: WorldItem) -> list[ClientConnection]:
        """Return sessions watching this item's rules that may still edit them."""
        return [
            client
            for client in self.runtime.clients.values()
            if client.rule_watch == item.id
            and self.runtime.rules_editor.permission_error(client, item) is None
        ]

    def _live(self, client: ClientConnection) -> bool:
        return self.runtime.clients.get(client.websocket) is client

    async def run_rule(
        self,
        item: WorldItem,
        rule: dict[str, Any],
        actor: ClientConnection | None,
        result: str | None = None,
        *,
        dry_run: bool = False,
        pause: Callable[[Awaitable[Any]], Awaitable[Any]] | None = None,
        values: Mapping[str, str] | None = None,
    ) -> list[str]:
        """Run one stored rule and return a step-by-step trace of what happened.

        `values` adds placeholders a trigger supplies, such as {recipient}.

        A dry run checks conditions without running actions, skips the
        cooldown, the item's busy limit and chance, and remembers nothing.
        """
        missing = next(
            (p["kind"] for p in rule_parts(rule) if p["kind"] not in RULE_KINDS), None
        )
        if missing is not None:
            return [f"Skipped: kind '{missing}' is not available."]
        if not self._author_may_run(rule):
            return ["Skipped: the rule's author can no longer edit rules."]
        if not dry_run and (refusal := self._admit(item, rule)):
            return [f"Skipped: {refusal}"]
        ctx = RuleContext(
            self,
            item,
            rule,
            actor,
            {
                "actor": actor.nickname if actor is not None else "",
                "item": item.title,
                "result": result or "",
                # Filled by the triggers that have them, Heard and Handed.
                "message": "",
                "recipient": "",
                "description": str(item.params.get("description", "")),
                **(values or {}),
            },
            pause,
        )
        return await self._run(ctx, dry_run)

    def _author_may_run(self, rule: Mapping[str, Any]) -> bool:
        author = rule.get("authorId", "")
        if author == PRESET_AUTHOR:
            # Shipped with a preset from the grid's own catalog.
            return True
        online = next(
            (c for c in self.runtime.clients.values() if c.user_id == author), None
        )
        if online is not None:
            return self.runtime.client_has_permission(online, "item.rules")
        return bool(author) and self.runtime.auth_service.has_permission(
            author, "item.rules"
        )

    def _admit(self, item: WorldItem, rule: dict[str, Any]) -> str | None:
        now = self.now_ms()
        key = (item.id, rule["id"])
        if now - self._cooldowns.get(key, -(10**15)) < rule.get("cooldownMs", 0):
            return "the rule is cooling down."
        if len(self._recent(self._firings, item.id, now)) >= ITEM_BUDGET:
            return f"the item ran {ITEM_BUDGET} rules in the last 10 seconds."
        evaluations = self._recent(self._evaluations, item.id, now)
        if len(evaluations) >= EVALUATION_BUDGET:
            return f"the item checked {EVALUATION_BUDGET} rules in the last 10 seconds."
        evaluations.append(now)
        return None

    @staticmethod
    def _recent(log: dict[str, deque[int]], item_id: str, now: int) -> deque[int]:
        times = log.setdefault(item_id, deque())
        while times and now - times[0] >= ITEM_BUDGET_WINDOW_MS:
            times.popleft()
        return times

    def _still_current(self, ctx: RuleContext) -> str | None:
        item = self.runtime.items.get(ctx.item.id)
        if item is not ctx.item:
            return "the item is gone."
        current = next(
            (r for r in item.params.get("rules", []) if r["id"] == ctx.rule["id"]),
            None,
        )
        if current is None:
            return "the rule was removed."
        # A firing finishes the rule as it was when it started, or not at all:
        # an edit or a switch to off stops the rest of its actions.
        if current != ctx.rule or not current.get("enabled", True):
            return "the rule was changed."
        if not self._author_may_run(ctx.rule):
            return "the rule's author can no longer edit rules."
        return None

    @staticmethod
    def _label(part: dict[str, Any]) -> str:
        kind = RULE_KINDS[part["kind"]]
        return ("not " if part.get("negate") else "") + kind.describe(
            part.get("args", {})
        )

    @staticmethod
    def _named(part: dict[str, Any]) -> str:
        """An action as its trace reads it, after its label when it has one."""
        text = RULE_KINDS[part["kind"]].describe(part.get("args", {}))
        return f"{part['label']}: {text}" if part.get("label") else text

    @staticmethod
    def _failure(ctx: RuleContext, part: dict[str, Any]) -> str | None:
        """Why one condition fails now, or None when it holds."""
        kind = RULE_KINDS[part["kind"]]
        if kind.needs_actor and ctx.actor is None:
            return "no person caused this."
        if kind.check is None:
            return "failed."
        holds = kind.check(ctx, part.get("args", {}))
        return "failed." if holds == bool(part.get("negate")) else None

    @staticmethod
    def _commit(ctx: RuleContext, conditions: Iterable[dict[str, Any]]) -> None:
        """Use up stateful conditions, such as Once per person, that let something run."""
        for part in conditions:
            kind = RULE_KINDS[part["kind"]]
            if kind.commit is not None and not part.get("negate"):
                kind.commit(ctx, part.get("args", {}))

    async def _run(self, ctx: RuleContext, testing: bool) -> list[str]:
        trace = _Trace(TRACE_LINES)
        ctx.step = -1  # The rule's own conditions, before any action.
        conditions = ctx.rule["conditions"]
        for part in conditions:
            label = self._label(part)
            if testing and part["kind"] == "chance":
                trace.append(f"{label}: passed (chance is skipped in a check).")
                continue
            if failure := self._failure(ctx, part):
                trace.append(f"Stopped at {label}: {failure}")
                return trace.lines()
            trace.append(f"{label}: passed.")
        if not testing:
            # The cooldown and the item's firing budget count once conditions pass. Remember before acting,
            # so an overlapping firing sees the cooldown and turn as used.
            self._cooldowns[(ctx.item.id, ctx.rule["id"])] = self.now_ms()
            self._recent(self._firings, ctx.item.id, self.now_ms()).append(
                self.now_ms()
            )
            self._commit(ctx, conditions)
        actions = ctx.rule["actions"]
        index, since_answer, answers = 0, 0, ctx.answers
        while index < len(actions):
            ctx.step, part = index, actions[index]
            index += 1
            kind = RULE_KINDS[part["kind"]]
            args = part.get("args", {})
            own = part.get("conditions", [])
            name = self._named(part)
            if not testing:
                # Bound unattended work: a Go to loop, with or without Waits, stops
                # here, while each accepted answer lets an interactive game go on.
                if ctx.answers != answers:
                    answers, since_answer = ctx.answers, 0
                since_answer += 1
                if since_answer > UNATTENDED_ACTIONS:
                    trace.append(
                        f"Stopped: {UNATTENDED_ACTIONS} actions ran without an answer. "
                        "Check for a Go to that loops."
                    )
                    return trace.lines()
            if kind.needs_actor and ctx.actor is None:
                if kind.stops_rule:
                    # What follows depends on this step succeeding.
                    trace.append(f"{name}: stopped, no person.")
                    break
                trace.append(f"{name}: skipped, no person.")
                continue
            if testing:
                # An action's own conditions may read what earlier actions produce,
                # such as {result}, so a check only lists them. A check never jumps,
                # so it reads a loop once.
                if kind.kind == "go_to":
                    target = args.get("target", "")
                    if label_index(ctx.rule, target) is None:
                        trace.append(
                            f"{name}: no action is labelled {target or 'here'}."
                        )
                        continue
                    what = f"jump to {target}"
                else:
                    what = "end the rule here" if kind.kind == "end_rule" else "run"
                line = f"{name}: would {what}"
                if own:
                    line += f" if {' and '.join(map(self._label, own))}, checked when it runs"
                trace.append(line + ".")
                if kind.kind == "end_rule" and not own:
                    return trace.lines()
                continue
            if stopped := self._still_current(ctx):
                trace.append(f"Stopped: {stopped}")
                return trace.lines()
            failed = next(
                ((c, reason) for c in own if (reason := self._failure(ctx, c))), None
            )
            if failed is not None:
                trace.append(f"{name}: skipped, {self._label(failed[0])} {failed[1]}")
                continue
            self._commit(ctx, own)
            if kind.run is not None:
                # An action that did nothing says why; later actions still run, and a
                # once-per-person rule still counts, since its conditions passed.
                skipped = await kind.run(ctx, args)
                if skipped and kind.stops_rule:
                    trace.append(f"Stopped at {name}: {skipped}")
                    return trace.lines()
                if ctx.jump is not None:
                    target, ctx.jump = ctx.jump, None
                    found = label_index(ctx.rule, target)
                    if found is None:
                        trace.append(
                            f"Stopped at {name}: no action is labelled {target or 'here'}."
                        )
                        return trace.lines()
                    index = found
                outcome = f"skipped, {skipped}" if skipped else "done."
                trace.append(f"{name}: {outcome}")
        if not ctx.rule["actions"]:
            trace.append("No actions to run.")
        return trace.lines()

    # Reporting

    def issues(self) -> list[str]:
        """Describe stored rules the engine cannot run, for World issues."""
        found: list[str] = []
        for item in sorted(self.items(), key=lambda i: (i.title.casefold(), i.id)):
            labels: set[str] = set()
            for first, second in case_collisions(item.params.get("ruleVariables", [])):
                found.append(
                    f"{item.title}: variables {first} and {second} differ only by capitals. Rename one in Variables."
                )
            for index, rule in enumerate(item.params.get("rules", []), start=1):
                heard = rule["when"].get("args", {})
                if (
                    rule["when"]["kind"] == "heard"
                    and heard.get("match", "contains") != "any"
                    and not str(heard.get("text", "")).strip()
                ):
                    found.append(
                        f"{item.title}, rule {index}: Heard has no text to match, so it never runs. Choose Any message or add text."
                    )
                if rule["when"]["kind"] == "named_action":
                    label = str(rule["when"].get("args", {}).get("label", "")).strip()
                    if not label:
                        found.append(
                            f"{item.title}, rule {index}: the named action has no label, so it is not offered."
                        )
                    elif label.casefold() in labels:
                        found.append(
                            f"{item.title}, rule {index}: another named action is also called {label}."
                        )
                    labels.add(label.casefold())
                for part in rule_parts(rule):
                    if part["kind"] not in RULE_KINDS:
                        found.append(
                            f"{item.title}, rule {index}: kind '{part['kind']}' is not available."
                        )
                    elif part["kind"] == "teleport":
                        if problem := self._destination_issue(item, part):
                            found.append(f"{item.title}, rule {index}: {problem}")
                    elif part["kind"] == "go_to":
                        target = str(part.get("args", {}).get("target", ""))
                        if label_index(rule, target) is None:
                            found.append(
                                f"{item.title}, rule {index}: Go to {target or 'with no label'} has no action with that label. Label an action or choose another."
                            )
                    elif part["kind"] == "create_item":
                        args = part.get("args", {})
                        source = str(args.get("source", ""))
                        if (
                            args.get("source_from") != "selected"
                            and self.runtime.item_service.find_item(source) is None
                        ):
                            found.append(
                                f"{item.title}, rule {index}: Create item has no source item, so it creates nothing. Choose an item to copy."
                            )
                    elif part["kind"] == "exchange":
                        args = part.get("args", {})
                        product = str(args.get("product", ""))
                        if (
                            args.get("product_from") != "selected"
                            and self.runtime.item_service.find_item(product) is None
                        ):
                            found.append(
                                f"{item.title}, rule {index}: Exchange has no product, so it takes and gives nothing. Choose an item to give."
                            )
                    elif part["kind"] == "move_item":
                        args = part.get("args", {})
                        fields = (
                            ("source", "target")
                            if args.get("destination") == "container"
                            else ("source",)
                        )
                        for field in fields:
                            if (
                                args.get(f"{field}_from") != "selected"
                                and self.runtime.item_service.find_item(
                                    str(args.get(field, ""))
                                )
                                is None
                            ):
                                label = (
                                    "source item"
                                    if field == "source"
                                    else "target container"
                                )
                                found.append(
                                    f"{item.title}, rule {index}: Move item has no {label}. Choose one for the move."
                                )
                    elif part["kind"] == "play_sound":
                        value = part["args"]["sound"].strip()
                        if is_placeholder(value):
                            try:
                                self.sound_placeholder(item, value)
                            except ValueError as exc:
                                found.append(f"{item.title}, rule {index}: {exc}")
                    elif part["kind"] in {"variable", "set_variable"}:
                        args = part.get("args", {})
                        names = (
                            [args.get("name", "")]
                            if part["kind"] == "set_variable"
                            else [
                                found_name.group(1)
                                for text in (
                                    args.get("subject", ""),
                                    args.get("value", ""),
                                )
                                for found_name in VARIABLE_REFERENCE.finditer(str(text))
                            ]
                        )
                        for name in names:
                            if self.declaration(item, name) is None:
                                found.append(
                                    f"{item.title}, rule {index}: variable '{name}' is not declared."
                                )
        return found

    def _destination_issue(self, item: WorldItem, part: dict[str, Any]) -> str | None:
        """Why a teleport's destination, read with current variables, cannot land."""
        template = str(part.get("args", {}).get("destination", ""))
        values = {f"var:{k}": _format(v) for k, v in self.variables(item).items()}
        written = render(template, values)
        if "{" in written:
            # Placeholders filled only when the rule runs, such as {result}, are checked then.
            return None
        try:
            destination = parse_destination(written)
        except ValueError:
            return f"the teleport destination {written} is not x, y, z."
        error = self.runtime.teleport_destination_error(destination)
        if error is None:
            return None
        return f"teleport to {format_destination(destination)}. {error}"


def _distance(item: WorldItem, point: tuple[int, int, int]) -> float:
    """Straight-line distance from a point to the item's nearest occupied point.

    The same three-dimensional convention as locating items, so another floor counts.
    """
    nearest = list_item_point(item, *point)
    if nearest is None:
        return float("inf")
    return math.dist(nearest, point)
