"""Present and apply an item's rules as an ordinary item interaction.

Every screen, row, label, help text, constraint and confirmation comes from
here; the web app only presents the views. The draft rule or variable list
being edited lives on the session until it is saved, and each change is
checked against the current item and the author's permissions.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from ..ordered_list import move_controls
from ..ordered_list import move as shift
from ..choice_list import join_choices
from ..item_editor import _visible, switch_fields
from ..item_text import TEMPLATE_VARIABLES, is_placeholder
from ..item_types import ItemInteractionResult
from ..property_controls import (
    display_value,
    NUMERIC_TEMPLATE_TYPES,
    is_number_template,
    normalize_number,
    resolve_adjustment,
    validate_field_value,
)
from ..protocol_models.items import (
    InteractionAction,
    ItemInteractionInsert,
    ItemInteractionMenuEntry,
    ItemInteractionRow,
    ItemInteractionField,
    ItemInteractionOption,
    ItemInteractionSound,
    ItemInteractionView,
)
from .model import (
    MAX_ACTIONS,
    MAX_ACTION_CONDITIONS,
    MAX_CONDITIONS,
    MAX_COOLDOWN_MS,
    MAX_RULES,
    MAX_VARIABLES,
    validate_rules,
    validate_variables,
)
from .registry import MAX_LABEL, RULE_KINDS, RuleKind

if TYPE_CHECKING:
    from ..client import ClientConnection
    from ..item_runtime import ItemRuntime
    from ..protocol_models.items import WorldItem

PREFIX = "rules."
BUILT_IN_VARIABLES = (
    *(ItemInteractionInsert(**entry) for entry in TEMPLATE_VARIABLES),
    ItemInteractionInsert(
        label="description", value="{description}", tooltip="This item's description."
    ),
    ItemInteractionInsert(
        label="message",
        value="{message}",
        tooltip="What was said, for a rule run by Heard.",
    ),
    ItemInteractionInsert(
        label="recipient",
        value="{recipient}",
        tooltip="Who received the item, for a rule run by Handed.",
    ),
)
SECTIONS = {"when": "trigger", "conditions": "condition", "actions": "action"}
SECTION_LIMITS = {"conditions": MAX_CONDITIONS, "actions": MAX_ACTIONS}
STALE = "Item changed. Review and retry."
ENABLED = {
    "label": "Enabled",
    "valueType": "boolean",
    "tooltip": "Whether this rule runs.",
}
COOLDOWN = {
    "label": "Cooldown",
    "valueType": "number",
    "range": {"min": 0, "max": MAX_COOLDOWN_MS, "step": 500},
    "tooltip": "Milliseconds before this rule can run again after it runs. 0 means no cooldown.",
}
NEGATE = {
    "label": "Not",
    "valueType": "boolean",
    "tooltip": "Continue when this condition does not hold.",
}
LABEL = {
    "label": "Label",
    "valueType": "text",
    "maxLength": MAX_LABEL,
    "tooltip": "A name a Go to can jump to. Renaming it updates Go to actions that use it; leave it empty for none.",
}
WATCH = {
    "label": "Watch rule traces",
    "valueType": "boolean",
    "tooltip": "Hear each rule step privately whenever this item's rules run, until you turn it off or log out.",
}
VARIABLE_FIELDS: dict[str, dict[str, Any]] = {
    "name": {
        "label": "Name",
        "valueType": "text",
        "maxLength": 32,
        "tooltip": "Starts with a letter and uses letters, digits or underscores. Text reads it as {var:name}.",
    },
    "valueType": {
        "label": "Type",
        "valueType": "list",
        "options": [
            {"id": "number", "label": "Number"},
            {"id": "text", "label": "Text"},
            {"id": "boolean", "label": "On or off"},
            {"id": "list", "label": "List of choices"},
        ],
        "tooltip": "What kind of value the variable holds.",
    },
    "initial": {
        "label": "Starting value",
        "valueType": "text",
        "maxLength": 4000,
        "tooltip": "The value before any rule changes it, and after a reset. Empty uses 0, empty text, off or the first choice.",
    },
    "options": {
        "label": "Choices",
        "valueType": "text",
        "maxLength": 1000,
        "visibleWhen": {"valueType": "list"},
        "tooltip": 'Choices separated by commas. Put a choice that contains a comma in double quotes, such as yes, "as I see it, yes".',
    },
    "shown": {
        "label": "Show in properties",
        "valueType": "boolean",
        "tooltip": "List this variable with the item's own settings, so anyone who may edit the item can change it there.",
    },
}


def act(name: str, **data: object) -> InteractionAction:
    """Build a rules action; data values travel as text."""
    return InteractionAction(
        id=PREFIX + name, data={key: str(value) for key, value in data.items()}
    )


def row(
    row_id: str,
    label: str,
    tooltip: str,
    action: InteractionAction,
    adjust: InteractionAction | None = None,
) -> ItemInteractionRow:
    """One list row."""
    return ItemInteractionRow(
        id=row_id, label=label, tooltip=tooltip, action=action, adjust=adjust
    )


def ordered(
    entry: ItemInteractionRow,
    index: int,
    count: int,
    move: tuple[str, dict[str, object]],
    remove: ItemInteractionRow,
    *before: ItemInteractionRow,
) -> ItemInteractionRow:
    """Give an ordered list's entry its actions menu: move up, move down, remove."""
    menu = list(before)
    name, data = move
    for direction, label, tooltip in move_controls(
        index, count, "Move this entry earlier.", "Move this entry later."
    ):
        menu.append(
            row(direction, label, tooltip, act(name, direction=direction, **data))
        )
    entry.menu = [
        ItemInteractionMenuEntry(
            id=item.id, label=item.label, tooltip=item.tooltip, action=item.action
        )
        for item in (*menu, remove)
    ]
    return entry


