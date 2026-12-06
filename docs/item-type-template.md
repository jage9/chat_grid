# Item Type Template

This page is the practical template for the current plugin-driven item architecture.

## Plain-English Flow

When adding a new item type:

1. Server item package
- Add `server/app/items/types/<item_type>/` with:
  - `definition.py` for metadata/constants
  - `validator.py` for `validate_update(item, next_params)`
  - `actions.py` for `use_item(item, nickname, clock_formatter)`
  - `plugin.py` for registration

2. Server plugin file
- Add `server/app/items/types/<item_type>/plugin.py` exporting:
  - `type`
  - `order`
  - `module`

3. Shared type acceptance
- Item type ids are string-based in protocol/state models.
- For generic new types, no enum/union list updates are required.

4. Client runtime behavior (optional)
- Default: no item-specific client module needed.
- Add `client/src/items/types/<item_type>/behavior.ts` only if this item needs custom client runtime UX/audio logic (for example piano mode).

That is enough for a first working item type.

Generic actions can request a server-owned teleport by returning
`ItemUseResult.teleport_destination=(x, y, z)`. The shared transition runtime
owns destination checks, timing, position publication, and cleanup. The
`teleporter` package demonstrates this without an item-specific client module.

## Reference Sample Folder

See `docs/examples/item-type-sample/` for a complete copyable folder.

## Minimal `plugin.py` Example

```py
from ..plugin_helpers import build_item_module
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "type": "counter",
    "order": 25,
    "module": build_item_module(definition, validate_update=validator.validate_update, use_item=actions.use_item),
}
```

## Checklist Before Commit

1. Add/adjust server tests for `use` and `update` validation.
2. Run `cd server && uv run --extra dev pytest`.
3. Run `cd client && npm run lint && npm run build`.
4. Update `docs/item-types.md` and `docs/item-schema.md` if behavior/defaults changed.

`build_item_module` composes shared emitter defaults, editable keys, metadata, and validation into plugins by default. Radio opts out with `include_emit_controls=False`. Plugins whose validators already use the shared emit validators can set `validate_shared_emit=False` to avoid duplicate validation. Item-specific restrictions still apply, and shared emitter fields survive validators that filter their original parameter lists.

Use `always_visible_emit_keys` for existing controls that also serve another audio source, such as piano range, so clearing the optional sound does not hide those controls.
## Composing reusable fields and client runtime behavior

Server packages can pass `capabilities=(...)` to `build_item_module`. An
`ItemCapability` from `app.items.capabilities` owns named defaults, property
metadata, editable fields, and an optional normalizing validator. Capabilities
run in registration order, before item-specific validation. Duplicate names
and overlapping field ownership fail registration; item-authored defaults and
metadata explicitly override shared values. Nested defaults are copied per
module. Validators may only return fields owned by their capability.
Capabilities may also supply `actions` keyed by `use_item`,
`secondary_use_item` or `interact`. Duplicate action ownership is rejected;
an explicit action passed by the item package overrides a shared action.
`use_item` may be omitted when a composed capability supplies it. Authoritative
handlers still apply their existing permission and current-state validation.

The standard audio emitter uses this same composition path. An item can combine
it with a unique capability, for example:

```python
message = ItemCapability(
    name="message", defaults={"message": ""}, editable=("message",),
    metadata={"message": {"valueType": "text", "label": "Message"}},
)
module = build_item_module(
    definition, validate_update=validator.validate_update,
    use_item=actions.use_item, capabilities=(message,),
)
```

This composes message fields with the shared emitter; authorization and actions
remain in the item's existing authoritative handlers. This contract does not
grant additional session capabilities or permissions.

Client packages may export `itemBehaviorPlugin` from `types/<type>/plugin.ts`.
The behavior registry discovers packages, validates unique IDs and mode owners,
and constructs them in `(order, id)` order. See the piano package for a runtime
example. Shared server-authored interactions remain the final fallback. Runtime
hooks receive the existing focused `ItemBehaviorDeps`, including audio,
signaling, state and announcements, and participate in disconnect cleanup.

Server runtime packages opt in with `"runtime_factory": "create_runtime"` in
`ITEM_TYPE_PLUGIN`. Their `runtime.py` factory receives the shared item service
host and returns their runtime. Factories are loaded lazily after catalog
initialization, in item type order. The registered runtime participates in
`start`, awaited `shutdown`, optional awaited `client_disconnected(client)` and
`item_removed(item)` hooks. Cleanup hooks must tolerate repeated calls.
`handle_use(client, item)` can own a type's primary use after shared permission,
placement and transition checks. Ordinary actions can instead use
`after_use(services, client, item) -> bool` after their validated mutation; false
means the package has already supplied a denial response. `project_item(item)`
returns package-owned outbound presentation fields. Piano and elevator provide
working examples. `before_secondary_use(services, client, item) -> bool`
handles package-specific status/metadata preparation after generic authorization;
true means the hook supplied the complete response. Elevator and radio use it.
`validate_update(services, current, candidate, params)` rechecks runtime-specific
constraints before the candidate commits; elevator uses this for occupied cars
and supported stops. `prepare_add(client, candidate)` initializes package-owned
placement state before generic footprint validation, and
`placement_position(item)` supplies the position used in placement announcements.
`prepare_duplicate(client, candidate)` resets transient state before ordinary
type validation. `commit_duplicate(candidate)` runs only after validation and
footprint checks, before the item is published; it must roll back any package
persistence on failure and raise `ValueError` for a denial response. Piano's
independent song copy demonstrates this boundary. Radio and elevator reset
copied metadata and car requests through the preparation hook.
Custom runtime packets use `packet_handlers(services)`, returning a mapping of
validated packet model classes to async `(client, packet)` handlers. Piano note
and recording packets and elevator floor selection use this registration;
duplicate runtime packet owners fail during construction. Handlers retain
authoritative checks and do not bypass the connection's packet validation.
