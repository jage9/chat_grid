# Item Type Template

This page is the practical template for the current plugin-driven item architecture.

## Plain-English Flow

When adding a new item type:

1. Server item package
- Add `server/app/items/types/<item_type>/` with:
  - `definition.py` for metadata/constants
  - `validator.py` for item-specific `validate_update(item, next_params)`, when capabilities do not supply all validation
  - `actions.py` for item-specific actions, when shared capabilities do not supply them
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
- If the item needs custom client behavior, export `itemBehaviorPlugin` from `client/src/items/types/<item_type>/plugin.ts`. Declare the packet and command ids the package handles and construct its runtime in the package.
- Items with ordinary emitted sounds or playlists use the common emitter. A package that provides its own playback can declare `ownsItemPlayback` and return its runtime and layer. The registry supplies the listener position, layer changes, and teardown through the shared audio engine.

That is enough for a first working item type.

Generic actions can request a server-owned teleport by returning
`ItemUseResult.teleport_destination=(x, y, z)`. The shared transition runtime
owns destination checks, timing, position publication, and cleanup. The
`teleporter` package demonstrates this without an item-specific client module.

## Reference Sample Folder

The [display panel example](examples/item-session-panel/README.md) opens a
package-owned browser mode through an authorized item use. Its server view
declares a `sessionKind`. The browser package registers the same kind in
`sessionKinds` and declares an `item:<package>/<mode>` identifier in `modes`.
The matching result supplies the item and session IDs. Keep both until the
session closes, and verify both before releasing the mode or its return routes.

See `docs/examples/item-type-sample/` for a complete copyable folder.

## Minimal `plugin.py` Example

```py
from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from ...switch_capability import switch_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "type": "counter",
    "order": 25,
    "module": build_item_module(
        definition,
        capabilities=(emitter_capability(definition), switch_capability()),
        override_actions=("use_item",),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
```

## Checklist Before Commit

1. Add/adjust server tests for `use` and `update` validation.
2. Run `cd server && uv run --extra dev pytest`.
3. Run `cd client && npm run lint && npm run build`.
4. Update `docs/item-types.md` and `docs/item-schema.md` if behavior/defaults changed.

`build_item_module` composes only the capabilities explicitly supplied by the
package. `emitter_capability(definition)` owns emitter defaults, editable keys,
conditional metadata and validation. Use `always_visible=("emitRange",)` when
range also controls piano notes or a widget's use sound. `switch_capability()`
owns enabled state and the primary toggle action; radio selects its strict
invalid-value policy while retaining its own playback controls.

Composition follows declared capability order. Two capabilities cannot own the
same field or action. A type can override a capability action only by naming it
in `override_actions` and supplying its implementation. The counter example
composes emitter and switch fields but explicitly retains its increment action.
Type defaults and individual metadata properties override capability defaults;
a nested range record replaces the earlier range as a whole. Conditional metadata
adapters can change only their capability's fields. Validators return only their
owned state, and that validated state survives a type validator's parameter
filtering. Existing authored field order is retained and new capability fields
are appended once. `COMPOSED_CAPABILITIES` describes implementation composition;
`CAPABILITIES` continues to describe the type's effective gameplay operations.

`text_capability` can own a bounded text field and its private read action.
`TextPolicy` declares length, whitespace and empty-content rules with the domain's
own denial messages; it is also reusable for stored message entries and content
submitted through interactions. Signs retain untrimmed text and allow blank
content; whiteboards reject blank messages, check the original length, then trim
new submissions while leaving stored entries unchanged.

`interaction_capability` owns the `interact` callback and only the primary or
secondary entry actions explicitly requested. Entry actions open the callback's
server-authored view without extra speech or a use sound. The whiteboard retains
its own message IDs, stale-content checks and mutation logic. The counter uses a
secondary read entry alongside its overridden primary increment. Capabilities
can supply all validation, so a type with no extra domain fields needs no empty
validator or action module. A package with neither authored nor capability
validation is rejected.

The emitter capability registers the type with the shared playlist clock. A
type with its own sound fields, such as radio, can use `playback_capability()`
directly. The first active package starts the clock and the last one stops it.
Playback state belongs to each item and deletion releases its playhead.

