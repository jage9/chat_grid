# Menus, fields and authoring sessions

The grid owns the offers, field order, values, constraints, permissions and
revision used by an editor. The browser owns focus, held keys, text drafts and
device preferences. A visible row never grants permission to write: every
server handler validates the current entity and permissions again.

## Shared navigation and lifecycle

`listController.ts` supplies arrow navigation, first-letter search, Enter,
Escape and Space help. Escape works even when a refreshed list is empty.
`restoreMenuRowIndex` restores a stable row ID after a reorder or falls back to
the nearest remaining index after deletion. Domain controllers retain their
return destinations and transaction rules.

`menuSession.ts` owns nested menu requests and selection. It releases ownership
before running a selection/cancellation callback, so a callback can open a new
menu safely. Refresh and close require the original request identity; stale
callbacks cannot dismiss another feature's menu. Selection survives refresh by
ID. Disabled rows remain navigable for help and explain their unavailable
reason on selection. Empty menus announce their empty state and allow Escape.
Page navigation is configurable.

The option selector, confirmation controller, sound library, checkpoint pages
and administration root use this lifecycle. Their
public adapters preserve their existing return callbacks and mode names. Both
keyboard and touch dispatch the same mode input; there is no second touch
selection implementation. Confirmation still defaults to No.

## Fields and specialized controls

`fieldRegistry.ts` resolves projected field metadata to shared semantics:

| Field type | Control |
| --- | --- |
| text, protected | Length-validated text; protected presentation stays in its domain |
| number, integer, decimal, coordinate | Shared signed parsing, bounds and step controls |
| boolean, list, enumeration | Canonical choices and option selector |
| coordinates | Delegated transactional X/Y/Z coordinate editor |
| sound, effects | Existing sound picker and effect-chain editor |
| action, readonly | Domain action or inspection; reject text writes |

Registering a duplicate field type fails immediately. Unknown types fail
explicitly instead of silently becoming writable text. Specialized controls
keep their own previews and submit through the same authorized domain intent.
The registry does not decode media, mutate world state or grant permissions.

Platform, region, ambiance and the shared incline/travelator editor use the
registry for direct entry. Incline/travelator transactions explicitly retain
server normalization: typed decimal values travel unchanged to their
authoritative service and only accepted values are announced. Other editors
retain their existing domain validation adapters and reuse `propertyControls`
for ranges, relative intents, formatting, help and confirmation feedback.

`property_controls.validate_field_value` supplies server scalar validation for
builder and rectangle authoring. It supports string or labeled options and
rejects writes to action/read-only rows. Domain services still own geometry,
availability and mutation. `item_editor` adds current visibility and item
version checks before item validators. The shared capability metadata from
item packages feeds the same projection.

## Request and transaction ownership

`authoringRequests.ts` correlates writes with an editor session and selected
entity. It serializes relative adjustments where required, supports deliberate
concurrent writes, and retires older replies after a newer accepted response.
`builderFieldSession.ts` owns the inspect/set projection and queues relative
intents against the latest accepted revision. Leaving an editor clears pending
work; stale replies cannot reopen it. Server revision checks reject changes
from screens opened before another update or permission change. Sound-library
request promises, checkpoint restore completion, and administrative mutations
retain their domain correlation and cleanup; menu ownership does not replace
those transaction boundaries.

Do not collapse these domain transaction rules into menu focus: a checkpoint
restore, protected PIN confirmation and item adjustment have different commit
boundaries. They share navigation and confirmation while retaining those
rules. Numeric adjustment feedback comes from `announcePropertyAdjustment`;
navigation announces label plus value, and acceptance announces the value once.

## Inventory and migration boundaries

| Existing flows | Shared infrastructure and domain extension |
| --- | --- |
| Item list, management and inspector | List controls, server item metadata, item editor/version checks |
| Walls, embedded doors and ambiance | Builder field sessions, property controls, protected PIN flow |
| Platforms and regions | Rectangle projections, authoring requests, field registry, effects picker |
| Inclines and travelators | Shared draft entity controller and authoring service, field registry |
| Administration and roles | List controls, stable row restoration, permission-specific requests |
| Grid settings | Server field definitions and revision-bound settings, transactional coordinates |
| Sound library | Shared list/confirmation controls with media preview ownership |
| Checkpoints | Shared list/confirmation controls with restore revision and completion ownership |
| Effects | Shared list/property controls with ordered-chain revision and preview ownership |
| Piano | Item behavior hooks; instrument input remains specialized |

The nested-request lifecycle has been migrated for selectors, confirmations,
sound-library pages, checkpoint pages and the administration root. Other flows
use the existing shared navigation primitives and their domain-specific state
machines. This is an explicit migration boundary, not a
claim that all controller state has been replaced by `menuSession`.

## Regression coverage and corrected behavior

`menuSession.test.ts` covers request ownership, reordered/deleted rows, empty
menus, disabled choices and nested opening. `fieldRegistry.test.ts` covers signed
axes, delegated controls, choices and server-normalized decimals.
`test_field_contract.py` checks server scalar constraints and both forms of
option metadata. Existing builder/controller tests exercise queued changes,
stale replies, denials, permission changes and cancellation.

Returning from region effects now resolves the current region snapshot and
restores the effects row, including its updated name. Previously it captured
the old name and jumped to the first property. Shared option validation also
accepts string-valued choice metadata, which previously assumed dictionaries.

`coordinateEditor.ts` is the shared transactional coordinate picker. The agreed convention uses labeled signed X/Y/Z fields, direct entry and shared relative adjustments, followed by one Save. Teleporter Destination and grid Start square delegate their `coordinates` metadata to it. Domain validation still runs on the combined tuple and current permission/revision; partial axis edits never mutate the grid.
