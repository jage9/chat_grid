# Sample Item Type Folder

This is a reference layout for adding a new server item type plugin.

## Folder Layout

- `definition.py`: static metadata/defaults/schema constants.
- `validator.py`: `validate_update(item, next_params)` normalization and validation.
- `actions.py`: `use_item(item, nickname)` runtime behavior.
- `plugin.py`: registration payload consumed by plugin auto-discovery.

Use this folder as a copy template when creating a real item under:
`server/app/items/types/<item_type>/`.


The example also demonstrates a discovered runtime. `runtime.py` registers the
validated `counter_pulse` request with an `item.use` grant and item-update budget.
Send its item ID, displayed version and request ID to request a delayed readout.
The package rechecks target/version/eligibility and returns the existing
`item_interaction_result` envelope. No global request union or dispatcher case is
needed. The runtime cancels its pending readouts on deletion, disconnect, restore
and shutdown. Use normal counter actions to change its value;
the readout does not bypass the normal mutation handler.

`counter_arm` takes the same item/version/request fields and opts the current
actor into a proximity trigger. Arm it while the ordinary use action is offered,
leave its source square, then return. The named watch schedules the existing use
action through the world gate; current permissions, version and proximity are
checked again. A field edit after arming requires arming the trigger again.
The package's declared `item_used` subscription tracks runtime-only statistics.
Watches and owned actions are released on deletion, disconnect, restore and
shutdown. No server dispatcher aliases or client packet bypasses are needed.

The plugin composes emitter and switch capabilities. Its explicit `use_item`
override preserves the counter increment action while reusing enabled state,
emitter validation and conditional controls. Neither a central type alias nor a
new dispatch branch is required. An increment advances the authored revision, so
an older property draft is rejected instead of overwriting the new value.

The example also composes an editable bounded `note` text field and an ordinary
secondary read interaction. Its primary action still increments. The same text
policy engine validates sign content and whiteboard messages, and the shared
interaction entry actions open both whiteboards and this counter. Native
`item_secondary_use` dispatch opens the view through the existing session and
permission checks; the package's `interact` function owns its readout.