A capability's synchronous `runtime_factory(services, kind, authored)` acquires idle
resources through `services.registration` and returns a `RuntimeHooks` record.
Start and item removal run in declared capability order followed by the authored
runtime. Shutdown drains all owners in reverse order. Other hooks require a
single provider. Use `override_runtime_hooks` to explicitly replace one
capability hook with the type's authored hook. The grid checks these contracts
when constructing the package and rolls back idle registrations on failure.

A runtime can supply `delete_error(item)` to withhold Delete and return the
same current reason when a player submits an older offer. An elevator checks
its riders and motion here. Its `validate_placement` checks shaft support at
the configured stops. Generic items validate their occupied cells at their own
elevation.

Packages can also declare behavior needed before a runtime exists. A
`hydrate(item, raw_params, geometry)` callback receives a staged item and a
read-only mapping of its saved fields. Capability hydrators run in declaration
order, then the authored hydrator runs. The grid publishes the replacement map
only after every staged item validates. Radio uses this hook to interpret its
old sound field names. After field hydration, a package can take responsibility
for the staged placement with `hydrate_placement(item, geometry)`. Elevators
use this hook to park and check the shaft. Other carried items use the ordinary
resting-position recovery.

Checkpoint validation uses the same placement owner against the staged
platforms. A package that supplies `hydrate_placement` must check its complete
support requirements there.

A package with historical public sound URLs may declare `LEGACY_SOUND_LINK`
as a `LegacySoundLink(parameter, id_prefix, title)`. The parameter identifies
an existing sound field. The synchronous title callback receives an isolated
saved item. Startup and checkpoint restore reuse matching catalog URLs, and
new resources use the package prefix and a hash of the canonical URL. Startup
saves the catalog before replacing the historical field.

`INSPECT_PROPERTIES` puts named readouts in order after the standard system
rows. A package with editable rectangular dimensions sets `VARIABLE_BOUNDS`.
Use `occupied_elevations(item)` to declare discrete levels such as elevator
stops. Listings, targeting and nearest-cell queries use the same geometry.

For package-owned durable data, declare an `ItemDataset` in the plugin's
`datasets` tuple. Its name determines the JSON filename. Its synchronous
constructor accepts a state path for a live world or `None` for staging. The
service exposes `state_file`, `dump_state()` and `restore_state(raw)`. A package
can add a display label and reference warnings for checkpoint previews.
The world store checks dataset identities before opening any package file and
registers each live/staged pair with the ordinary checkpoint services.
When a package is first installed into an active world generation, its staged
default seeds a missing dataset. An existing file must pass the package's
staging codec. Startup records membership in the generation manifest after
all new files are durable. A missing file listed in that manifest stops
startup so an operator can recover it.

The piano declares `PIANO_SONGS` and resolves the same instance with
`services.item_service.dataset(PIANO_SONGS)`. Recording, duplication and
deletion share this store. A failed duplicate save rolls back the copied song.
Live saves and checkpoint restores keep
the existing `piano_songs.json` filename and `piano_songs` manifest key.

For a periodic action, compose `timed_capability()` and give the authored runtime
a `periodic_action = PeriodicAction(interval, tick, on_error=...)`. The grid
constructs that runtime before its capability hooks. Startup calls the first
tick immediately and waits the full interval after each completion. The clock
supplies its one-second announcement check. The radio supplies its ten-second
metadata poll and its own error handler. Both retain their own cache cleanup.

For an actor who explicitly arms a nearby item, `watch_item_use` registers the
source and actor with the indexed proximity service. Keep its release handle
and own its scheduled use until deletion, disconnect or shutdown. The counter
example checks the current offer before arming. On entry, `perform_item_use`
rechecks session, item version and ordinary use rules under the world gate.
Package event subscriptions observe committed changes. [Event ordering and ownership](runtime-flow.md)

`destination_capability()` supplies the editable coordinates and primary use.
The ordinary teleport handler checks the current landing and moves the player.
The optional listening waypoint composes this same capability with a linked
playlist readout on secondary use. It resolves the operator and the public
source again for each request. [Listening waypoint example](examples/listening-waypoint/README.md)
