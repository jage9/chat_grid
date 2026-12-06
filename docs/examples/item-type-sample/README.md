# Sample Item Type Folder

This is a reference layout for adding a new server item type plugin.

## Folder Layout

- `definition.py`: static metadata/defaults/schema constants.
- `validator.py`: `validate_update(item, next_params)` normalization and validation.
- `actions.py`: `use_item(item, nickname, clock_formatter)` runtime behavior.
- `plugin.py`: registration payload consumed by plugin auto-discovery.

Use this folder as a copy template when creating a real item under:
`server/app/items/types/<item_type>/`.

## Capability composition

This counter keeps its unique increment action while composing the standard
`audio_emission` capability with `MESSAGE`. The message capability owns its
persisted text default, metadata, validation and secondary action. Copy
`capabilities.py` alongside the other package files. The catalog projects the
secondary-action offer from the composed action registration.
The server still checks current permissions and placement before dispatch.