def describe(part: dict[str, Any], name: Callable[[str], str] = str) -> str:
    """Describe one trigger, condition or action as a phrase.

    `name` turns a sound reference into the name players know it by.
    """
    kind = RULE_KINDS.get(part["kind"])
    if kind is None:
        return f"unavailable {part['kind']}"
    args = dict(part.get("args", {}))
    for field in kind.fields:
        if field.get("valueType") == "sound" and args.get(field["id"]):
            args[field["id"]] = name(args[field["id"]])
    text = kind.describe(args)
    if part.get("label"):
        text = f"{part['label']}: {text}"
    if part.get("negate"):
        text = f"not {text}"
    if own := part.get("conditions"):
        text += ", only if " + " and ".join(describe(c, name) for c in own)
    return text


def summarize(rule: dict[str, Any], name: Callable[[str], str] = str) -> str:
    """Read a rule as one sentence."""
    sentence = f"When {describe(rule['when'], name).removeprefix('When ')}"
    if rule["conditions"]:
        sentence += ", if " + " and ".join(
            describe(p, name) for p in rule["conditions"]
        )
    sentence += ", " + (
        ", then ".join(describe(p, name) for p in rule["actions"]) or "do nothing"
    )
    return sentence if sentence.endswith((".", "!", "?")) else sentence + "."


def _kind_field(role: str) -> dict[str, Any]:
    return {
        "label": "Kind",
        "valueType": "list",
        "options": [
            {"id": k.kind, "label": k.label, "tooltip": k.help}
            for k in RULE_KINDS.values()
            if k.role == role
        ],
        "tooltip": "What this part does. Changing it resets its settings.",
    }


def _new_part(role: str, kind_name: str | None = None) -> dict[str, Any]:
    kind = RULE_KINDS.get(kind_name or "") or next(
        k for k in RULE_KINDS.values() if k.role == role
    )
    part: dict[str, Any] = {"kind": kind.kind}
    if kind.fields:
        part["args"] = kind.resolve({})
    return part


def _variable_draft(declaration: dict[str, Any]) -> dict[str, Any]:
    initial = declaration.get("initial", "")
    return {
        "name": declaration["name"],
        "valueType": declaration["valueType"],
        "initial": ("on" if initial else "off")
        if isinstance(initial, bool)
        else str(initial),
        "options": join_choices(declaration.get("options", [])),
        "shown": bool(declaration.get("shown")),
    }


