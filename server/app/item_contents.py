"""Author direct and nested contents through the ordinary item interaction views.

The session remains attached to its available root item. Every request resolves
its target afresh beneath that root before offering or applying an action.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from .item_catalog import (
    ITEM_TYPE_PROPERTY_METADATA,
    ITEM_TYPE_SEQUENCE,
    ITEM_TYPE_LABELS,
)
from .item_editor import spoken_field_name, display_value, editor_fields, resolve_edit
from .item_presets import preset_offers
from .item_mutations import AuthoredSnapshot, commit_item_mutation
from .item_protection import LOCK_BY_FIELD, manages
from .item_types import ItemInteractionResult
from .protocol_models.items import (
    ItemFieldEdit,
    InteractionAction,
    ItemInteractionField,
    ItemInteractionMenuEntry,
    ItemInteractionRow,
    ItemInteractionSound,
    ItemInteractionView,
)

if TYPE_CHECKING:
    from .client import ClientConnection
    from .item_runtime import ItemRuntime
    from .protocol_models.items import WorldItem

PREFIX = "contents."
STALE = "Item changed. Review and retry."


def _action(name: str, **data: object) -> InteractionAction:
    return InteractionAction(
        id=PREFIX + name, data={key: str(value) for key, value in data.items()}
    )


def _row(
    identifier: str, label: str, tooltip: str, action: InteractionAction
) -> ItemInteractionRow:
    return ItemInteractionRow(
        id=identifier, label=label, tooltip=tooltip, action=action
    )


class ItemContents:
    """Offer authoring screens while enforcing the current containment ancestry."""

    def __init__(self, runtime: ItemRuntime) -> None:
        """Reuse the runtime's item permissions, mutation plans and editors."""
        self.runtime = runtime

    def permission_error(self, client: ClientConnection, item: WorldItem) -> str | None:
        """Return the same current authoring eligibility used by request handlers."""
        return self.runtime.contents_permission_error(client, item)

    @staticmethod
    def owns(action: InteractionAction) -> bool:
        """Whether an opaque interaction action belongs to Contents authoring."""
        return action.id.startswith(PREFIX)

    def _container(self, client, root, identifier):
        container = self.runtime.item_service.find_item(identifier)
        ancestor = container
        seen = set()
        while ancestor is not None and ancestor.id not in seen:
            seen.add(ancestor.id)
            if error := self.permission_error(client, ancestor):
                raise ValueError(error)
            if ancestor.id == root.id:
                return container
            ancestor = self.runtime.item_service.find_item(ancestor.parentItemId or "")
        raise ValueError("This item is no longer inside the open container.")

    def _child(self, client, container, data):
        child = self.runtime.item_service.find_item(data.get("child", ""))
        if child is None or child.parentItemId != container.id:
            raise ValueError("This item is no longer in these contents.")
        if error := self.permission_error(client, child):
            raise ValueError(error)
        return child

    @staticmethod
    def _revision(item, data):
        if data.get("version") != str(item.version):
            raise ValueError(STALE)

    @staticmethod
    def _view(name, container, title, rows, *, back=None, **fields):
        return ItemInteractionView(
            id=f"contents.{container.id}.{name}",
            kind="list",
            title=title,
            rows=rows,
            back=back,
            requiresProximity=False,
            **fields,
        )

    def _list(self, client, root, container):
        rows = []
        if self.runtime.inventory.create_error(client, container) is None:
            rows.append(
                _row(
                    "create",
                    "Create item inside",
                    "Create a new item in this container.",
                    _action("types", container=container.id),
                )
            )
        rows.append(
            _row(
                "move",
                "Move existing item inside",
                "Choose an eligible item to move into this container.",
                _action("pick", container=container.id),
            )
        )
        for child in self.runtime.item_service.children(container.id):
            # An author's access to the parent does not grant access to someone else's child.
            if self.permission_error(client, child) is not None:
                continue
            action = _action("child", container=container.id, child=child.id)
            row = _row(
                child.id,
                self.runtime.quantity_title(child),
                "Open this contained item's authoring actions.",
                action,
            )
            row.menu = [
                ItemInteractionMenuEntry(
                    id="open",
                    label="Open item",
                    tooltip=row.tooltip,
                    action=action,
                )
            ]
            rows.append(row)
        back = (
            _action("list", container=container.parentItemId)
            if container.id != root.id
            else None
        )
        return self._view(
            "list",
            container,
            f"Contents of {container.title}",
            rows,
            back=back,
            refresh=_action("list", container=container.id),
        )

    def _child_view(self, client, container, child):
        context = {"container": container.id, "child": child.id}
        shared = child.definitionId is not None and self.runtime.can_edit_definition(
            client, child
        )
        rows = [
            _row(
                "edit",
                "Edit shared definition" if shared else "Edit item",
                "Change authored properties for all items linked to this definition."
                if shared
                else "Edit this contained item's properties.",
                _action("properties", **context),
            )
        ]
        if self.runtime.rules_editor.permission_error(client, child) is None:
            rows.extend(
                [
                    _row(
                        "rules",
                        "Shared rules" if shared else "Rules",
                        "Edit this item's rules.",
                        _action("rules", **context),
                    ),
                    _row(
                        "variables",
                        "Shared variables" if shared else "Variables",
                        "Edit this item's variables.",
                        _action("variables", **context),
                    ),
                ]
            )
        rows.append(
            _row(
                "stock",
                f"Stock, {self._stock_text(child)}",
                "Copies available to issue from this source. Enter Unlimited or a whole nonnegative number. Stock is separate from the item's quantity.",
                _action("stock", **context),
            )
        )
        rows.append(
            _row(
                "contents",
                "Contents",
                "Author items inside this item.",
                _action("list", container=child.id),
            )
        )
        rows.append(
            _row(
                "remove",
                "Remove from container",
                "Move this whole item to your hands or the grid.",
                _action("destinations", **context),
            )
        )
        return self._view(
            "child",
            child,
            child.title,
            rows,
            back=_action("list", container=container.id),
        )

    @staticmethod
    def _stock_text(child):
        return "Unlimited" if child.stock is None else str(child.stock)

    def _stock_view(self, container, child):
        return ItemInteractionView(
            id=f"contents.{child.id}.stock",
            kind="text",
            title="Stock",
            label="Stock",
            value=self._stock_text(child),
            maxLength=20,
            submit=_action(
                "set_stock",
                container=container.id,
                child=child.id,
                version=child.version,
            ),
            back=_action("child", container=container.id, child=child.id),
            requiresProximity=False,
        )

    def _set_stock(self, client, container, child, data, value):
        self._revision(child, data)
        raw = (value or "").strip()
        if value is None or len(value) > 20:
            raise ValueError(
                "Enter Unlimited or a whole nonnegative number of up to 20 characters."
            )
        if raw.casefold() == "unlimited":
            stock = None
        elif raw and raw.isascii() and raw.isdigit():
            stock = int(raw)
        else:
            raise ValueError("Enter Unlimited or a whole nonnegative number.")
        if not self.runtime.consume_rate_limit(client, "item_updates"):
            raise ValueError(
                "You are changing items too quickly. Please wait a moment."
            )
        before = AuthoredSnapshot.capture(child)
        child.stock = stock
        commit_item_mutation(
            child,
            before,
            now_ms=self.runtime.item_service.now_ms(),
            actor=self.runtime._item_updated_actor(client),
            force_revision=True,
        )
        self.runtime.request_state_save()
        return ItemInteractionResult(
            self._child_view(client, container, child), message=self._stock_text(child)
        )

    def _types(self, container):
        rows = [
            _row(
                kind,
                ITEM_TYPE_LABELS[kind],
                f"Create a {ITEM_TYPE_LABELS[kind]} inside this container.",
                _action("create", container=container.id, type=kind),
            )
            for kind in ITEM_TYPE_SEQUENCE
        ]
        rows.extend(
            _row(
                f"preset:{preset['id']}",
                f"{preset['label']}, preset",
                preset["tooltip"],
                _action(
                    "create",
                    container=container.id,
                    type=preset["type"],
                    preset=preset["id"],
                ),
            )
            for preset in preset_offers()
        )
        rows.sort(key=lambda row: row.label.casefold())
        return self._view(
            "types",
            container,
            "Create item inside",
            rows,
            back=_action("list", container=container.id),
        )

    def _pick(self, client, container):
        rows = [
            _row(
                item.id,
                self.runtime.quantity_title(item),
                "Move this item and everything inside it into the container.",
                _action(
                    "move", container=container.id, child=item.id, version=item.version
                ),
            )
            for item in self.runtime.items.values()
            if self.runtime.inventory.move_error(client, item, container) is None
        ]
        return self._view(
            "pick",
            container,
            "Move existing item inside",
            rows,
            back=_action("list", container=container.id),
        )

    def _destinations(self, client, container, child):
        rows = []
        for destination, label, tooltip in (
            (
                "inventory",
                "Your inventory",
                "Carry this whole item without changing its owner.",
            ),
            ("ground", "Your square", "Place this whole item on your current square."),
        ):
            if (
                self.runtime.inventory.move_error(client, child, None, destination)
                is None
            ):
                rows.append(
                    _row(
                        destination,
                        label,
                        tooltip,
                        _action(
                            "remove",
                            container=container.id,
                            child=child.id,
                            version=child.version,
                            destination=destination,
                        ),
                    )
                )
        return self._view(
            "destinations",
            child,
            "Remove from container",
            rows,
            back=_action("child", container=container.id, child=child.id),
        )

    def _fields(self, child):
        fields = []
        for entry in editor_fields(
            child, self.runtime.host.sound_library, self.runtime.host.channel_service
        ):
            metadata = entry.get("metadata") or ITEM_TYPE_PROPERTY_METADATA[
                child.type
            ].get(entry["id"], {})
            options = [
                option if isinstance(option, dict) else {"id": option, "label": option}
                for option in metadata.get("options", [])
            ]
            fields.append((entry, {**metadata, "options": options}))
        return fields

    def _properties(self, container, child):
        rows = []
        for entry, metadata in self._fields(child):
            key = entry["id"]
            # Effects have a dedicated editor in the ordinary properties screen.
            if key == "emitEffects":
                continue
            label = str(metadata.get("label") or spoken_field_name(key))
            context = {
                "container": container.id,
                "child": child.id,
                "field": key,
                "version": child.version,
            }
            row = _row(
                key,
                f"{label}, {display_value(entry['value'])}",
                str(metadata.get("tooltip", "")),
                _action("field", **context),
            )
            kind = metadata.get("valueType", "text")
            row.field = ItemInteractionField.model_validate(
                {**metadata, "valueType": kind, "value": str(entry["value"])}
            )
            if kind in ("number", "decimal", "boolean", "list"):
                row.adjust = _action("adjust", **context)
            if kind == "sound":
                row.sound = ItemInteractionSound(
                    purpose=metadata.get("soundPurpose", "one-shot"),
                    value=str(entry["value"]),
                )
                row.action = _action("set", **context)
            rows.append(row)
        return self._view(
            "properties",
            child,
            f"Edit {child.title}",
            rows,
            back=_action("child", container=container.id, child=child.id),
        )

    def _field(self, container, child, data):
        entry, metadata = next(
            (
                (entry, metadata)
                for entry, metadata in self._fields(child)
                if entry["id"] == data.get("field")
            ),
            (None, None),
        )
        if entry is None or entry["id"] == "emitEffects":
            raise ValueError("This field is no longer editable.")
        label = str(metadata.get("label") or spoken_field_name(entry["id"]))
        action = _action(
            "set",
            container=container.id,
            child=child.id,
            field=entry["id"],
            version=child.version,
        )
        back = _action("properties", container=container.id, child=child.id)
        kind = metadata.get("valueType", "text")
        if kind in ("boolean", "list"):
            options = (
                metadata.get("options", [])
                if kind == "list"
                else [{"id": "false", "label": "off"}, {"id": "true", "label": "on"}]
            )
            rows = [
                _row(
                    str(option["id"]),
                    str(option["label"]),
                    str(option.get("tooltip", "")),
                    action.model_copy(
                        update={"data": {**action.data, "choice": str(option["id"])}}
                    ),
                )
                for option in options
            ]
            focus = (
                str(entry["value"]).lower()
                if kind == "boolean"
                else str(entry["value"])
            )
            return self._view(
                f"field.{entry['id']}", child, label, rows, back=back, focus=focus
            )
        return ItemInteractionView(
            id=f"contents.{child.id}.field.{entry['id']}",
            kind="text",
            title=f"Edit {label}",
            label=label,
            value=str(entry["value"]),
            maxLength=int(metadata.get("maxLength", 1000)),
            submit=action,
            back=back,
            requiresProximity=False,
        )

    async def _set(self, client, container, child, data, value, *, adjust=False):
        key = data.get("field", "")
        if key in LOCK_BY_FIELD and not manages(
            child,
            client.user_id,
            self.runtime.client_has_permission(client, "item.edit.any"),
        ):
            raise ValueError(
                "Only the issuer or an administrator can change this item's protection."
            )
        metadata = next(
            (meta for entry, meta in self._fields(child) if entry["id"] == key), {}
        )
        operation = value if adjust else "set"
        raw = data.get("choice", value)
        if not adjust:
            kind = metadata.get("valueType", "text")
            if kind == "boolean":
                if raw not in ("true", "false"):
                    raise ValueError("Choose on or off.")
                raw = raw == "true"
            elif kind in ("number", "decimal"):
                try:
                    number = float(raw)
                    raw = int(number) if number.is_integer() else number
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError("Enter a number.") from exc
        edit = ItemFieldEdit(
            field=key,
            operation=operation,
            value=raw if not adjust else None,
            expectedVersion=int(data.get("version", "-1")) if not adjust else None,
        )
        accepted = resolve_edit(
            child,
            edit,
            self.runtime.host.sound_library,
            self.runtime.host.channel_service,
        )
        if not self.runtime.consume_rate_limit(client, "item_updates"):
            raise ValueError(
                "You are changing items too quickly. Please wait a moment."
            )
        _, feedback = self.runtime.apply_field(
            child,
            key,
            accepted,
            self.runtime._item_updated_actor(client),
            protection=True,
            editor=client,
        )
        await self.runtime.publish_authoring(
            child,
            shared=child.definitionId is not None
            and self.runtime.is_definition_field(key),
        )
        return ItemInteractionResult(
            self._properties(container, child),
            message=feedback or display_value(accepted),
        )

    async def _rules(self, client, container, child, action, value):
        result = await self.runtime.rules_editor.interact(client, child, action, value)
        if result.close:
            return ItemInteractionResult(
                self._child_view(client, container, child), message=result.message
            )
        view = result.view.model_copy(deep=True)

        def wrap(original):
            return (
                _action(
                    "delegate",
                    container=container.id,
                    child=child.id,
                    action=original.model_dump_json(),
                )
                if original
                else None
            )

        for row in (*view.rows, *view.commands):
            row.action = wrap(row.action)
            row.adjust = wrap(row.adjust)
            for menu in row.menu:
                menu.action = wrap(menu.action)
        view.submit = wrap(view.submit)
        view.refresh = wrap(view.refresh)
        view.back = wrap(view.back) or _action(
            "child", container=container.id, child=child.id
        )
        view.id = f"contents.{child.id}.{view.id}"
        view.requiresProximity = False
        return replace(result, view=view)

    async def interact(
        self,
        client: ClientConnection,
        root: WorldItem,
        action: InteractionAction,
        value: str | None,
    ) -> ItemInteractionResult:
        """Resolve a current authoring target and apply one offered Contents action."""
        if error := self.permission_error(client, root):
            raise ValueError(error)
        if not self.owns(action):
            raise ValueError("This contents action is not available.")
        name, data = action.id.removeprefix(PREFIX), action.data
        container = self._container(client, root, data.get("container", root.id))
        if name == "list":
            return ItemInteractionResult(self._list(client, root, container))
        if name == "types":
            if error := self.runtime.inventory.create_error(client, container):
                raise ValueError(error)
            return ItemInteractionResult(self._types(container))
        if name == "create":
            if error := await self.runtime.inventory.create_contained(
                client, container, data.get("type", ""), data.get("preset")
            ):
                raise ValueError(error)
            return ItemInteractionResult(
                self._list(client, root, container),
                message="Created inside the container.",
            )
        if name == "pick":
            view = self._pick(client, container)
            return ItemInteractionResult(
                view, message="No eligible items to move." if not view.rows else ""
            )
        if name == "move":
            item = self.runtime.items.get(data.get("child", ""))
            if item is None:
                raise ValueError("This item is no longer available to move.")
            self._revision(item, data)
            if error := await self.runtime.inventory.move(client, item, container):
                raise ValueError(error)
            return ItemInteractionResult(
                self._list(client, root, container),
                message=f"Moved {item.title} inside.",
            )
        child = self._child(client, container, data)
        if name == "child":
            view = self._child_view(client, container, child)
        elif name == "stock":
            view = self._stock_view(container, child)
        elif name == "set_stock":
            return self._set_stock(client, container, child, data, value)
        elif name == "destinations":
            view = self._destinations(client, container, child)
            if not view.rows:
                return ItemInteractionResult(
                    view, message="No destination is currently available."
                )
        elif name == "remove":
            self._revision(child, data)
            destination = data.get("destination", "")
            if destination not in ("ground", "inventory"):
                raise ValueError("Choose an offered destination.")
            if error := await self.runtime.inventory.move(
                client, child, None, destination
            ):
                raise ValueError(error)
            return ItemInteractionResult(
                self._list(client, root, container),
                message=f"Removed {child.title} from the container.",
            )
        elif name == "properties":
            view = self._properties(container, child)
        elif name == "field":
            view = self._field(container, child, data)
        elif name in ("set", "adjust"):
            return await self._set(
                client, container, child, data, value, adjust=name == "adjust"
            )
        elif name in ("rules", "variables", "delegate"):
            original = (
                InteractionAction.model_validate_json(data.get("action", "{}"))
                if name == "delegate"
                else InteractionAction(
                    id="rules.list" if name == "rules" else "rules.variables",
                    data={"fresh": "1"},
                )
            )
            if not self.runtime.rules_editor.owns(original):
                raise ValueError("This nested editor action is not available.")
            return await self._rules(client, container, child, original, value)
        else:
            raise ValueError("This contents action is not available.")
        return ItemInteractionResult(view)
