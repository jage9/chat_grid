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