def _declarations(drafts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return validate_variables(
        [
            {
                "name": entry["name"],
                "valueType": entry["valueType"],
                **({"initial": entry["initial"]} if entry["initial"] != "" else {}),
                **(
                    {"options": entry["options"]}
                    if entry["valueType"] == "list"
                    else {}
                ),
                "shown": entry.get("shown") is True,
            }
            for entry in drafts
        ]
    )


class RulesEditor:
    """Serve the `rules.*` item interaction actions for one runtime."""

    def __init__(self, runtime: ItemRuntime) -> None:
        self.runtime = runtime

    def sound_name(self, reference: str) -> str:
        """Name a sound reference the way the sound chooser does."""
        found = (
            self.runtime.host.sound_library.find(reference.removeprefix("sound:"))
            if reference.startswith("sound:")
            else None
        )
        return found.name if found else reference

    def _describe(self, part: dict[str, Any]) -> str:
        return describe(part, self.sound_name)

    def _selects(self, value: object) -> bool:
        """Whether a sound value can name a playlist, so a selection mode applies."""
        if not isinstance(value, str):
            return False
        found = (
            self.runtime.host.sound_library.find(value.removeprefix("sound:"))
            if value.startswith("sound:")
            else None
        )
        return is_placeholder(value) or (found is not None and found.kind == "playlist")

    @staticmethod
    def _sound_templates(item: WorldItem) -> list[ItemInteractionInsert]:
        """Placeholders a sound field offers: {result} and text or list variables."""
        return [
            ItemInteractionInsert(
                label="Result",
                value="{result}",
                tooltip="Play the library sound named by an earlier action's result, such as a Pick.",
            ),
            *(
                ItemInteractionInsert(
                    label=f"Variable, {entry['name']}",
                    value=f"{{var:{entry['name']}}}",
                    tooltip=f"Play the library sound named by {entry['name']}, a {entry['valueType']} variable.",
                )
                for entry in item.params.get("ruleVariables", [])
                if entry["valueType"] in ("text", "list")
            ),
        ]

    def _sound_value(self, item: WorldItem, meta: dict[str, Any], value: str) -> str:
        """The stored form of a sound choice, or ValueError.

        Empty, a library reference the field's purpose allows, or one of the
        field's offered placeholders, matched without regard to capitals.
        """
        text = value.strip()
        if not text:
            return ""
        if text.startswith("sound:"):
            self.runtime.host.sound_library.validate_reference(
                text, meta.get("soundPurpose", "one-shot")
            )
            return text
        if meta.get("variables"):
            return self.runtime.rules.sound_placeholder(item, text)
        raise ValueError("Choose this sound from the sound library.")

    def _sound_choice(self, meta: dict[str, Any], value: str) -> tuple[str, str]:
        """Use the chooser's current value and label after a variable changes case."""
        matches = [
            i
            for i in meta.get("templates", [])
            if i.value.casefold() == value.casefold()
        ]
        if matches:
            chosen = next((i for i in matches if i.value == value), matches[0])
            return chosen.value, chosen.label
        return value, self.sound_name(value) if value else "none"

    def _summarize(self, rule: dict[str, Any]) -> str:
        return summarize(rule, self.sound_name)

    # Access

    def permission_error(self, client: ClientConnection, item: WorldItem) -> str | None:
        """Return why this client may not author rules on the item, or None."""
        if "rules" not in item.params:
            return "This item has no rules."
        if not self.runtime.client_has_permission(client, "item.rules"):
            return "You do not have permission to edit item rules."
        if not self.runtime._item_permission(client, item, "edit"):
            return "You do not have permission to edit this item."
        if not self.runtime.can_edit_definition(client, item):
            return "Detach this item before editing its shared rules or variables."
        return None

    @staticmethod
    def owns(action: InteractionAction) -> bool:
        """Whether an interaction action belongs to the rules editor."""
        return action.id.startswith(PREFIX)

    # Session draft

    @staticmethod
    def _state(client: ClientConnection, item: WorldItem) -> dict[str, Any]:
        state = client.rules_editor
        if state is None or state.get("itemId") != item.id:
            state = {"itemId": item.id, "rule": None, "variables": None}
            client.rules_editor = state
        # Choices such as the item list are offered from where this person is.
        state["client"] = client
        return state

    def _rule(self, state: dict[str, Any]) -> dict[str, Any]:
        if state["rule"] is None:
            raise ValueError("That rule is no longer open.")
        return state["rule"]["draft"]

    def _part(
        self, state: dict[str, Any], data: dict[str, str]
    ) -> tuple[str, int, dict]:
        rule = self._rule(state)
        section = data.get("section", "")
        if section not in SECTIONS:
            raise ValueError("That part is no longer open.")
        if section == "when":
            return section, 0, rule["when"]
        index = int(data.get("index", "-1"))
        if not 0 <= index < len(rule[section]):
            raise ValueError("That part is no longer open.")
        part = rule[section][index]
        if "cond" in data:
            # One of an action's own conditions.
            own = part.get("conditions", []) if section == "actions" else []
            cond = int(data["cond"])
            if not 0 <= cond < len(own):
                raise ValueError("That part is no longer open.")
            return section, index, own[cond]
        return section, index, part

    @staticmethod
    def _role(data: dict[str, str]) -> str:
        return "condition" if "cond" in data else SECTIONS[data["section"]]

    # Entry point

    async def interact(
        self,
        client: ClientConnection,
        item: WorldItem,
        action: InteractionAction,
        value: str | None,
    ) -> ItemInteractionResult:
        """Apply one rules action and return the screen to show next."""
        if error := self.permission_error(client, item):
            raise ValueError(error)
        state = self._state(client, item)
        name, data = action.id.removeprefix(PREFIX), action.data
        handler = getattr(self, f"_do_{name}", None)
        if handler is None:
            raise ValueError("This rules action is not available.")
        return await handler(client, item, state, data, value)

    # Rule list

    async def _do_list(self, client, item, state, data, value) -> ItemInteractionResult:
        if data.get("fresh"):
            state.update(rule=None, variables=None)
        view = self._list_view(client, item)
        return ItemInteractionResult(
            view=view,
            message=f"{view.title}. {view.rows[0].label}" if data.get("fresh") else "",
        )

    def _list_view(
        self, client: ClientConnection, item: WorldItem
    ) -> ItemInteractionView:
        rules = item.params["rules"]
        rows = [row("add", "Add rule", "Start a new rule.", act("edit"))]
        for index, rule in enumerate(rules):
            rule_id = rule["id"]
            menu = self._rule_menu(rule_id)
            rows.append(
                ordered(
                    row(
                        f"rule:{rule_id}",
                        f"{index + 1}. {'' if rule['enabled'] else 'Off. '}{self._summarize(rule)}",
                        "Edit, test or delete this rule. Its actions menu also moves it.",
                        act("menu", rule=rule_id),
                    ),
                    index,
                    len(rules),
                    ("move", {"rule": rule_id}),
                    menu[-1],
                    *menu[:-1],
                )
            )
        rows.append(
            self._field_row("watch", WATCH, client.rule_watch == item.id, act("watch"))
        )
        return self._view("rules.list", "Rules", rows, back=None)

    async def _do_watch(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        client.rule_watch = None if client.rule_watch == item.id else item.id
        on = client.rule_watch == item.id
        return ItemInteractionResult(
            view=self._list_view(client, item), message="on" if on else "off"
        )

    def _stored(self, item: WorldItem, rule_id: str) -> tuple[int, dict[str, Any]]:
        for index, rule in enumerate(item.params["rules"]):
            if rule["id"] == rule_id:
                return index, rule
        raise ValueError("That rule no longer exists.")

    @staticmethod
    def _rule_menu(rule_id: str) -> list[ItemInteractionRow]:
        """A rule's actions, shared by its menu screen and its actions menu."""
        return [
            row("edit", "Edit", "Change this rule.", act("edit", rule=rule_id)),
            row(
                "check",
                "Check",
                "Hear whether this rule would run for you now, step by step. Nothing happens: actions are only named, chance always passes, and cooldown and once-per-person memory are ignored and left unchanged.",
                act("test", rule=rule_id),
            ),
            row(
                "run",
                "Run now",
                "Run this rule for real as if you had used the item, and hear each step. Cooldown, chance and once-per-person memory apply.",
                act("test", rule=rule_id, real=1),
            ),
            row(
                "delete",
                "Delete",
                "Remove this rule after confirmation.",
                act("delete", rule=rule_id),
            ),
        ]

    async def _do_menu(self, client, item, state, data, value) -> ItemInteractionResult:
        rule_id = data.get("rule", "")
        _, rule = self._stored(item, rule_id)
        rows = self._rule_menu(rule_id)
        view = self._view("rules.menu", self._summarize(rule), rows, back=act("list"))
        return ItemInteractionResult(view=view, message=f"{view.title} Edit")

    async def _do_test(self, client, item, state, data, value) -> ItemInteractionResult:
        _, rule = self._stored(item, data.get("rule", ""))
        result = await self._do_menu(client, item, state, data, value)
        if data.get("real"):
            # A real run may wait, so it runs as an owned firing outside this
            # request and sends its trace like a watched rule.
            self.runtime.rules.run_now(item, rule["id"], client)
            return ItemInteractionResult(view=result.view, message="Running.")
        trace = await self.runtime.rules.run_rule(item, rule, client, dry_run=True)
        return ItemInteractionResult(view=result.view, message=" ".join(trace))

    async def _do_move(self, client, item, state, data, value) -> ItemInteractionResult:
        index, _ = self._stored(item, data.get("rule", ""))
        rules = deepcopy(item.params["rules"])
        target = shift(
            rules,
            index,
            str(data.get("direction", "")),
            "The rule cannot move further.",
        )
        await self._commit(client, item, {"rules": rules})
        view = self._list_view(client, item)
        view.focus = f"rule:{rules[target]['id']}"
        return ItemInteractionResult(view=view, message=f"Moved to {target + 1}.")

    async def _do_delete(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        _, rule = self._stored(item, data.get("rule", ""))
        view = ItemInteractionView(
            id="rules.delete",
            kind="confirm",
            title="Delete rule",
            message=f"Delete rule: {self._summarize(rule)}",
            back=act("menu", rule=rule["id"]),
            submit=act("delete_confirmed", rule=rule["id"]),
            requiresProximity=False,
        )
        return ItemInteractionResult(view=view)

    async def _do_delete_confirmed(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        index, _ = self._stored(item, data.get("rule", ""))
        rules = deepcopy(item.params["rules"])
        del rules[index]
        await self._commit(client, item, {"rules": rules})
        return ItemInteractionResult(
            view=self._list_view(client, item), message="Rule deleted."
        )

    # Rule draft

    async def _do_edit(self, client, item, state, data, value) -> ItemInteractionResult:
        rule_id = data.get("rule")
        if rule_id:
            _, stored = self._stored(item, rule_id)
            draft = deepcopy(stored)
        else:
            if len(item.params["rules"]) >= MAX_RULES:
                raise ValueError(f"An item holds up to {MAX_RULES} rules.")
            draft = {
                "id": f"rule-{uuid.uuid4().hex[:12]}",
                "enabled": True,
                "when": _new_part("trigger"),
                "conditions": [],
                "actions": [],
                "cooldownMs": 0,
            }
        state["rule"] = {"draft": draft, "base": str(item.version)}
        return self._rule_result(item, state, announce=True)

    def _rule_result(
        self, item, state, *, message: str | None = None, announce=False, focus=""
    ) -> ItemInteractionResult:
        rule = self._rule(state)
        rows = [
            self._field_row(
                "enabled", ENABLED, rule["enabled"], act("set", field="enabled")
            ),
            row(
                "when",
                f"Trigger: {self._describe(rule['when'])}",
                self._help(rule["when"]),
                act("part", section="when"),
            ),
        ]
        for section, prefix in (("conditions", "If"), ("actions", "Then")):
            for index, part in enumerate(rule[section]):
                rows.append(
                    ordered(
                        row(
                            f"{section}:{index}",
                            f"{prefix}: {self._describe(part)}",
                            self._help(part),
                            act("part", section=section, index=index),
                        ),
                        index,
                        len(rule[section]),
                        ("shift", {"section": section, "index": index}),
                        row(
                            "remove",
                            "Remove",
                            "Remove this part from the rule.",
                            act("remove", section=section, index=index),
                        ),
                        *(self._action_menu(index) if section == "actions" else ()),
                    )
                )
            noun = "condition" if section == "conditions" else "action"
            rows.append(
                row(
                    f"add:{section}",
                    f"Add {noun}",
                    f"Add a {noun}. A rule holds up to {SECTION_LIMITS[section]}.",
                    act("add", section=section),
                )
            )
        rows += [
            self._field_row(
                "cooldownMs",
                COOLDOWN,
                rule["cooldownMs"],
                act("set", field="cooldownMs"),
            ),
            row(
                "save",
                "Save rule",
                "Save this rule to the item. You become its author.",
                act("save"),
            ),
        ]
        view = self._view("rules.rule", "Edit rule", rows, back=act("leave"))
        view.focus = focus
        text = (
            message
            if message is not None
            else (f"Edit rule. {rows[0].label}" if announce else "")
        )
        return ItemInteractionResult(view=view, message=text)

    def _help(self, part: dict[str, Any]) -> str:
        kind = RULE_KINDS.get(part["kind"])
        return kind.help if kind else "This kind is not available on this grid."

    async def _do_part(self, client, item, state, data, value) -> ItemInteractionResult:
        return self._part_result(item, state, data, announce=True)

    def _part_result(
        self, item, state, data, *, message: str | None = None, announce=False
    ) -> ItemInteractionResult:
        section, index, part = self._part(state, data)
        where: dict[str, object] = {"section": section, "index": index}
        if "cond" in data:
            where["cond"] = data["cond"]
        role = self._role(data)
        kind = RULE_KINDS.get(part["kind"])
        kind_field = _kind_field(role)
        rows = [
            self._field_row(
                "kind", kind_field, part["kind"], act("set", field="kind", **where)
            )
        ]
        if role == "condition":
            rows.append(
                self._field_row(
                    "negate",
                    NEGATE,
                    bool(part.get("negate")),
                    act("set", field="negate", **where),
                )
            )
        args = part.get("args", {})
        for field in self._arg_fields(item, kind, args, state):
            rows.append(
                self._field_row(
                    f"arg:{field['id']}",
                    field,
                    args.get(field["id"]),
                    act("set", field=f"arg:{field['id']}", **where),
                )
            )
        if role == "action":
            own = part.get("conditions", [])
            for cond, condition in enumerate(own):
                rows.append(
                    row(
                        f"cond:{cond}",
                        f"Only if: {self._describe(condition)}",
                        self._help(condition),
                        act("part", **where, cond=cond),
                    )
                )
            rows.append(
                row(
                    "add_condition",
                    "Add condition",
                    "Check something just before this action. If any of its "
                    f"conditions fails, only this action is skipped. Up to {MAX_ACTION_CONDITIONS}.",
                    act("add_condition", **where),
                )
            )
            # After the action's own settings, so its fields keep their places.
            rows.append(
                self._field_row(
                    "label",
                    LABEL,
                    part.get("label", ""),
                    act("set", field="label", **where),
                )
            )
        if section != "when":
            rows += [
                row(
                    "remove",
                    "Remove",
                    "Remove this part from the rule.",
                    act("remove", **where),
                ),
            ]
        title = "Trigger" if section == "when" else role.title()
        back = (
            act("part", section=section, index=index)
            if "cond" in data
            else act("draft")
        )
        view = self._view(
            # Per rule, so another rule's part doesn't reopen on a remembered row.
            f"rules.part.{self._rule(state)['id']}.{section}.{index}"
            + (f".{data['cond']}" if "cond" in data else ""),
            title,
            rows,
            back=back,
        )
        text = (
            message
            if message is not None
            else (f"{title}. {rows[0].label}" if announce else "")
        )
        return ItemInteractionResult(view=view, message=text)

    def _arg_fields(
        self,
        item: WorldItem,
        kind: RuleKind | None,
        args: dict[str, Any],
        state: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """The kind's visible fields, with choices that depend on the item filled in."""
        if kind is None:
            return []
        fields = []
        for field in kind.fields:
            if not _visible(args, field.get("visibleWhen", {})):
                continue
            if (source := field.get("selectsFrom")) and not self._selects(
                args.get(source)
            ):
                continue
            if field.get("valueType") == "sound" and field.get("variables"):
                field = {**field, "templates": self._sound_templates(item)}
            if field.get("choicesFrom") == "switches":
                field = {**field, "valueType": "list", "options": switch_fields(item)}
            elif field.get("choicesFrom") == "labels":
                rule = (state.get("rule") or {}).get("draft") or {"actions": []}
                field = {
                    **field,
                    "valueType": "list",
                    "options": [a["label"] for a in rule["actions"] if a.get("label")],
                }
            elif field.get("choicesFrom") == "items":
                field = {
                    **field,
                    "valueType": "list",
                    "options": self.runtime.host.item_choices(state["client"]),
                }
            fields.append(field)
        return fields

    async def _do_draft(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        return self._rule_result(item, state)

    async def _do_add(self, client, item, state, data, value) -> ItemInteractionResult:
        rule = self._rule(state)
        section = data.get("section", "")
        if section not in SECTION_LIMITS:
            raise ValueError("That part is no longer open.")
        if len(rule[section]) >= SECTION_LIMITS[section]:
            raise ValueError(f"A rule holds up to {SECTION_LIMITS[section]} {section}.")
        rule[section].append(_new_part(SECTIONS[section]))
        return self._part_result(
            item,
            state,
            {"section": section, "index": str(len(rule[section]) - 1)},
            announce=True,
        )

    @staticmethod
    def _action_menu(index: int) -> tuple[ItemInteractionRow, ...]:
        """An action row's own entries, before its move and remove entries."""
        return (
            row(
                "insert",
                "Add action here",
                "Add a new action before this one and open it.",
                act("insert", section="actions", index=index),
            ),
            row(
                "duplicate",
                "Duplicate",
                "Add a copy of this action, with its conditions, right after it. "
                "The copy has no label.",
                act("duplicate", section="actions", index=index),
            ),
        )

    def _room_for_action(self, state) -> list[dict[str, Any]]:
        actions = self._rule(state)["actions"]
        if len(actions) >= SECTION_LIMITS["actions"]:
            raise ValueError(f"A rule holds up to {SECTION_LIMITS['actions']} actions.")
        return actions

    async def _do_insert(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        section, index, _ = self._part(state, data)
        if section != "actions" or "cond" in data:
            raise ValueError("That part is no longer open.")
        self._room_for_action(state).insert(index, _new_part("action"))
        return self._part_result(
            item, state, {"section": section, "index": str(index)}, announce=True
        )

    async def _do_duplicate(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        section, index, action = self._part(state, data)
        if section != "actions" or "cond" in data:
            raise ValueError("That part is no longer open.")
        copy = deepcopy(action)
        # Labels are unique in a rule; Go to actions keep pointing at the original.
        copy.pop("label", None)
        self._room_for_action(state).insert(index + 1, copy)
        return self._rule_result(
            item, state, message="Duplicated.", focus=f"actions:{index + 1}"
        )

    async def _do_add_condition(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        section, index, action = self._part(state, data)
        if section != "actions" or "cond" in data:
            raise ValueError("That part is no longer open.")
        own = action.setdefault("conditions", [])
        if len(own) >= MAX_ACTION_CONDITIONS:
            raise ValueError(
                f"An action holds up to {MAX_ACTION_CONDITIONS} conditions."
            )
        own.append(_new_part("condition"))
        return self._part_result(
            item,
            state,
            {"section": section, "index": str(index), "cond": str(len(own) - 1)},
            announce=True,
        )

    async def _do_shift(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        section, index, _ = self._part(state, data)
        parts = self._rule(state)[section]
        target = shift(parts, index, str(data.get("direction", "")))
        return self._rule_result(
            item, state, message=f"Moved to {target + 1}.", focus=f"{section}:{target}"
        )

    async def _do_remove(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        section, index, _ = self._part(state, data)
        if "cond" in data:
            action = self._rule(state)[section][index]
            del action["conditions"][int(data["cond"])]
            if not action["conditions"]:
                del action["conditions"]
            where = {"section": section, "index": str(index)}
            return self._part_result(item, state, where, message="Removed.")
        del self._rule(state)[section][index]
        return self._rule_result(item, state, message="Removed.")

    async def _do_leave(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        if state["rule"] is not None and self._rule_dirty(item, state):
            return self._discard_view("rule")
        state["rule"] = None
        return ItemInteractionResult(view=self._list_view(client, item), message="")

    def _rule_dirty(self, item: WorldItem, state: dict[str, Any]) -> bool:
        draft = self._rule(state)
        stored = next((r for r in item.params["rules"] if r["id"] == draft["id"]), None)
        return (
            stored is None
            or validate_rules([draft])[0] | {"authorId": stored["authorId"]} != stored
        )

    def _discard_view(self, what: str) -> ItemInteractionResult:
        back = act("draft") if what == "rule" else act("variables", keep=1)
        view = ItemInteractionView(
            id=f"rules.discard.{what}",
            kind="confirm",
            title="Discard changes",
            message="Discard your unsaved changes?",
            back=back,
            submit=act("discard", what=what),
            requiresProximity=False,
        )
        return ItemInteractionResult(view=view)

    async def _do_discard(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        what = "rule" if data.get("what") == "rule" else "variables"
        state[what] = None
        return ItemInteractionResult(
            view=self._list_view(client, item),
            message="Changes discarded.",
            close=what == "variables",
        )

    async def _do_save(self, client, item, state, data, value) -> ItemInteractionResult:
        held = state["rule"]
        if held is None:
            raise ValueError("That rule is no longer open.")
        if held["base"] != str(item.version):
            held["base"] = str(item.version)
            raise ValueError(STALE)
        draft = {**held["draft"], "authorId": client.user_id or client.id}
        rules = deepcopy(item.params["rules"])
        index = next((i for i, r in enumerate(rules) if r["id"] == draft["id"]), None)
        if index is None or draft["actions"] != rules[index]["actions"]:
            self._recheck_sounds(item, draft)
        if index is None:
            rules.append(draft)
        else:
            rules[index] = draft
        await self._commit(client, item, {"rules": rules})
        state["rule"] = None
        return ItemInteractionResult(
            view=self._list_view(client, item),
            message=f"Saved. {self._summarize(draft)}",
        )

    def _recheck_sounds(self, item: WorldItem, draft: dict[str, Any]) -> None:
        """Recheck the draft against the current catalog and declared variables."""
        for number, part in enumerate(draft["actions"], start=1):
            kind = RULE_KINDS.get(part["kind"])
            for field in kind.fields if kind else ():
                if field.get("valueType") != "sound":
                    continue
                value = part["args"][field["id"]]
                try:
                    self._sound_value(item, field, value)
                except ValueError as exc:
                    raise ValueError(
                        f"Action {number}, {field['label']}: {exc}"
                    ) from exc

    # Variables

    async def _do_variables(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        if state["variables"] is None or not data.get("keep"):
            state["variables"] = {
                "draft": [_variable_draft(d) for d in item.params["ruleVariables"]],
                "base": str(item.version),
            }
        return self._variables_result(item, state, announce=not data.get("keep"))

    def _variables_result(
        self, item, state, *, message: str | None = None, announce=False, focus=""
    ) -> ItemInteractionResult:
        drafts = state["variables"]["draft"]
        current = self.runtime.rules.variables(item)
        rows = []
        for index, entry in enumerate(drafts):
            now = current.get(entry["name"])
            now_text = (
                ""
                if now is None
                else f", now {display_value(now, {'valueType': 'boolean'} if isinstance(now, bool) else {})}"
            )
            rows.append(
                ordered(
                    row(
                        f"var:{index}",
                        f"{entry['name']}, {entry['valueType']}, starts at {entry['initial'] or 'default'}{now_text}",
                        "Change this variable's name, type or starting value.",
                        act("variable", index=index),
                    ),
                    index,
                    len(drafts),
                    ("shift_variable", {"index": index}),
                    row(
                        "remove",
                        "Remove",
                        "Remove this variable.",
                        act("remove_variable", index=index),
                    ),
                )
            )
        rows += [
            row(
                "add",
                "Add variable",
                f"Declare a new variable. An item holds up to {MAX_VARIABLES}.",
                act("add_variable"),
            ),
            row(
                "save",
                "Save variables",
                "Save these declarations to the item.",
                act("save_variables"),
            ),
            row(
                "reset",
                "Reset values and memory",
                "Return every variable to its starting value and forget who has triggered once-per-person rules. This does not change the item's revision.",
                act("reset"),
            ),
        ]
        view = self._view(
            "rules.variables", "Variables", rows, back=act("leave_variables")
        )
        view.focus = focus
        text = (
            message
            if message is not None
            else (f"Variables. {rows[0].label}" if announce else "")
        )
        return ItemInteractionResult(view=view, message=text)

    def _variable_entry(self, state, data) -> tuple[int, dict[str, Any]]:
        drafts = (state["variables"] or {}).get("draft", [])
        index = int(data.get("index", "-1"))
        if not 0 <= index < len(drafts):
            raise ValueError("That variable is no longer open.")
        return index, drafts[index]

    async def _do_variable(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        return self._variable_result(state, data, announce=True)

    def _variable_result(
        self, state, data, *, message: str | None = None, announce=False
    ) -> ItemInteractionResult:
        index, entry = self._variable_entry(state, data)
        rows = [
            self._field_row(
                key, field, entry[key], act("set", field=f"var:{key}", index=index)
            )
            for key, field in VARIABLE_FIELDS.items()
            if _visible(entry, field.get("visibleWhen", {}))
        ]
        rows.append(
            row(
                "remove",
                "Remove",
                "Remove this variable.",
                act("remove_variable", index=index),
            )
        )
        view = self._view(
            f"rules.variable.{index}", "Variable", rows, back=act("variables", keep=1)
        )
        text = (
            message
            if message is not None
            else (f"Variable. {rows[0].label}" if announce else "")
        )
        return ItemInteractionResult(view=view, message=text)

    async def _do_add_variable(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        drafts = state["variables"]["draft"]
        if len(drafts) >= MAX_VARIABLES:
            raise ValueError(f"An item holds up to {MAX_VARIABLES} variables.")
        names = {entry["name"] for entry in drafts}
        number = next(n for n in range(1, MAX_VARIABLES + 2) if f"var{n}" not in names)
        drafts.append(
            {
                "name": f"var{number}",
                "valueType": "number",
                "initial": "0",
                "options": "",
                "shown": False,
            }
        )
        return self._variable_result(
            state, {"index": str(len(drafts) - 1)}, announce=True
        )

    async def _do_shift_variable(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        index, _ = self._variable_entry(state, data)
        drafts = state["variables"]["draft"]
        target = index - 1 if data.get("direction") == "up" else index + 1
        if not 0 <= target < len(drafts):
            raise ValueError("It cannot move further.")
        drafts.insert(target, drafts.pop(index))
        return self._variables_result(
            item, state, message=f"Moved to {target + 1}.", focus=f"var:{target}"
        )

    async def _do_remove_variable(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        index, _ = self._variable_entry(state, data)
        del state["variables"]["draft"][index]
        return self._variables_result(item, state, message="Removed.")

    async def _do_leave_variables(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        held = state["variables"]
        stored = [_variable_draft(d) for d in item.params["ruleVariables"]]
        if held is not None and held["draft"] != stored:
            return self._discard_view("variables")
        state["variables"] = None
        # Variables is its own item action, so leaving it ends the interaction.
        return ItemInteractionResult(view=self._list_view(client, item), close=True)

    async def _do_save_variables(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        held = state["variables"]
        if held["base"] != str(item.version):
            held["base"] = str(item.version)
            raise ValueError(STALE)
        await self._commit(
            client, item, {"ruleVariables": _declarations(held["draft"])}
        )
        state["variables"] = None
        return ItemInteractionResult(
            view=self._list_view(client, item), message="Variables saved.", close=True
        )

    async def _do_reset(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        item.ruleState = {}
        for other in self.runtime.clients.values():
            other.rule_visits = {
                pair for pair in other.rule_visits if pair[0] != item.id
            }
        self.runtime.request_state_save()
        await self.runtime.rules.publish_shown(item)
        return self._variables_result(item, state, message="Values and memory reset.")

    # Field changes

    def _field(
        self, item, state, data
    ) -> tuple[dict[str, Any], Any, Any, ItemInteractionResult | None]:
        """Return (metadata, current value, setter, screen) for a field action."""
        field = data.get("field", "")
        if field in ("enabled", "cooldownMs"):
            rule = self._rule(state)
            meta = ENABLED if field == "enabled" else COOLDOWN
            return meta, rule[field], lambda v: rule.__setitem__(field, v), None
        if field.startswith("var:"):
            _, entry = self._variable_entry(state, data)
            key = field.removeprefix("var:")
            if key not in VARIABLE_FIELDS:
                raise ValueError("This field is no longer editable.")
            return (
                VARIABLE_FIELDS[key],
                entry[key],
                lambda v: entry.__setitem__(key, v if isinstance(v, bool) else str(v)),
                None,
            )
        _, _, part = self._part(state, data)
        if field == "negate":
            return (
                NEGATE,
                bool(part.get("negate")),
                lambda v: (
                    part.__setitem__("negate", v) if v else part.pop("negate", None)
                ),
                None,
            )
        if field == "label":
            if self._role(data) != "action":
                raise ValueError("This field is no longer editable.")
            return LABEL, part.get("label", ""), self._label_setter(state, part), None
        if field == "kind":
            role = self._role(data)
            meta = _kind_field(role)

            def set_kind(v: Any) -> None:
                kept = {
                    k: part[k] for k in ("negate", "conditions", "label") if k in part
                }
                part.clear()
                part.update(_new_part(role, str(v)))
                part.update(kept)

            return meta, part["kind"], set_kind, None
        kind = RULE_KINDS.get(part["kind"])
        arg = field.removeprefix("arg:")
        arg_meta = next(
            (
                f
                for f in self._arg_fields(item, kind, part.get("args", {}), state)
                if f["id"] == arg
            ),
            None,
        )
        if arg_meta is None:
            raise ValueError("This field is no longer editable.")
        return (
            arg_meta,
            part["args"].get(arg),
            lambda v: part["args"].__setitem__(arg, v),
            None,
        )

    def _label_setter(
        self, state: dict[str, Any], part: dict[str, Any]
    ) -> Callable[[Any], None]:
        """Set an action's label, unique in its rule, and carry Go to actions along."""

        def set_label(value: Any) -> None:
            new, old = str(value).strip(), part.get("label", "")
            actions = self._rule(state)["actions"]
            if new and any(
                a is not part and a.get("label", "").casefold() == new.casefold()
                for a in actions
            ):
                raise ValueError(f"Another action is already labelled {new}.")
            if new:
                part["label"] = new
            else:
                part.pop("label", None)
            if old and new:
                for action in actions:
                    args = action.get("args", {})
                    if (
                        action["kind"] == "go_to"
                        and args.get("target", "").casefold() == old.casefold()
                    ):
                        args["target"] = new

        return set_label

    def _screen_for(self, item, state, data, message: str) -> ItemInteractionResult:
        field = data.get("field", "")
        if field in ("enabled", "cooldownMs"):
            return self._rule_result(item, state, message=message)
        if field.startswith("var:"):
            return self._variable_result(state, data, message=message)
        return self._part_result(item, state, data, message=message)

    @staticmethod
    def _parse(meta: dict[str, Any], raw: str) -> Any:
        kind = meta.get("valueType")
        text = raw.strip()
        if kind in NUMERIC_TEMPLATE_TYPES and (
            meta.get("variables") or meta.get("optional")
        ):
            return normalize_number(meta, raw)
        if kind == "number":
            try:
                number = float(text)
            except ValueError as exc:
                raise ValueError(
                    f"{meta.get('label', 'Value')} needs a number."
                ) from exc
            return int(number) if number.is_integer() else number
        if kind == "boolean":
            return text.lower() in {"on", "true", "yes", "1"}
        return raw

    async def _do_set(self, client, item, state, data, value) -> ItemInteractionResult:
        meta, current, setter, _ = self._field(item, state, data)
        mode = data.get("mode", "")
        if mode == "adjust":
            if is_number_template(meta, current):
                raise ValueError(
                    f"{meta.get('label', 'This value')} uses a variable. Press Enter to edit it."
                )
            # An unset optional number starts stepping from 0.
            start = 0 if current == "" else current
            new = resolve_adjustment(start, meta, value or "", clamp=True)
        elif "value" in data:
            new = self._parse(meta, data["value"])
        elif value is not None:
            new = self._parse(meta, value)
        elif meta.get("valueType") == "boolean":
            new = not current
        elif meta.get("valueType") == "list":
            return self._options_view(meta, current, data)
        else:
            return self._text_view(item, meta, current, data)
        validate_field_value(meta, new)
        if meta.get("valueType") == "sound":
            sound = self._sound_value(item, meta, str(new))
            setter(sound)
            _, shown = self._sound_choice(meta, sound)
            return self._screen_for(item, state, data, shown)
        setter(new)
        shown = display_value(new, meta)
        return self._screen_for(item, state, data, shown)

    def _text_view(self, item, meta, current, data) -> ItemInteractionResult:
        location = {k: v for k, v in data.items() if k != "mode"}
        view = ItemInteractionView(
            id=f"rules.text.{data.get('field')}",
            kind="text",
            title=meta.get("label", "Value"),
            label=meta.get("label", "Value"),
            value="" if current is None else str(current),
            maxLength=int(meta.get("maxLength", 64)),
            submit=InteractionAction(id=PREFIX + "set", data=location),
            back=InteractionAction(id=PREFIX + "back_to", data=location),
            inserts=self._variables(item) if meta.get("variables") else [],
            requiresProximity=False,
        )
        return ItemInteractionResult(view=view)

    def _variables(self, item: WorldItem) -> list[ItemInteractionInsert]:
        """The variables rule text can use, with the item's saved declarations."""
        declared = [
            ItemInteractionInsert(
                label=entry["name"],
                value=f"{{var:{entry['name']}}}",
                tooltip=f"The current value of {entry['name']}, a {entry['valueType']} variable.",
            )
            for entry in item.params.get("ruleVariables", [])
        ]
        return [*BUILT_IN_VARIABLES, *declared]

    def _options_view(self, meta, current, data) -> ItemInteractionResult:
        location = {k: v for k, v in data.items() if k != "mode"}
        options = [
            o if isinstance(o, dict) else {"id": o, "label": o} for o in meta["options"]
        ]
        rows = [
            row(
                str(option["id"]),
                str(option.get("label", option["id"])),
                str(option.get("tooltip", "")),
                InteractionAction(
                    id=PREFIX + "set", data={**location, "value": str(option["id"])}
                ),
            )
            for option in options
        ]
        if not rows:
            raise ValueError("There is nothing to choose here.")
        view = self._view(
            f"rules.options.{data.get('field')}",
            meta.get("label", "Choose"),
            rows,
            back=InteractionAction(id=PREFIX + "back_to", data=location),
        )
        view.focus = str(current) if any(r.id == str(current) for r in rows) else ""
        selected = next((r.label for r in rows if r.id == str(current)), rows[0].label)
        return ItemInteractionResult(view=view, message=selected)

    async def _do_back_to(
        self, client, item, state, data, value
    ) -> ItemInteractionResult:
        meta, current, _, _ = self._field(item, state, data)
        return self._screen_for(
            item,
            state,
            data,
            f"{meta.get('label', 'Value')}, {display_value(current, meta)}",
        )

    # Shared

    def _field_row(
        self,
        row_id: str,
        meta: dict[str, Any],
        current: Any,
        action: InteractionAction,
    ) -> ItemInteractionRow:
        shown = display_value(current, meta) if current is not None else ""
        if meta.get("valueType") == "sound":
            current, shown = self._sound_choice(meta, shown)
        if meta.get("choicesFrom") == "items" and current:
            chosen = self.runtime.item_service.find_item(str(current))
            shown = chosen.title if chosen else "a removed item"
        label = (
            f"{meta.get('label', row_id)}, {shown}"
            if shown != ""
            else meta.get("label", row_id)
        )
        adjust = None
        if meta.get("valueType") in {"boolean", "number", "decimal", "list"}:
            adjust = InteractionAction(
                id=action.id, data={**action.data, "mode": "adjust"}
            )
        built = row(row_id, label, meta.get("tooltip", ""), action, adjust)
        if meta.get("valueType"):
            built.field = ItemInteractionField(
                valueType=meta["valueType"],
                value="" if current is None else str(current),
                range=meta.get("range"),
                options=[
                    ItemInteractionOption(
                        **(o if isinstance(o, dict) else {"id": o, "label": o})
                    )
                    for o in meta.get("options", [])
                ],
            )
        if meta.get("valueType") == "sound":
            built.sound = ItemInteractionSound(
                purpose=meta.get("soundPurpose", "one-shot"),
                value=str(current or ""),
                inserts=meta.get("templates", []),
            )
        return built

    @staticmethod
    def _view(
        view_id: str,
        title: str,
        rows: list[ItemInteractionRow],
        *,
        back: InteractionAction | None,
    ) -> ItemInteractionView:
        return ItemInteractionView(
            id=view_id,
            kind="list",
            title=title,
            rows=rows,
            back=back,
            requiresProximity=False,
        )

    async def _commit(
        self, client: ClientConnection, item: WorldItem, params: dict[str, Any]
    ) -> None:
        await self.runtime.edit_authored_params(client, item, params)

    def reconcile_rules(self, item: WorldItem, previous: list[dict]) -> None:
        """Keep action memory only for unchanged sequences."""
        old_actions = {r["id"]: r["actions"] for r in previous}
        # A Pick's place and an action's Once per person memory belong to its
        # rule's exact action sequence; any change to those actions starts them over.
        unchanged = {
            r["id"]
            for r in item.params.get("rules", [])
            if old_actions.get(r["id"]) == r["actions"]
        }
        if picks := item.ruleState.get("picks"):
            item.ruleState["picks"] = {k: v for k, v in picks.items() if k in unchanged}

        def kept(key: str) -> bool:
            rule_id, action, _ = key.partition("#")
            return not action or rule_id in unchanged

        if seen := item.ruleState.get("seen"):
            item.ruleState["seen"] = {k: v for k, v in seen.items() if kept(k)}
        for other in self.runtime.clients.values():
            other.rule_visits = {
                (item_id, key)
                for item_id, key in other.rule_visits
                if item_id != item.id or kept(key)
            }
