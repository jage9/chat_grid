# Shared menu and field authoring

`menuCursor.ts` owns selection and snapshots row identities before reconciliation.
This avoids resolving the previous selection from an already-mutated list.
Platform and region builder lists/properties use this cursor for navigation and
selection. Their server-authoritative mutation and placement rules remain in the
domain controllers and services.

`menuSession.ts` adds request ownership, entry/refresh/return selection, disabled
choices and help to the same cursor. Option selection and confirmation consume
that lifecycle. Closing a prior owner cannot close a replacement interaction.

`fieldRegistry.ts` selects shared direct-entry parsers and identifies delegated
pickers. Platform and region direct entry use it. Signed integral coordinates are
validated completely, decimals use shared range and step controls, and rejected
input remains in its editor. Sound, effects and coordinate pickers keep their
specialized transaction semantics rather than submitting ordinary text.

The initial migration intentionally leaves other controller families untouched;
subsequent changes will migrate their transactions and delegated handlers with
shared regression coverage before removing their former paths.

`coordinateEditor.ts` consumes MenuSession ownership and FieldRegistry axis parsing. Complete-tuple entry and individual axes edit one local draft; the domain callback commits only on Save. Metadata supplies coordinate limits and complete-entry length. The captured object version/settings revision is checked by the existing server handlers; rejected drafts remain available for explicit retry. Disconnect, restore, deletion and access revocation retire ownership so old completions cannot close newer interactions.


The field-session migration uses `fieldEditorSession.ts` for ambiance, platform,
region, wall, door and incline/travelator controllers. It owns ordinary text/numeric entry,
metadata-directed parsing, captured revisions, rejected draft review, accepted
feedback and delegated picker return/cleanup. Actual request correlation and
serialized relative-step queues remain in `authoringRequests.ts` and
`builderFieldSession.ts`: adapters retire replies there before invoking field
feedback. Draft geometry, saved-object mutations and refresh-on-return policies
remain explicit domain operations. This preserves server-normalized decimals:
shared draft controls send the typed finite value without snapping it locally.

Option, sound and effect pickers receive owned return callbacks. Replacing or
resetting the parent retires callbacks and closes only its own picker. Effects
return an owner-safe release handle, so teardown cannot stop another interaction's
preview. Stale text or choice rejection announces current accepted state and the
submitted draft; explicit retry uses the reviewed revision. Unrelated later
failures never resurrect an already accepted text draft.

Platform drafts retain their local geometry until Create; saved platforms and
regions retain the shared request tracker and queued relative updates. Cancel
returns to the selected field. Their mobile labels, signed entry and text limits
come from the same active field session as keyboard entry. Ambiance mobile entry
also consumes its session directly, including metadata limits and signed fields.

Wall authoring lives in `wallBuilderController.ts`; World Builder routes categories
and readouts. Walls and doors use the shared stable menu cursor before interpreting
field input. Wall properties and ordinary door fields use shared field entry and
captured revisions; sound, choice, confirmation and door-list returns carry owned
cleanup. Door PIN setup keeps its private buffer and confirmation transaction.
Neither a stale PIN reply nor shared scalar error feedback echoes a secret draft.

Effects and checkpoint label entry also consume the field session. Effects queue
relative keys through the shared request tracker and apply each step against the
accepted projection. A stale response that returns the chain announces the unsaved
draft without rebinding it to a positional stage or playing an acceptance cue.
An authoritative same-field rejection can retain the draft for explicit retry;
denial or deletion closes the editor and preview. Checkpoints retain their capture,
preview and restore transactions; label failure preserves text, and menu and
confirmation return paths preserve selection through the shared cursor/session.

Grid settings uses the same scalar field session and stable cursor. Coordinate
entry delegates its lifetime to the session while retaining the grid's async
completion and numeric revision contract. Stale scalar drafts remain editable
after current-value review; a withdrawn field retires its editor. Picker replacement
and revocation close only the owned coordinate interaction and retire old callbacks.
If a response omits the authoritative revision, the draft remains visible and
writes stay disabled until settings are reopened with a valid revision.

Administration uses stable cursors for root actions, roles, permissions, replacement
roles, users, role assignment and account confirmations. Role and user IDs retain
selection through reordered projections. Role-name entry consumes the shared field
session with server-projected minimum and maximum lengths; denied creation retains
the draft, while revocation and teardown retire it. Permission feedback announces
the accepted value once, and denied feedback uses the cancellation cue with the
current authoritative value. Text constraints count Unicode code points consistently
with server validation and shared text entry.

Item inspection and property editing share one cursor instance; selected property
indices are no longer copied into GameState or reconciled by both controllers.
Item selection, management targets and ordinary interaction pages also use stable
cursors. Ordinary item fields consume shared entry, explicit stepped-number input,
captured versions, rejected draft review and accepted feedback. An acknowledgment
for an older relative edit cannot clear a newer typed draft. The grid's accepted
field display supplies domain notices such as a relocated elevator car.

`ownedInteraction.ts` supplies nested callback retirement and resource cleanup to
field sessions and management confirmations. Coordinate, option, sound and effect
returns use this ownership; teardown retires callbacks before releasing resources.
Effect leases expose their active owner so an item editor cannot claim a replacement
effect screen. Ordinary interaction text retains raw whitespace and its opaque
server conflict context through shared field entry.


Sound-library source, resource and action lists use the shared stable cursor. Name and URL entry uses the same field session as other authoring editors, consuming the grid's projected labels, help and length constraints; only the local list filter owns device-side text metadata. Denied saves keep the draft and return keyboard focus. Delete confirmations release their shared owner before invoking callbacks, and retired picker callbacks cannot act on replacement screens. Upload acknowledgments and private preview lifetimes remain sound-library domain operations.

The command palette, player and item readouts, and Add item use shared menu
cursors. Readout rows follow the grid's order and keep the selected ID as
entities change. Touch command dialogs close when their target changes, and
actions check availability when selected.

The field session and grid-issued nickname and chat prompts use the same
text entry session. Chat owns its delivery acknowledgment and private target
until the draft closes. Microphone gain uses shared range validation and owns
the local loopback while its editor is open. The native device settings dialog
owns its focus return and releases temporary capture when it closes.
