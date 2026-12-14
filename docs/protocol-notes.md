# Protocol Notes

See [protocol contract ownership and generation](protocol-contracts.md) for authoritative request schemas, cross-language CI cases and package registration.

Clients check incoming world data for a usable shape. The server validates builder policy, including
name length, fade distance, lock timeout, and travelator interval increments. Grids can adjust those
limits while existing clients continue to read their snapshots.
The `command_menu` request contains `requestId`, `supportedIds` and `localFacts`. The server returns ordered `command_menu_result.actions` with IDs, labels, shortcuts, tooltips and sections. It accepts only local help availability, computes permissions and world availability from canonical item, door, builder and presence rules, and filters to the supplied supported semantic IDs. A client supports new server presentation independently of its local keyboard dispatch. An explicitly empty action list stays empty. The browser client correlates the result with the open menu and discards stale replies. Normal command metadata in welcome remains under `uiDefinitions.commandMetadata.mainModeActions`.

Shortcut labels describe the existing client bindings. Changing a physical shortcut requires the corresponding client update alongside the server's displayed label. Supported semantic IDs let a server omit actions that an installed client cannot execute.

`welcome.uiDefinitions.commandAccess` maps each normal command ID to `true` or a denial message for this player. An absent ID is unavailable. Shortcuts, touch controls and palette selections consult the current map before dispatch. `auth_permissions.commandAccess` replaces it on permission changes. A `command_access` packet replaces it after an ownership quota crossing or a world restore. Target-specific commands still resolve their current targets on the grid. The normal Edit and Manage commands use the held items and items on the player's square. The item list can request actions for a particular remote item.

Admin user and role list requests can carry a `requestId`. The grid echoes it on both a list reply and a denial so a client can discard replies to a menu the user left or reopened.

## Item action availability

`item_actions` accepts a correlated `requestId`, an optional `itemId`, and `nearby` to select held items and items on the caller's square. The grid replies with `item_actions_result`, containing an `items` map from item ID to ordered action rows with stable IDs, labels, help and executors. `management` marks rows offered by Z on an unheld item. The item-list and inventory context menus use the offered actions. An interaction executor carries an opaque action for `item_interaction`. A client executor names an explicit local adapter, such as an item property editor or a specialized gameplay shortcut.

The grid orders Use and Secondary action first when offered, followed by named actions in rule order, then the other rows. Inventory, item-list and map context menus all follow that order.

Duplicate, Delete, Hand and Transfer use server-authored interaction views from the item menu. Their sessions bind the action and the offered item's revision. On selection and submission, the grid rechecks current eligibility, possession, permissions and any chosen recipient. Successful mutations can mark their confirmation message with `recordMessage` for the System buffer. Use of the item itself retains its own permission check.

Radio playlist rows use `playback_next`, `playback_previous`, `playback_repeat`, `playback_shuffle` and `playback_random`. The grid projects the active order in the action labels. The client sends `item_playback_action` with the item ID, operation, and `expectedRevision` from the selected action row. The grid rechecks eligibility and the current action revision before applying it. The resulting item snapshot broadcasts `soundPlayback`. Its playback sequence changes when the source restarts. Repeat and shuffle change the action revision while playback continues. The grid advances finite tracks using a duration declared by the playlist or measured by a bounded source check.

For ordinary non-radio recording emitters, the same item projection carries a
sequence and `elapsedMs` from the grid's enable/source-change time. These fields
are shared across snapshots and item updates; listeners add time since receipt
and seek when recording metadata is ready or playback resumes. The client keeps
ordinary loops and loop gaps local. Grid elapsed time continues across movement,
carrying, volume, speed and tempo edits; a speed, initial-delay or loop-delay
edit re-evaluates the current phase from the accepted settings. No periodic
playhead packet is sent. Radio and playlist behavior is unchanged.

A rule's Choose or Ask action sends its actor an unsolicited `item_interaction_result` with a fresh `interaction` session and a list or text view. Its rows, submit and back carry `prompt.answer` or `prompt.cancel` actions with a one-time token; the client returns them through `item_interaction` like any view action, and the grid accepts one only for the open question in the same session. A refused typed answer keeps the view open (`ok: false`, no `close`); an answer or cancellation closes it (`close: true`). Closing the session any other way cancels the question. When a list view opens, the client speaks its title and selected option together unless the grid supplies the opening message. Moving within or refreshing that list reads the selected row. A separate Choose session announces its title even when it reuses the view ID.

Contents opens with `item_interaction` action `contents.list` on the live root item. The grid returns ordinary interaction views for children and destinations. Requests stay anchored to that root while the grid rechecks the child location and edit permissions along the parent chain. Moving a child into Contents removes its world projection. Returning it to the grid or inventory publishes its existing ID again.

The Stock editor uses the same interaction views and checks the child's revision at submission. Finite stock is server state. Create item and Exchange commit its decrement with the issued copies and any payment, and recheck the source before applying the plan.

A named action row has the id `rule:<rule id>` and an `expectedRevision` that changes whenever its rule is edited. The client sends `item_named_action` with the item ID, rule ID and that revision. The grid projects the item's actions again for that player and refuses the choice ("This item action is no longer available.") unless the same row is still offered, refuses it ("This item action has changed. Open the menu again.") if the rule changed since the menu was built, then fires only that rule and answers `item_action_result` with action `named_action`. The U and item context menus say "Loading item actions." only if their `item_actions` reply takes longer than half a second and the player is still on the same screen.

The browser client requests this projection for item menus and keyboard selection, then refreshes the selected item's eligibility when an action is activated. Remote edit, duplication and transfer follow the current grants. Pickup requires proximity. Delete is omitted for a moving elevator or one occupied by any player. Inspection remains available locally. Existing mutation packets validate the live state again when executed, including after a confirmation or target-selection screen.
Normal-mode chat, private chat and nickname commands use `command_text_request` with a request ID and semantic command ID. Choosing a private recipient from the users list also sends the connection's `targetId`. The grid checks the grant and recipient and returns `command_text_result` with a denial or a prompt containing the title, field label, initial value, maximum length in Unicode code points and submit-button label. The browser client correlates the reply with the current command. Submissions use `chat_submit` or `update_nickname`, which recheck permission at submission.

## Browser World Builder field sessions

The browser uses `builder_authoring` inspections and revision-bound `set` requests for wall, door and ambiance properties. It presents the returned fields, current values, display values, limits, choices and help through the existing global controls. Repeated arrow and Page keys queue behind the previous reply and adjust the latest accepted value. Rejected changes preserve canonical world state and refresh the available fields.

Wall and ambiance creation start with their create packets. A saved delete sends the revision shown when confirmation opened. The server returns each wall's available door rows, including Add when an edge has an available elevation. Door placement uses `builder_authoring`. Door removal identifies the confirmed door revision. PIN entry stays private, confirms the new PIN, and plays digit beeps. The confirmed PIN is sent through the authoring request's `pin` field and is excluded from public field values.

Builder list rows carry the server's `listEntry` summary and help. An inspection supplies the field sections and delete prompt. The browser client presents those rows directly.

Admin list and mutation requests carry a `requestId`, echoed on success and denial. Role assignment requests the catalog for the selected account's `userId`. Role editor actions and eligible replacement choices carry their own executors. The grid binds mutations to stable role and account IDs, including the replacement role ID for deletions. Permission offers carry the value seen in the editor. The result returns the current value and a refreshed permission row so the next edit uses a current offer. A user row includes its display label. Eligible account deletion rows include their named confirmation and ordered choices.

`admin_roles_list.roleActions.add` projects the role-name field label, `minLength`,
`maxLength` and the creation executor. The shared field session submits the drafted
name as `value`. The grid rechecks the same name constraints and current grants.

## Replaced login sessions

`session_replaced` carries the grid's sign-out message. The browser client retires the old connection and clears its world, media and private history. A displaced browser tab leaves the shared HttpOnly cookie available to the winning tab. Pressing Connect can claim the account again using the device's separate reconnect credential.

A successful password login, registration or manual claim returns `auth_result.reconnectToken`. The client keeps it in memory for its grid and sends `auth_reconnect { reconnectToken }` only on a deliberate Connect. The grid atomically consumes and replaces that credential and issues a fresh ordinary session. Explicit logout revokes the current device's credential. The next login requires the password with the username prefilled. The browser opens deliberate credential submissions with `?auth=credentials`. Background retries use the ordinary cookie or session token and cannot displace an active connection.

## Item rules authoring

There is no separate rules packet. The rules editor is an ordinary item interaction whose action ids start with `rules.`. The web app opens it by sending `item_interaction` with `{"id": "rules.list", "data": {"fresh": "1"}}`, and from then on echoes the actions in the views it receives. Rules actions skip the proximity check, so an author can edit an item from anywhere, but every request rechecks `item.rules` and edit permission on the item. The item actions projection offers `rules`, and `variables` beside it, only when both hold. `variables` opens `{"id": "rules.variables", "data": {"fresh": "1"}}`, the same editor's variable list. Saving it, discarding it, or leaving it unchanged ends the interaction with an `item_interaction_result` whose `close` is true and whose `message` says what happened. `item_update` cannot write `rules` or `ruleVariables`.

The rule or variable list being edited is kept on the grid with the connection until it is saved. Editing starts from the item's version at that moment. If the item changed before **Save rule** or **Save variables**, the save is refused with "Item changed. Review and retry." and the draft moves up to the current version, so saving again succeeds. Saving a rule makes the caller its author. Resetting values and memory does not change the item's version.

`item_add` accepts an optional `preset` id from `welcome.uiDefinitions.itemPresets` (`id`, `label`, `tooltip`, `type`). The preset must belong to `itemType`; the grid applies its title and params and validates them like an edit.

## Item templates

The `addItem` command grant opens the add-item menu. For builders who can create and edit their own items, `welcome.uiDefinitions.itemTemplateImport` supplies a final row with a label, tooltip and text length limit. A role change refreshes the offer in `auth_permissions.itemTemplateImport`. An absent or null offer removes the row. If it was selected, Enter announces its removal and the new selection without placing anything. An eligible item's `item_actions` projection offers the `export_template` client action. Both use the [single-item JSON format](item-schema.md#portable-item-template).

Send `item_template` with a `requestId` and an `action`. The matching `item_template_result` echoes both and supplies `ok` and a player-facing `message`.

- `export` names an `itemId`. The grid rechecks edit rights and locks and returns the template in `text`.
- `preview` sends pasted `text`. The grid prepares a new item without saving it and describes the placement, rules, variables, local sound matches or omissions, unset item links and any destination warnings. The result carries a `previewToken` for what it described to that session.
- `import` sends the same `text` and that `previewToken` after confirmation. The grid repeats validation at the builder's current position, including permissions, quota, footprint and sound matching. It refuses when the token is absent, came from another session or no longer matches the square, the settings and the sounds it would use now. The builder previews again to continue. Success broadcasts `item_upsert` and returns the new `itemId`.

Export and preview use the item update rate limit. Import uses the same change limit as `item_add`. Neither preview nor import runs any rules. The browser ignores stale results and keeps the draft after a refusal or a **No** answer.

## Item duplication

Send item_duplicate with itemId to duplicate a ground item anywhere in the world or an item held by the caller. The server broadcasts item_upsert for the independent caller-owned copy at the caller's position and replies with item_action_result, action duplicate, and the new itemId on success. The client announces the duplication result once and returns to normal play. Failures create neither an item nor a saved song. Duplication uses the same creation rate budget as item_add and the ordinary ownership quota.

Named regions use `region_add`, `region_update` for a projected name, elevation, edge or slide field, and `region_delete`. Updates and deletions carry the observed revision. The server gates mutations with `world.structure.edit`, publishes `region_upsert`/`region_remove`, then sends `region_action_result`. Each region contains `id`, `name`, `floorZ`, `startX`, `startY`, `endX` and `endY`. Bounds are inclusive, and overlapping rectangles are valid. Welcome includes the complete `regions` collection.

This is a behavior guide for packet semantics beyond raw schemas.

## Direction

- Client packet schema lives in `server/app/models.py` (`ClientPacket`).
- Browser-side validation/parsing lives in `client/src/network/protocol.ts`.
- Keep these synchronized on every protocol change.

## Client -> Server

- `auth_register`: create account with username/password and optional email.
- `auth_login`: authenticate with username/password.
- `auth_resume`: resume prior session via stored session token.
- `auth_logout`: revoke current session and disconnect.
- `welcome_ready`: client confirms it accepted the lightweight `welcome` version preflight (`preflight: true`). The server rechecks the account and sends the complete current `welcome` snapshot (`preflight: false`) atomically with roster admission. It includes current world collections, users, permissions, branding and MOTD. The browser starts gameplay and announces connection only from that final snapshot. Repeated acknowledgments do nothing. If the account was deleted or disabled, the server sends a failed `auth_result` and closes the connection.
- `voice_speaking`: `{ "speaking": bool }`, sent by the browser when LiveKit's active speakers start or stop including its own voice. The grid uses it only for microphones that duck or interrupt while speaking, releasing immediately on stop or after six seconds without a refresh. Positive reports beyond the `speaking_reports` per `speaking_window_ms` budget are dropped. Stop reports always release the interruption.
- `channel_add`, `channel_update` (`channelId`, `field`, `value` or relative `operation`, `expectedRevision`) and `channel_delete` (`channelId`, `expectedRevision`): edit audio channels; they need `world.structure.edit` and answer with `channel_action_result`.
- `livekit_token_request`: request fresh voice credentials with `{ "type": "livekit_token_request" }`. Requires an authenticated, world-ready client. When LiveKit is configured, the server replies only to the requester with `livekit_token`; when it is not configured, it replies with `livekit_unavailable`. Unauthenticated requests receive the normal authentication error, and pre-ready requests are ignored.
- `admin_roles_list`: request server role list (with user counts + permission sets).
- The role list, assignment targets and deletion replacements respect the acting user's current grants. Only administrators may assign the admin role. Delegated managers can manage roles within their own permissions, and the grid rechecks those limits when applying a change.
- `admin_interaction` carries the `requestId` and opaque action from an administration menu, account, role editor, or confirmation. Role creation includes the drafted name as `value`. The grid returns the eligible account or role rows, or sends `admin_action_result` with the same request ID. It checks current grants, role eligibility and the observed permission value when applying changes.
- `admin_users_list` can refresh an open account list after a change. With no operation it requires `user.list`. Eligible account actions and delete confirmations come from the grid. Banning or deleting a user also closes every authenticated connection for that account.
- Disabling or deleting an account also discards its world actions still waiting for the world mutation gate.
- `move` sends a unit input and an optional facing-relative flag. The grid resolves the step from the confirmed pose.
- `turn`: request a validated 45-degree relative turn in either audio mode with `{ "type": "turn", "direction": "left" | "right" }`; the server persists the resulting facing and republishes the canonical position.
- `uiDefinitions.facingLabels` maps confirmed bearings to their spoken labels.
- `locate` takes `kind` of `user` or `item`. The server replies only to the requester with `locate_result`, the same `kind`, and a `target` containing `id`, `x`, `y`, and `z`, or null when there is no eligible target. When a user stands on a fractional incline step, `target.position` gives the exact point for the tone. Readouts and target selection keep using the occupied cell. The grid orders targets by three-dimensional distance across all elevations, regardless of platform or teleport permission. Items use the nearest occupied square, including configured elevator stops. Carried items and the requesting player are excluded.
- `teleport_to` sends `targetKind: "item"` and `targetId`, with optional `requestId`. The grid chooses the nearest teleportable platform cell in the item's occupied footprint across all elevations. Elevator items can be reached at their configured stops. User travel uses `context_action`. The actor must leave an elevator before either kind of travel. Travel uses 3D distance at 20 squares per second, capped at three seconds.
- Deploy the matching client and server together through the normal deploy scripts for this protocol update. Reload older cached browser clients. `teleport_complete` is now a server-to-client landing cue.
- `update_nickname`: nickname change request (server enforces uniqueness).
- `welcome.serverInfo.capabilities` optionally advertises supported intent packets, currently `chat_submit` and `move`. Chat submission requires the advertised capability before transmitting compose text.
- `chat_submit` carries a unique `requestId` and raw compose `message`. The server parses `/msg` and the apostrophe alias, quoted names and escapes, validates the 500-character body, resolves full nicknames using the shared canonical name key, and delivers in one operation. `privateOnly: true` supports the apostrophe compose shortcut. `targetId` sends literal text to the connection selected in the user menu. Public slash commands retain their existing server behavior.
- `ping`: latency measurement.
- `item_add`, `item_pickup`, `item_drop`, `item_delete`, `item_use`, `item_update`: item actions.
- `item_interaction` includes `itemId`, a correlated `requestId`, an opaque server-authored `action: {id, data}`, and an optional text `value`. Plugins return `item_interaction_result` with `ok`, feedback, and a `view` of kind `list`, `text`, or `confirm`. List rows have stable IDs, labels, Space help and opaque actions; commands can advertise shortcuts. A row may also carry `adjust`: Left, Right, Page Up and Page Down send that action with `previous`, `next`, `pageUp` or `pageDown` as the value, and the grid answers with the accepted value as the message. An item's `editorFields` row may carry `metadata` (label, value type, range, options, length) for a field its type does not define, such as a rule variable shown in properties, as `var:<name>`; the web app uses it in place of the type's metadata, and `item_update` edits it like any other field. A field row's `field` (`valueType`, current `value`, optional `range`, `options` with `id`, `label` and `tooltip`) feeds the shared Space help, which reads the range and the current choice's help. A row's `menu` lists its actions menu entries (`id`, `label`, `tooltip`, `action`), offered by the context menu keys before the view's commands; in an ordered list, Alt+Up and Alt+Down send the entries with ids `up` and `down`. A list view's `focus` names the row the cursor lands on, such as an entry just moved. A text view's `inserts` (`label`, `value`, `tooltip`) appear in that field's command menu; choosing one inserts `value` at the cursor on the device. A row with `sound` (`purpose`, current `value`) opens the shared sound chooser on Enter and sends the chosen reference with its `action`; the grid checks it against the sound library. The sound library counts rule sound fields as uses, and **Replace all** updates them. Text views supply label, initial value, character limit and submit/back actions. Confirmations default to No. Clients echo actions without interpreting their data. The server checks item-use permission, current proximity/carrier and teleport state on every request; mutations also consume the item edit budget and use normal validation, item upserts, persistence and optional use sound. `close` ends unavailable interactions. Read-only views do not spend the edit budget.
- Open `item_interaction_result` views and `item_piano_status` events with `use_mode_entered` carry a server-issued `sessionId`. Subsequent ordinary actions echo that identity. `item_session_exit` includes `itemId` and `sessionId`; it closes only that exact current session. `item_session_closed` targets one connection with `itemId`, `sessionId`, `kind` (`interaction` or `piano`) and optional explanatory `reason`. Clients ignore closures for older sessions and preserve unrelated property drafts. The server rechecks only the active item after relevant authoritative events, releases piano runtime once, and clears sessions on reset/disconnect. `requiresProximity` is a server-only plugin view policy, never a client-granted capability.

- Whiteboard is the first managed interaction: use returns its message list, secondary use returns the writer, and server views provide Add/Replace/Erase. The plugin retains stable entry IDs and expected-text conflict checks in opaque action data. Live read lists refresh after item changes; open text/confirmation views keep their original conflict context. Rejected text submissions retain their draft. No whiteboard-specific wire packet or client mode is required.
- `item_transfer_targets`: request active ownership-transfer accounts, including offline accounts and excluding the current owner. The item must be on the ground or held by the sender, who needs transfer permission for it.
- `item_transfer`: transfer item ownership to another account (`targetUserId` required), without moving it or changing its carrier. The server rechecks the source and transfer permission before changing ownership.
- `item_hand_targets`: request eligible recipients for an item held by the sender: online, another user on the same floor within five grid squares (Chebyshev distance), with pickup permission for the item and a free carrying slot, or a stack the item would join. The sender also needs pickup/drop permission.
- `item_drop` carries `itemId` and, for a stack, an optional `quantity`. Without one, a stack of several gets an `items.quantity` text view asking how many, whose submit drops that many; a partial drop splits the stack. The server drops the held item's full footprint at the actor's current authoritative position and elevation; supplied coordinates are not part of the intent.
- `item_hand`: hand the held item to `targetUserId`, with an optional `quantity` for a stack, asked for as with `item_drop` when omitted. Handed units join a compatible stack the recipient holds, which needs no free slot. Recheck the sender and recipient conditions before changing carrier and position; ownership stays unchanged.
- `item_secondary_use`: trigger the item's secondary action, native or from an enabled **Secondary use** rule; otherwise refused with "No secondary action available." `item_use` on an item with no native use and no enabled **Used** rule is refused with "You cannot use this item."
- `item_piano_note`: realtime piano note on/off for active piano use mode.
- `item_piano_recording`: piano record/playback control (`toggle_record`, `playback`, `stop_playback`).
- `structure_add_wall`: create a one-edge wall from a server preset on the requested side of the builder's current square. Both Z endpoints start at the builder's elevation.
- `builder_authoring` with `kind: "wall"` accepts a projected field, an observed revision and a value or relative adjustment. The grid resolves endpoints, sliding, orientation, presets, acoustics and contact sounds, then returns the current fields.
- `structure_delete`: delete one complete wall run.

## Server -> Client

- Presence `update_position` includes `userId`, the stable account identifier behind the connection `id`. Welcome users carry the same identifier. Personal voice mute is local to the listener's browser and is keyed by grid endpoint, listener account, and speaker account. Incoming voice waits for signaling identity before audio attachment, including when LiveKit delivers a track before the presence packet. Anonymous speakers use connection-only mute preferences. Mute does not change per-speaker listen volume.
- `auth_required`: authentication challenge after websocket connect.
  - includes `gridName`, `welcomeMessage`, and the shared `serverVersion`.
- `auth_result` supplies the login outcome and its user-facing message. On a failed resume, `clearResumeHint: true` tells the client to forget that credential locally. Other denials preserve the resume hint. Browser tabs leave the shared login cookie intact on a failed resume.
- `auth_permissions`: server-pushed live role/permission refresh for current session.
- `channel_upsert` / `channel_remove`: a channel with its World Builder `editor` and `listEntry`, broadcast after an edit. Welcome and `world_restored` carry the full `channels` list.
- `channel_routes`: per listener, `outputs` (`channelId`, `sourceId` of a receiving item's emitted-sound source or null for a region, `inputId` when a region output plays only one input, `gain` = channel volume) and `inputs` (`channelId`, `id` = `mic:<item>` or `item:<item>`, `kind` voice or media, `talkerId` or `itemId`, `gain` including ducking). Sent when it changes, under the triggering world event or after a speaking or rule-sound timer.
- `channel_sound`: a rule's one-shot (`sound` URL, optional `gain`) on `channelId`, as input `inputId`; the browser plays it from each of its outputs for that channel and input.
- `admin_roles_list` supplies the Add role prompt in `roleActions.add`. Each role's `editorActions` contains ordered permission and deletion rows. Delete opens the offered `replacementActions` for that role, or presents the grid's denial when the role is protected.
- `context_actions` sends a `requestId`, `targetKind: "user"` and the selected connection's `targetId`. The grid echoes all three in `context_actions_result` with ordered actions, labels, help and executors. The browser selects the mute or unmute row from the listener's device preference. The grid offers the private-message composer when the actor has chat permission and the recipient is reachable. Enter in the user list uses `defaultActionId` or announces `defaultDenial`.
- For a user action with an interaction executor, `context_action` sends a new `requestId`, the same target, and the opaque `action` from the row. The grid rechecks the selected connection and its current destination before traveling, including across elevations. `context_action_result` echoes the request and target with `ok` and feedback.
- Landmark readouts carry ordered `actions`. The browser sends their interaction actions in `context_action` with `targetKind: "builder"` and the landmark ID. The grid checks the current entity and World Builder permission. An accepted Edit returns a `next` client executor with the authorized editor target, including the owning wall for doors.
- `admin_users_list`: user list response payload, including `online` and the
  server-owned `lastSeenAt` Unix timestamp in milliseconds.
- `admin_action_result`: structured result for user-list authorization and admin actions.
  - admin mutations include `user_delete` for account deletion.
  - An `item_recover` result can include a `menu` with a `title` and ordered `choices` of context action descriptors. The browser opens each menu as the next level of Administration and sends the selected interaction or reads the `admin.denial` message. Escape goes back one level. A successful result without a menu returns to Administration.
- `welcome`: initial snapshot with users/items plus server UI/world metadata.
  - `serverInfo.capabilities` includes `livekit_voice` only when the server has complete LiveKit URL/API credentials. Without it, `toggleMute` command access reports “Voice is unavailable on this grid.” and clients avoid token refresh requests. Configured grids still issue receive-only credentials to clients without `voice.send`.
  - Server delays roster activation until `welcome_ready`, then publishes the new user's position and nickname before the login announcement.
- `voice_acoustics` replaces the recipient's complete voice snapshot. Each entry in `sources` has a session `id`, wall `gain`, `lowpassHz` and cabin `barriers` with optional door phase timing. The optional `position` gives exact `x`, `y` and `z` on fractional steps. When absent, use the speaker’s current movement cell. An omitted identity has no eligible path. `allowedListenerIds` gives the reciprocal identities permitted to subscribe to this session's microphone. Start with both lists empty.
- `livekit_token`: short-lived authenticated LiveKit room token and public WebSocket URL.
  - Issued whenever LiveKit is configured, including for clients without `voice.send`; those credentials remain receive-only. Voice publish grants follow the current `voice.send` permission. The server also updates an existing LiveKit participant when that permission changes and removes retired connection identities. Tokens keep the existing 15-minute lifetime. On an `auth_permissions` voice-grant change, clients request fresh credentials only when `livekit_voice` is advertised. Local mute preferences continue to apply.
  - Contains `type: "livekit_token"`, `token`, and `url`. Issued after authenticated `welcome` or in response to `livekit_token_request` when complete LiveKit configuration is enabled. Each issuance generates a token with a fresh 15-minute lifetime for the current connection identity and permissions.
- `livekit_unavailable`: response to an authenticated, world-ready token request when the grid has no complete LiveKit configuration. Contains `type: "livekit_unavailable"` and a user-facing `message`; it carries no credentials.
  - The API secret is never sent to the browser.
- `update_position`, `update_nickname`, `user_left`: presence updates. `welcome.player`, `welcome.users[]`, and `update_position` carry the server-owned `acousticZoneId` (`floor:<z>` or `elevator:<itemId>`), and player/presence records carry canonical `facingDeg`. Activation publishes position followed by nickname so existing clients can hydrate a complete peer entry immediately.
- `teleport_complete`: peer teleport landing event with spatial coordinates, preserved `facingDeg`, and source `acousticZoneId`.
- `teleport_target_result` reports acceptance or an error for one list intent. A successful reply adds no status announcement. `teleport_transition` then drives the actor's presentation. `style: "fade"` retains item teleporters' 2000 ms fade and midpoint move. `style: "travel"` carries the frozen `origin`, destination, total `durationMs`, and start/arrive/complete phases for list animation. The actor relocates at the end of list travel. The web client animates its listener and plays its existing loop and landing cues, sending no intermediate coordinates or completion packet. For both styles a `world_acoustics` delta precedes the start phase. It plans destination sources and, for travel, every source heard along the route. Its `preparedIds` lists the anchors to open in advance: destination sources and route sources the trip stays near for at least a second. The actor's next position update withdraws plans it no longer hears. Before arrival the server rechecks source support, target eligibility and destination platform permission. A moving target keeps its requested snapshot location. Cancellation carries an error message and the actor's current authoritative endpoint. The complete phase can carry the canonical landing announcement.

- `chat_submit_result` acknowledges one draft by `requestId` with `ok`, `message`, `private` and `action`. The client retains a failed draft, ignores stale acknowledgements and closes the current compose view only after success. Acknowledgements add no chat-history echo.
- The grid supplies `worldConfig.chatDeliveryPolicy` in the welcome packet. The browser client waits `acknowledgementTimeoutMs` (currently 10 seconds) before showing `acknowledgementTimeoutMessage` for the pending draft. The draft stays available for manual retry. Check chat history first because delivery may have succeeded.
- `chat_message`: system and user chat stream. A system line can include `sound: "notify"` to play the grid's notification cue once. The grid sends promotion notices only for members currently on the grid.
- `private_message` carries `direction`, `peerNickname` and `message`. Only the recipient gets the incoming copy. The sender gets an outgoing copy after the recipient's socket write succeeds, or a private error if delivery fails.
- `pong`: ping response.
- `nickname_result`: accepted/rejected nickname result.
- `item_upsert`: full item replacement after mutation.
- `item_remove`: item deletion.
- `item_action_result`: action success/failure and user-facing message. When an `item_update` includes a `requestId`, the server echoes it in the result, including rejections. The editor matches the reply to the pending adjustment and uses the authoritative `item_upsert` for the accepted value.
- `item_transfer_targets`: transfer target account list for one item.
- `item_hand_targets`: eligible handoff target list for one item; each target has `userId`, `username`, and `online: true`.
- Ambiance and elevator projections may include `soundPlayback`. An elevator can also carry `outsideSoundPlayback`. These use the item playback fields for the current selection and elapsed time. The grid keeps this timing out of saved world data.
- `item_use_sound`: spatial one-shot sound on successful item use (if `useSound` configured), including source `acousticZoneId`.
- `item_clock_announce`: ordered list of clock speech samples to play sequentially as spatial audio, including source `acousticZoneId`.
- `item_piano_note`: broadcast piano note on/off with resolved instrument/envelope/spatial params.
- `item_piano_status`: structured piano mode/record/playback state events for client runtime control.
- `elevator_use` carries `elevatorId` and `secondary`. It calls, opens, enters or leaves the car, or with `secondary` asks for its status. `door_actions.elevators` and the welcome's `elevatorActions` list the cars a player can use from where they stand, as `{elevatorId, label, secondaryLabel}`.
- `elevator_select_stop` carries `elevatorId` and `stopId`. The server accepts it from a current rider for one of the car's stops. Accepted stops join the car's ordered queue. Invalid or stale requests leave the current trip intact.
- `elevator_result` answers both with `ok`, `message` and `elevatorId`.
- `elevator_status`: targeted rider state (`entered`, `moving`, `arrived`, `exited`, or `choose`) with `elevatorId`, `z`, and an optional user-facing `message`. `choose` answers a rider's use of a parked, shut car with three or more stops by reopening the floor list. While the car is parked and shut, its `live.controls` options start with `open-door`, which `elevator_select_stop` accepts to open the door.
- `elevator_upsert` carries the whole elevator with its current `live` state; `elevator_remove` carries `elevatorId`. Welcome and `world_restored` include `elevators`. World Builder uses `elevator_authoring` and `elevator_delete`, answered by `elevator_authoring_result` and `elevator_action_result`, in the same revision-bound flow as travelators and inclines.
- `structure_upsert`: full wall-run replacement after a live create, resize, slide, rotation, or property update.
- `structure_remove`: removal of one wall run.
- `structure_action_result`: success/error and user-facing status for add, resize, slide, rotate, update, or delete. Successful edit results contain only the authoritative new coordinate/property value so shared controls do not receive a second narrative announcement.
- `world_sound`: server-validated one-shot sound (`sound`, `x`, `y`, `z`, `acousticZoneId`, optional `range`). It also carries local feedback for a player identified by `actorId`.

## Item Packet Behavior

- `item_upsert` is full-state replacement for one item, not partial patch.
- `item_upsert.item.display` is server-owned display text for readonly/system properties (for example: `createdBy`, `updatedBy`, `createdAt`, `updatedAt`, `capabilities`, `useSound`, `emitSound`).
- `item_action_result` messages are intended for direct screen-reader/user status feedback.
  - `action` includes: `add`, `pickup`, `drop`, `delete`, `transfer`, `hand`, `use`, `secondary_use`, `update`
- A use result with a managed interaction sends `item_interaction_result` directly instead of a redundant generic use announcement. Subsequent results are correlated by item/request ID; stale replies cannot overwrite another interaction or a newer draft.
- Successful `item_pickup` and `item_drop` also emit system chat lines to other users in the room.
- An operation that adds to inventory emits one `world_sound` with `localFeedback` and the acquiring player's `actorId`, after commit. As with footsteps, the sound originates at that player's position and the grid computes an acoustic plan for nearby listeners. An acquisition that merges into a stack or fits only part of a batch also emits one cue. Ground-only changes and restored inventories are silent.
- Ownership transfer is account-based and permits ground items on the sender’s square or items held by the sender; recipients may be offline, distant, or at carrying capacity. Handing an item changes only possession, requires the sender to hold it, and validates recipient eligibility again on execution. Failed handoffs leave ownership, carrier, position, and audit fields unchanged.
- Piano runtime control no longer depends on parsing `item_action_result.message` text.
- `item_piano_status` carries machine-readable piano events (`use_mode_entered`, record/playback transitions).
- `item_use_sound` contains absolute item world coordinates (`x`, `y`, `z`), source `acousticZoneId`, and sound path. Like `world_sound`, it may carry `gain`: the library sound's volume times a rule's **Volume**, left out at full volume. An item's `soundPlayback.gain` carries the library volume for its emitted sound, and ambiances apply the library `volume` from the sound catalog.
- Sound Library volume is set through a grid-offered interaction with a value from 0 to 100. Catalog rows report each sound's `volume`.
- The Sound Library offers Link types for the current picker after the name and URL are entered. Each type row carries an interaction scoped to its picker purpose and sound kind. The grid validates those choices when reviewing the link.
  - For carried items, source coordinates and acoustic zone resolve to the carrier's current placement.
- `item_clock_announce` contains:
  - `itemId`
  - `sounds`: ordered sample URLs (EL640 phrase parts)
  - absolute source coordinates `x`, `y`, `z`
  - source `acousticZoneId`
  - generated by server for manual clock `use`, top-of-hour auto announce, and alarm auto announce (when enabled)
- `teleport_complete` contains absolute player world coordinates (`x`, `y`, `z`), preserved `facingDeg`, and `acousticZoneId` at teleport landing.
- Radio metadata (`params.stationName`, `params.nowPlaying`) is server-managed and delivered through normal `item_upsert` updates.
- `item_piano_note` contains:
  - `itemId`, `senderId`, `keyId`, `midi`, `on`
  - resolved `instrument`, `voiceMode`, `octave`, `attack`, `decay`, `release`, `brightness`, `emitRange`
  - absolute source coordinates `x`, `y`, `z`
- `item_upsert.item.occupiedOffsets` contains the server-owned horizontal footprint relative to the item anchor.
- Elevator travel sends progressive intermediate `update_position.z` values so rider coordinates advance throughout the trip while remaining outside both floor audio and visibility groups until arrival.
- Elevator entry and exit also broadcast `update_position` even when coordinates do not change, so every client updates the rider's acoustic-zone membership immediately.
- At each elevator opening, the server publishes the opening state and sends the direction chime and opening clip as consecutive `world_sound` packets. Arriving riders receive their landing position before either cue. The chime and door clips use the cabin acoustic zone for riders and the landing zone for everyone else, so both sides hear them unmuffled.

## Welcome Metadata

- `welcome.auth`: authenticated account identity:
  - `authenticated`
  - `userId`
  - `username`
  - `role`
  - `voiceSendAllowed`
  - `policy` (`usernameMinLength`, `usernameMaxLength`, `passwordMinLength`, `passwordMaxLength`)
- `auth_required.authPolicy`: server auth limits advertised before login/register submit.
- `auth_required.gridName` / `auth_required.welcomeMessage`: server-owned pre-login branding values.
- Before connecting, the browser reads those same public values from `auth/session/branding` under the grid's mount. A successful branding edit broadcasts `grid_branding` to active players. Authenticated welcome includes `serverInfo.motd` for the login announcement.
- Shift+Z offers `grid_settings` to roles with `server.manage_settings`. An `inspect` request returns `grid_settings_result` with the current revision, values, ordered fields, constraints, and help. A `set` submits one field and its displayed revision. The grid rechecks permission and revision and validates start coordinates against the current platforms. The result supplies the accepted values or explains the denial.
- `auth_required.serverVersion`, `clientVersion` and `minClientVersion`: the grid's release, the web app build published with it, and the oldest web app build the grid accepts. The browser checks them before login.
- `auth_result.authPolicy`: server auth limits echoed on auth success/failure responses.
- `auth_result.sessionToken` is used by the client to call the instance-scoped HTTP endpoint `GET <base_path>auth/session/set` (`Authorization: Bearer <sessionToken>`, `X-Chgrid-Auth-Client: 1`) so the server can issue an instance-scoped `HttpOnly` session cookie.
- `welcome.platforms` and `world_restored.platforms` carry the complete set of walkable rectangles. Records have a stable `id`, `name`, signed inclusive `startX`, `startY`, `endX`, `endY`, and one elevation `z`. The server sends `platform_upsert` and `platform_remove` for live changes.
- `welcome.travelators` and `world_restored.travelators` contain each belt's `id`, `name`, ordered inclusive `startX/Y` and `endX/Y`, and `floorZ`. Builders submit drafts and edit saved fields through `travelator_authoring`. Deleting a saved belt uses `travelator_delete` with its observed revision. The server broadcasts `travelator_upsert` and `travelator_remove`.
- `welcome.inclines` and `world_restored.inclines` contain each incline's `id`, `name`, authored start `startX`, `startY`, `startZ`, compass `direction` from the start (`north`, `east`, `south` or `west`), `length` (1 to 1000 steps), `stepLengthTenths` (0 to 100 horizontal tenths per step, default 10), `entryEnds` (`both`, `start`, `end`, or `none`, default `both`), `heightChangeTenths` (signed height per step in tenths) and `travelTimeMs` (100 to 1000 ms per step, default 200), plus `sortKey` and `listEntry`. Builders use `incline_authoring` and `incline_delete`. The server broadcasts `incline_upsert` (`incline`) and `incline_remove` (`inclineId`).
- `climb` (`direction`: `up` or `down`) asks for one step along an incline whichever way the player faces. On an incline interior it steps uphill or downhill. On an endpoint it steps onto the one incline whose entrance there goes that way (a lower end for `up`, an upper end for `down`). The resulting step then follows the same path as `move`. When no incline goes that way, the request leaves the player in place silently. A closed entrance or an ambiguous flight sends a spoken `climb_refused` reason. Holding the key suppresses repeated refusals. While the player is teleporting or in an elevator, `climb` is answered with `update_position`, as `move` is. Servers advertise `climb`.
- `move` requests one walking step with signed `dx` and `dy` in -1..1. With `relativeToFacing: true`, the server rotates that input by the current canonical heading. Otherwise input is compass-aligned. Each packet starts from the current server position and retains its elevation. Only a climb intent can advance along an incline. The existing platform, wall, elevator, teleport, and walking-budget checks apply. The caller receives `update_position` for both accepted steps and corrections; accepted steps are also broadcast to peers. Zero input is a no-op. The grid sends the wall impact or crossing sound to the mover and observers. `update_position` travels only from the server to clients.
- The browser client sends relative `move` intents for walking. The server advances travelators on their own cadence.
- A belt-driven `update_position` includes `travelatorId`. The server checks the belt beneath the rider, the one-square move towards the exit, the belt cadence and ordinary passage rules. Walking uses its own movement budget: a step may arrive up to min(40 ms, a fifth of the interval) early for transport jitter, and the accumulated deadline keeps early steps from raising sustained speed.
- A travelator's `secondsPerSquare` field sets its movement interval. The speed field accepts 0.05 through 1.00 in 0.01-second steps. Older saved records and new belts use 0.10 by default.
- Platforms include `footstepSet`, defaulting to `default` for existing worlds and checkpoints. `welcome.worldConfig.footstepSets` publishes installed set IDs, titles and sample URLs discovered from `client/public/sounds/steps/<set>/`. Platform add/update accepts an installed ID. An unavailable saved choice remains editable and uses the grid's default footsteps until its assets are installed again. If the sound index contains no default samples, the grid sends the bundled default recording.
- Platforms carry a boolean `teleportable` property. Omission in older saved worlds and checkpoints means `true`. Platform creation and updates use the same field as the welcome snapshot and platform upserts.
- Builders with `world.platform.edit` send `platform_add`, `platform_update`, or `platform_delete`. Updates and deletions identify the platform by `platformId`. The server replies with `platform_action_result` and sends accepted changes to all connected clients. An optional `requestId` is echoed on both successful and rejected results so the editor can ignore replies from an abandoned session. Repeated coordinate adjustments are applied sequentially from authoritative results and discarded when the edit fails or the selected property changes.
- `welcome.worldConfig.gridSize` supplies the initial square dimensions for older worlds and a display scale for the canvas.
- `welcome.worldConfig.movementTickMs`: base movement tick. Platforms and inclines publish `travelTimeMs`. The grid supplies `welcome.worldConfig.movementPolicy` with `walkMs`, `climbUpMs` and `climbDownMs` for the current player. A `movement_policy` packet updates those intervals when they change.
- `welcome.worldConfig.movementMaxStepsPerTick`: max allowed grid steps per movement window.
- `welcome.worldConfig.floors`: server-owned floor ids, display names, and exact `z` elevations.
- `welcome.worldConfig.structurePresets`: server-configured wall defaults exposed to World Builder.
- `welcome.structures`: canonical wall-run snapshot stored separately from items.
- `welcome.player`: server-assigned spawn/current self position at connect time.
- `welcome.serverInfo`: server process identity/version metadata:
  - `instanceId`: unique id generated at server startup
  - `serverVersion`, `clientVersion`, `minClientVersion`: the same three release numbers, used for the stale-browser check and connect/reconnect messaging
  - `gridName`: server-owned user-facing grid name
  - `welcomeMessage`: server-owned pre-login welcome string
- `welcome.uiDefinitions` supplies shared editor definitions.
  - `builderCatalog` supplies ordered World Builder rows for platforms, regions, travelators and inclines. Each row provides its label, tooltip and value type. Fields may include a range, choices, a default or a text length limit. A contextual action appears only in the object list, new draft or existing object editor. Platform footstep choices come from the connected grid. A row with `valueType: "readonly"` shows its `displayValue` with Space help. Clients answer Enter and adjustment keys on it with "<label> is not editable." and the cancel cue, never send `set` for it, and the server rejects one.
  - `itemTypeOrder`: add-item menu order, alphabetical by displayed type label
  - `itemTypes[].tooltip`: item-level tooltip/help text
  - `itemTypes[].capabilities`: server-declared actions supported by the type
  - `itemTypes[].editableProperties`: editable property keys by item type
  - `itemTypes[].propertyMetadata`: property-level metadata (`valueType`, optional `label`, optional `range`, optional `tooltip`, optional `maxLength`, optional `options`, optional `visibleWhen`)
  - `itemTypes[].globalProperties`: non-editable global values (`useSound`, `emitSound`, `useCooldownMs`, `emitRange`, `directional`, `emitSoundSpeed`, `emitSoundTempo`, `emitInitialDelay`, `emitLoopDelay`)
  - `commandMetadata.mainModeActions`: server-authored labels/tooltips for server-backed main-mode commands used by the client command palette
  - `itemManagement.actions`: server-authored labels/tooltips and permission-key metadata for item-management actions (`transfer`, `hand`, `delete`)
  - `adminMenu.actions`: server-authored admin root menu labels/tooltips/ordering for the authenticated user
- Maintainer note: the current server-owned command/menu metadata definitions live in `server/app/ui_metadata.py`.
- Client item UI requires this metadata from the server; there is no fallback item definition map.
- Client property help/type rendering is metadata-driven; it does not infer fallback types/tooltips from hardcoded key heuristics.
- `visibleWhen` supports equality checks and string negation. For example, `{"emitSound": "!"}` offers the field when an emitted sound is set.

## Validation Boundaries

- Server is authoritative for all action validation and normalization.
- Server is authoritative for movement acceptance (bounds + wall crossing + rate/delta checks) and rejects client attempts to change `z`. `facingDeg` uses eight clockwise headings: `0` north (`+y`), `45` northeast, `90` east (`+x`), `135` southeast, `180` south, `225` southwest, `270` west, and `315` northwest. Validated turn packets change facing; ordinary movement, blocked movement, teleports, and elevator travel preserve the previous heading.
- Cardinal movement is blocked by a wall on its crossed edge. Diagonal movement is blocked when both possible two-step routes around the shared corner contain a blocking wall.
- Acoustic rays distinguish wall endpoints from interior joints: grazing an actual run endpoint contributes half-strength gain/filtering, while a continuing wall or two-wall corner contributes fully.
- Structure mutations require `world.structure.edit`, which defaults to the built-in `editor` and `admin` roles.
- Server persists account state (last nickname + last position + facing) and restores spawn and facing from that state on auth login/resume.
- Server also supports websocket handshake cookie resume:
  - accepts browser sockets only when websocket `Origin` matches `CHGRID_HOST_ORIGIN`
  - websocket and auth helper routes are scoped under the configured `server.base_path`
  - reads the instance-scoped session cookie from the websocket `Cookie` header
  - attempts resume before sending `auth_required`
  - exposes `GET <base_path>auth/session/clear` to expire the `HttpOnly` cookie (`X-Chgrid-Auth-Client: 1` and matching `Origin` required)
- Server applies auth hardening before accepting login/register/resume:
  - login/register PBKDF2 work runs off the event loop in bounded worker concurrency
  - Authentication failures are limited to 8 per identity at an IP and 20 in total at that IP in a 30-second window. Separate accounts may be online at the same address. Successful sign-ins do not consume these budgets.
  - Authentication logs and throttling use the same client address. Loopback proxies can forward the nearest client address. For a public Compose installation, configure the upstream proxy as described in the [Docker guide](../deploy/docker/README.md#client-addresses-behind-a-host-proxy).
  - auth failures include small randomized response jitter to reduce high-resolution probing
- Server rate-limits each connection in fixed windows configured under `[rate_limits]`:
  - Public, private and command submissions use `chat_submit` with a shared quota of 5 per 5 seconds by default, including chat commands. When the quota is exhausted, only the sender receives the rate-limit message.
  - `item_piano_note`: default 40 note-ons per second. Extra notes are dropped without a reply. A note-off that releases a key the sender is holding always passes, so listeners are not left with stuck notes; a note-off for a key the server never started is dropped.
  - Platform property edits use `item_updates` (default 60 per second). Platform creation and deletion use `item_changes` (default 10 per 10 seconds). Rejections return a failed `platform_action_result` with the request ID.
  - `item_add` and `item_delete` share one budget, default 10 per 10 seconds. `item_update` has its own budget, default 60 per second, because property editing sends one update per arrow-key press. Extra requests get a failed `item_action_result` for that action: "You are changing items too quickly. Please wait a moment."
- `item_add` is rejected with a failed `item_action_result` once the user owns `items.max_items_per_user` items (default `500`, counted by `createdBy`). `item_transfer` is rejected when the target account does not exist or already owns that many.
- Client validates incoming packet shapes and applies runtime behavior.
- Server is authoritative for role/permission checks on every privileged packet.
- Successful authentication, `welcome.auth` and `auth_permissions` carry `voiceSendAllowed`. Role names identify accounts. Feature grants and action rows control the session. The role editor receives raw permission keys for its editable records.
- LiveKit token publish permission is derived from `voice.send`; Chat Grid remains authoritative for all account and world permissions.
- Sound/media field normalization uses shared server policy helpers:
  - `none/off` normalize to empty values
  - bare filenames normalize to `sounds/<name>` for sound-reference fields
  - media URL-like fields are trimmed/validated consistently
  - radio stream metadata fetches only follow validated public `http`/`https` URLs and revalidate redirect hops
- Client-side item edit validation is convenience only; server remains source of truth.

## Heartbeat/Stale Recovery

- Client sends automatic heartbeat `ping` packets every 10 seconds while connected.
- Heartbeat pings use negative `clientSentAt` ids and are internal (not user-visible ping status).
- If websocket close is observed unexpectedly, client starts reconnect flow.
- Two consecutive heartbeat intervals without a `pong` start reconnect flow; a received pong resets the counter.
- Reconnect flow makes up to 8 attempts before stopping. The delay before attempt n is min(30 s, 5 s × 2^(n-1)) with ±20% jitter (about 5, 10, 20, then 30 seconds; roughly 3 minutes in total), and each retry message states the next delay. Returning to a visible tab brings a waiting retry forward; disconnect, logout, and manual Connect cancel recovery.
- After reconnect, if `welcome.serverInfo.instanceId` changed, client announces `Server restarted.`
- Client emits `Connected to server. Version <version>.` on initial `welcome` and
  `Reconnected to server. Version <version>.` after reconnect. On initial login, the connection notice and any message of the day appear on separate lines before the grid takes keyboard focus. Each is announced through the shared speech backend and retained in All and System. Players can read the current message again with `/motd`.
- The browser compares its own build, compiled into the bundle, numerically with `minClientVersion` (so 0.3.10 is newer than 0.3.9). Only a build below the minimum reloads, once and cache-busted, to `clientVersion`. If that reload still loads an old build, the browser stops joining and asks the player to reload or clear the cache instead of looping. A newer server release or a newer published web app doesn't force a reload. The grid also sends `expectedClientRevision` set to `clientVersion` so cached 0.1.x pages can pick up the upgrade.
- Login and reconnect preflight both enforce the minimum before installing the world snapshot. Raise it with the client build that supports a required new action or control, including changes where an older client can decode the packet but would omit the action from its menu.

## Ambiance regions

- `welcome.ambiances` and `welcome.regions` contain server-owned inclusive volumes with ordered `startX`, `startY`, `startZ`, `endX`, `endY`, and `endZ`. Older saves and checkpoints migrate `floorZ` to both Z endpoints at load time. Each ambiance has a stable `ambiance:<id>` acoustic anchor and fades from the nearest point on its volume.
- `welcome.worldConfig.ambianceTypes` contains the server-discovered `{id, title, url}` sound catalog.
- `welcome.worldConfig.soundLibrary`, `world_restored.soundLibrary`, and `sound_library_update.sounds` carry the grid's public resource catalog. Client playback resolves a `sound:<id>` reference through that catalog. Direct existing sound URLs still play through their usual path. A removed or missing asset resolves silently and its assigned field appears in World issues.
- A `sound_library` list returns ordered publishing actions and actions for each resource. For an interaction executor, send `action: "context"` and echo its opaque `interaction` with a new `requestId`. The correlated result can supply a text, list or confirmation view. Submit the view's offered action and any entered `value`. The grid rechecks permission, the reviewed resource and current uses. Replace all checks the replacement against every affected field before changing the world.
- File selection and audition stay in the browser. `begin_upload` returns an upload ID and permitted chunk size. Send each base64 `upload_chunk` using that ID and wait for its acknowledgement before the next chunk. `finish_upload` verifies the audio or playlist and publishes a resource. A `begin_upload` with `soundId` replaces that uploaded resource and keeps its current name when `name` is omitted. The Change URL interaction keeps the linked sound's name and kind. A client may abandon staged bytes with `cancel_upload`. Bytes have a configurable 25 MB default limit and uploaded recordings use immutable media URLs with HTTP range support.
- `ambiance_add` creates a default one-square region at the caller's position; its name is Ambiance, the first configured sound is selected, volume is 25, and Fade distance is 5.
- `builder_authoring` with `kind: "ambiance"` accepts the selected field and its observed revision. The grid resolves sound, volume, fade, name, endpoint and slide edits. `ambiance_delete` takes the ID and revision shown at confirmation.
- Every mutation requires `world.structure.edit`. Bounds, sound selection, and numeric/name validation are server-owned. Overlap is allowed.
- Accepted mutations broadcast `ambiance_upsert` with the complete `ambiance`, or `ambiance_remove` with `ambianceId`, before sending the caller the correlated `builder_authoring_result` for a field edit or `ambiance_action_result` for creation and deletion (`ok`, `action`, `message`, optional `ambianceId`).

## Wall doors

The `structures` arrays in `welcome` and `world_restored`, `structure_upsert.structure` and the wall editor use `startX`, `startY`, `orientation`, `length` and ordered, inclusive `startZ` and `endZ`. Both elevations are signed whole world coordinates. Equal endpoints cover one elevation. Ranges on the same unit edge may be stacked only if they share no elevation. Movement, acoustic rays and rendering test the crossing or viewing elevation against these bounds. Landmark distances use the nearest point along the run and within its elevation range.

On restore, a legacy wall's `floorZ` becomes both endpoints and the elevation of its doors. The old preset and save field `height` never extended the collision or sound checks and drops out of the wire format. Clients that expect the old wall shape must reload.

Each door has an `offset` from the run start and a single absolute `z` within the wall. The pair is unique within that wall. An open door clears ordinary steps and sound only at that elevation. A landing door also controls the connected stair crossing through its wall. Welcome and structure upserts include public door state, configuration and revisions. The server persists private lock verification data with the structures dataset. Public packets omit credential material.

Builders use `builder_authoring` to add or edit a door. To remove a door, the client submits its ID and the revision shown at confirmation. During play, a client sends `door_action` with `interact` for the selected door. The grid checks position, permissions and current state, then chooses the operation. A `door_action_result` can prompt the caller for an exclusive keypad session. Each `keypad_digit` appends one ASCII digit to the private session. Only `keypad_submit` verifies the accumulated string, preserving leading zeroes. Cancellation uses `keypad_cancel`. The server owns both the keypad inactivity limit and any automatic relock deadline. Enabling keypad mode arms the lock as part of the same server update. Unlocking changes lock state independently of movement and closing. A door movement sound carries the wall orientation so listeners on either side hear it at the doorway; intervening walls still affect transmission. Use ordinary structure upserts to update crossing, rendering and acoustic state for everyone.


### Piano input

Live piano note and recording requests identify the active `sessionId`. A key or command from an earlier opening of the same piano cannot change its new session. A live piano sends the player's base MIDI pitch on key-down. The grid applies the current octave and records the accepted pitch. Key-up releases the accepted note even after an octave change. The `pianoPitchMap` in each piano snapshot lets a player hear a key immediately at the grid's projected pitch. Remote note and playback packets carry the final MIDI value.

### Manual world checkpoints

The grid sends `checkpointUi` at welcome, on permission changes and in checkpoint results. It supplies the ordered actions, the appropriate presentation for prompts and previews, and the available paging rows. The client echoes the offered `intent` unchanged in a correlated `checkpoint_action` request, with an optional text `value` for capture labels. Paging and restore actions carry their page or checkpoint identity in the executor data. The server checks the caller's permissions and returns a private `checkpoint_result`. Listings and previews expose summary counts and warnings. Restore requires both view and restore permissions, the checkpoint ID, and the world revision from preview. The server rejects a stale comparison and returns a refreshed preview.

After durable publication, `world_restored` replaces each connected client's items, structures (including doors), ambiances, and regions using the public welcome representation. Position updates reconcile affected players. Door PIN verification data and recorded song data stay server-side.

- `item_update` applies to ground items regardless of the caller's position and to items held by the caller. Each request validates the item's current carrier and the caller's edit permissions, including ownership for `item.edit.own`.

The welcome item catalog includes `interactionMetadata` alongside `propertyMetadata`. `secondaryUse` is derived from the registered item handler. A whiteboard also publishes `maxEntries` and `maxMessageLength` from its authoritative definition. Clients use these descriptors for available actions and entry controls. Every mutation is revalidated by the server.

Door activation uses `door_action` with `action: "interact"` and optional `manualLock`. The server selects open/close or lock/unlock from its current state, validates the approach side and revision, and uses the existing keypad policy. `requestId` is echoed on results. Accepted keypads return a private `keypadSessionId`, which clients include with subsequent digits and cancellation. Expiry and final-digit results identify the same session, so a late reply cannot close newer input. An early cancellation names the opening interaction. Once the grid accepts it, digits and cancellation name that exact keypad session.

Wall, ambiance and region authoring packets echo an optional `requestId` in their action result, including permission and validation failures. Editors match the result to the originating editor session and entity. Concurrent arrow input remains ordered; a newer canonical result retires older previews, while an earlier rejection preserves newer input. The server publishes the complete canonical entity before a successful result.

`builderCatalog.wall.type.options` and `builderCatalog.ambiance.type.options` come from this grid's configured wall presets and discovered ambiance sounds. The ordered field rows provide the labels, property help, limits and controls used by the browser editor.

### Server-owned travelator movement

The server runs belt motion independently of each rider's manual walking budget. Landing on the directed entrance waits for a walking step onto the belt; landing anywhere else on it (including the opposite end or a teleport arrival) boards automatically. Belt timing uses `secondsPerSquare`, attempts at most one step when due, and does not catch up missed ticks. Manual walking can oppose the belt or leave sideways. A blocked belt continues retrying, so opening a door lets a waiting rider move without pressing a direction again. One wall-contact cue is emitted per unchanged obstruction; there is no spoken blockage message.

Welcome users/player and every canonical `update_position` include nullable `ridingTravelatorId`. Clients key continuous slide audio to that rider ID. The grid emits `world_sound` for terrain footsteps, travelator entrances and boarding. Its sound URL, gain, actor ID and local-feedback flag determine the recording and which listener hears it centered. Each recipient receives the confirmed movement before its cues, independently of other recipients. The browser warms the grid's short footstep recordings after audio setup. A teleport landing uses the same entrance rule. Network position packets alone never replay a step.

Deploy client and server together and reload cached browsers. Legacy inbound positions tagged with `travelatorId` receive a canonical correction and cannot add a second automatic step. Elevator passengers, active teleports, clients waiting for the world, and revoked sessions do not ride. Teleport reservations reset boarding even when a very short trip completes between periodic observations. Deleting/editing a belt and restoring the world reconcile boarding without requiring user input. No data migration is needed.


### Travelator authoring projections

Servers advertise `travelator_authoring` explicitly. Clients send correlated
`travelator_authoring` requests with `action` `new`, `inspect`, `set`, or `create`.
`new` seeds a draft at the actor; `inspect` accepts `travelatorId`. `set` accepts
`field` and either a scalar `value` or relative `operation` (`previous`, `next`,
`pageUp`, `pageDown`), plus either an actor-owned `draft` or an existing
`travelatorId` and `expectedRevision`. `create` accepts a complete draft.

`travelator_authoring_result` echoes `action` and `requestId` and returns `ok`,
`message`, and when available canonical `draft` values (the live schema without
`id`), ordered `fields`, persisted `travelatorId`, and an opaque `revision`.
Fields extend the welcome BuilderField contract with scalar `value` and optional
`displayValue`. The server computes axis-specific limits, endpoint presentation,
slide labels, direction changes and initial placement. Clients render and adjust
these fields through shared property controls, serializing edits behind replies.
The server resolves relative operations from the canonical live field value, so
queued arrows and page keys cannot apply a client-computed stale value.
At a range limit the server returns the current fields and its rejection reason.
Clients announce the reason and play the cancel cue.

Existing absolute edits and delete confirmations carry the revision the player actually saw. Concurrent changes
reject stale edits and return refreshed projection/revision; clients retain typed
text for review, discard queued arrow steps and ignore replies from closed editors.
Preview drafts are stateless, private to the requesting client, and may temporarily
lack platform support; create/persist validate full platform coverage and overlap.
Preview and inspect do not consume mutation budgets. Deletion sends `travelator_delete` with the revision shown at confirmation. Saved edits use the server's field projection.

### Inclines

`update_position` continues to describe integer grid cells. On a fractional
step, `world_acoustics.listenerContext.position` supplies the precise listener
position for all spatial audio. A replacement context without `position`
clears it. The grid updates `voice_acoustics.sources[].position` when a speaker
moves between fractional positions, even within the same cell.

Servers advertise `incline_authoring`. `incline_authoring` takes the same `action`, `requestId`, `draft`, `field`, `value`, `operation` and `expectedRevision` as `travelator_authoring`, with `inclineId` for a saved incline. `incline_authoring_result` has the same shape as `travelator_authoring_result`, with `inclineId`. The same server code path handles both kinds. `incline_delete` carries `inclineId`, `expectedRevision` and an optional `requestId`, and is answered by `incline_action_result` (`action: "delete"`). There are no `incline_add` or `incline_update` packets.

A new draft reply looks like this:

```json
{"type": "incline_authoring_result", "action": "new", "requestId": "r1", "ok": true, "message": "",
 "draft": {"name": "Incline", "startX": 5, "startY": 5, "startZ": 0, "direction": "east", "length": 10, "stepLengthTenths": 10, "heightChangeTenths": 10, "travelTimeMs": 200, "entryEnds": "both"},
 "fields": [{"id": "name", "valueType": "text", "value": "Incline", "...": "..."},
            {"id": "heightChange", "valueType": "number", "range": {"min": -100, "max": 100, "step": 0.1, "anchor": 0}, "value": 1, "...": "..."},
            {"id": "endPoint", "valueType": "readonly", "displayValue": "15, 5, 10", "...": "..."},
            {"id": "create", "...": "..."}]}
```

The draft and saved record store the authored start, compass direction, step count `length`, horizontal `stepLengthTenths` and signed `heightChangeTenths` per step. The builder fields expose step length and height change in squares, with 0.1 steps. Step count ranges from 1 to 1000 and step length ranges from 0 to 10 squares. The editor submits the number the builder typed. The server checks the published range, rounds the signed height change to the nearest tenth (0.25 becomes 0.3), and stores that height in integer tenths. Travelator speed uses the same rule with its published hundredth-of-a-second step. The browser reads the accepted value from the reply. Relative operations step the shown decimal and round to tenths, so repeated `next` from 0.1 gives exactly 0.2, 0.3 and so on. `endPoint` is read-only and may show a fractional elevation in a draft, such as `15, 5, 1.5`; `create` requires the end point to reach whole X/Y and elevation. `create` and saved edits reject conflicting entrances. A missing platform at either end is a World issues warning. Geometry edits and deletion are rejected while anyone stands on the incline's interior, for example `Alex is on West stairs.`; name, entry-end and travel-time edits are allowed.

A zero `stepLengthTenths` is a vertical ladder at the same X/Y. Its `length` is still the number of climb steps, and `heightChangeTenths` applies to each step. Missing step length defaults to 10 tenths. An older zero-length record becomes one vertical step. The server validates whole endpoint X/Y coordinates, coordinate bounds and entrance conflicts. Fractional endpoint elevation is allowed as saved work in progress and reported in World issues. Only exact whole endpoint elevations can offer an entrance or attach a rider to a platform. Facing selects the configured direction when multiple entrances share a landing.

`move` needs no new fields. Walking from an endpoint follows the platform even along the axis of the incline. Only `climb` advances along the incline. At a whole X/Y position and elevation, `move` can leave an incline for a directly reachable platform. A climb starts with a footstep on the departure platform if present. The grid publishes arrival only after the configured incline travel time and a fresh check of the rider, route, and walls. Each completed step publishes `update_position` with the recalculated integer `z`, the `floor:<z>` acoustic zone and `movement: "walk"`. The arrival projection sends `location_arrival` with the incline name on entry and the landing platform name on the step that lands on an endpoint, including a one-square incline. Arriving on an endpoint square at its elevation also names each incline that can be entered from there, as `<name>, up <direction>` for a lower end (the uphill direction) or `<name>, down <direction>` for an upper end (the downhill direction), with lowercase compass words. The incline just left is not repeated as an entrance. Entrances are discovery features keyed by their spoken label, so an entrance is announced once per arrival, not while standing or turning there, and a wide staircase built from parallel one-square-wide inclines with the same name and direction reads once along its foot. The order is the landing, then entrances, named regions, items, doors and users.

A climb checks each edge crossed by the step at the interpolated elevation and also checks landing edges at the landing elevations. A landing check applies on the step that crosses the half-cell plane. A position on the plane belongs to its positive side. Door offers, keypad-side checks, location readouts and positional cues all use the same side, even when a fractional step still reports a lower integer position. A door at a landing controls passage through its own wall on that edge, so the same wall cannot block an open door a second time at the interpolated height. A separate wall or door at the crossing height still applies. A one-square incline retains both landing checks. The mover receives the wall's `world_sound` at their own position and acoustic zone. Other listeners receive it at the contact elevation. A landing door remains discoverable and operable from the adjacent incline square. Floor items are not reachable from an incline interior. Drop stays offered so its refusal is spoken, and `item_drop`, `item_add` and `item_duplicate` are rejected with "Step off the incline to drop items." or "Step off the incline to place items." Placement is refused only when applied; command grants such as `addItem` do not change as a player walks on or off an incline, though the item action list omits Duplicate there. Creating, editing or removing an incline refreshes `door_actions` for players whose reachable doors change. A door's open and close `world_sound` reaches everyone else at the door's elevation and reaches the actor at their own `z` and acoustic zone, so a door operated from an incline is heard.

A person's place is their square plus the incline they stand on. A ramp square can share `x, y, z` with the floor below, so being in the same place, handing items over and arrival discovery compare places, not coordinates. Readout directions keep `here` for a shared place. Someone at the same `x, y` and the same whole-number elevation, but in a different place, is `same square` at the same exact height (for example where two ramps cross), otherwise the readout gives the vertical distance above or below. Riders on the same incline hear distance, compass direction and uphill or downhill, including across whole elevations. Locate includes them at their actual elevation. For targets offset horizontally and vertically, item and user readouts give one three-dimensional straight-line distance rounded to the nearest square, followed by the compass direction and above or below. A target 88 squares west and 420 below reads as `429 squares west and below`. A disconnecting player’s items are stowed under their account before cleanup yields. Saves and checkpoints preserve the holder even on an incline. A Teleport action for a person on an incline's interior targets that incline's nearest supported endpoint, and the usual destination checks apply there. From an incline interior, a person on the floor directly below is a valid target rather than "Already here." A list teleport may start from an incline interior.

The `builder_action_ids` capability explicitly advertises correlated results for the geometry editors. A catalog row alone does not imply request-ID support. Clients that depend on correlated results should require this capability before opening wall, ambiance or region editors.

### Shared wall, door and ambiance authoring projections

The `builder_authoring` capability advertises revision-bound semantic edits. A client sends `builder_authoring` with `kind` (`wall`, `door`, or `ambiance`), `action` (`inspect` or `set`), a `requestId`, `targetId`, and `parentId` for an embedded door. `set` also supplies the opaque `expectedRevision`, `field`, and either a scalar `value` or a relative `operation` (`previous`, `next`, `pageUp`, or `pageDown`). Replies echo the request and contain the current public `entity`, ordered `fields` with values, help and live limits, and its `revision`. A door edit that requests keypad mode without a PIN returns `pinSetupRequired`; the client then collects and confirms a PIN, and that PIN write enables keypad mode. Rejected concurrent edits return the refreshed projection when the caller still has permission. A successful public upsert precedes the private reply; its projection is refreshed after that awaited broadcast.

Wall endpoint and slide fields use absolute coordinates. `startZ` and `endZ` edit one elevation at a time. `slideZ` sets the lower elevation and shifts the upper elevation and all doors by the same amount. The server owns the axis, endpoint limits, door offsets and rotation. Ambiance edges and slide origins also apply atomically through the same validation used by unit-arrow edits. Clients display server-provided `displayValue` where available, keeping scalar values for adjustment. These projections reuse `uiDefinitions.builderCatalog`; they do not define another platform or region catalog.

A wall inspection offers free edge and elevation pairs in `placement.options`. To add a door, send `kind: "door"`, `action: "create"`, `parentId`, the wall's `expectedRevision`, and the selected option's string ID as `value`. The server checks the current choices, including walkable support on both sides at that elevation. Inspect the wall again after a rejection.

Door fields hide keypad-only controls until keypad mode is enabled. `field: "pin"` carries the confirmed PIN in the dedicated private `pin` field, never in `value`; `field: "clearPin"` removes it. Projections expose only `hasPin`, never a PIN or verifier. PIN writes reuse the existing policy, hashing, permission/revision recheck, keypad-session cleanup and lock defaults. Malformed builder packets receive secret-safe diagnostics. The browser client reads labels, help, limits and option IDs from the same door catalog, and opens private PIN confirmation when the server requests it.

Door names are trimmed and must remain nonblank in DoorRuntime for every editing route, matching the existing browser rule.

### Item session ownership

`item_interaction_result` carries an explicit `sessionKind`. Ordinary item
views use `interaction`. An installed package can name its own session kind
to receive its private view and matching `item_session_closed` packet. Each
kind is a nonblank string of up to 96 characters. The browser checks the
owning kind and the item and session IDs before closing a view. Escape
continues to send the server-issued IDs through `item_session_exit`.

### Shared piano performance and demo lifecycle

The piano package accepts `demo` and `stop_demo` through `item_piano_recording`.
`demo` runs the bundled `client/public/piano_demo.json` through the
same authoritative playback scheduler as a saved recording. It broadcasts note-on
and note-off packets to the performer and nearby listeners, without replacing the
item's `songId` or durable recorded song. The server Docker image includes this
shared resource. Deploy the matching browser and server together.

Demo and saved playback are rejected during recording or paused recording. The
shared piano keyboard definition supplies the same command availability
hints. Entering a piano returns the actual recording/playback state. Demo stop is
restricted to the actor who started that run and remains available after movement
or a permission change. Exiting piano mode stops only that actor's demo; C retains
its existing shared stop-playback/stop-record behavior. Disconnect, deletion and
world restore cancel runtime demos. Every run uses a distinct synthetic sender ID,
so delayed cleanup cannot release the replacement run's same-named notes.

Live keys are tracked by actor, item and key identity. Accepted note releases are
not subject to placement, permission or note-rate restrictions, preventing stuck
notes after forced movement. New recording/playback/demo runs consume the existing
piano rate budget; cleanup actions remain available. The browser client
release held notes on focus loss and exit and preserve the MIDI captured at key
press even if the octave subsequently changes.
An installed client skips editable item fields whose optional control type it does not recognize. Known controls and required world state retain their normal validation.
World Builder categories are ordered by the server in `uiDefinitions.builderCatalog.root`. Each row has a stable ID, label, tooltip and executor. A live role change replaces the rows using `auth_permissions.builderMenu`. Interaction executors use `context_action` with the selected row ID. World Issues returns a readout with a title and ordered lines. Local adapters open structure editors, whose action rows name the applicable draft, property, door and deletion workflows. The server rechecks permissions for every builder mutation.


### Elevator acoustic phases and passengers

The optional `outsideEmitSound` setting supplies a second loop alongside the cabin's `emitSound` and defaults to an empty sound. Its independent settings are `outsideEmitVolume`, `outsideEmitRange`, `outsideEmitSoundSpeed`, `outsideEmitSoundTempo`, `outsideEmitInitialDelay`, `outsideEmitLoopDelay`, `outsideEmitEffects`, `outsideDirectional` and `outsideFacing`. They use the cabin emitter's constraints and neutral defaults. The shared effect editor uses target `elevator_outside` to edit and preview the exterior chain; `elevator` continues to address the cabin chain. The server anchors `elevator:<id>:outsideEmit` at the car's live coordinates in open world space. The cabin enclosure stays on its own zone and applies to the exterior sound for passengers. Both anchors remain stable as the car travels. The minimum client version is 0.3.131 so older builds cannot silently omit the exterior loop.

An elevator's `live.acousticPhase` is present while its doors are
opening, arriving or closing. Its `id` identifies the server phase, `state`
identifies its direction, `elapsedMs` is sampled when the snapshot is built, and
`durationMs` gives the complete phase duration. The server supplies the same
representation in elevator upserts and full world snapshots, including reconnects.
Clients advance the sampled elapsed time on their local monotonic clock and
interpolate transmission from zero to one while opening or one to zero while
closing. Repeated local audio updates preserve that clock. The browser client receives
the door fade duration from the server. A fully open door transmits fully and a
closed or moving cabin remains isolated.

`elevator_passenger` carries `elevatorId`, `playerId`, `event` (`entered` or `left`) and
one ready-to-read `message`. The server targets each notice to the other riders
and floor listeners within 20 squares of the doorway. For an exit over empty
space, the audience is based on the departure landing before the passenger falls.
Clients present the event once without inferring another notice from position
changes. These notices are live events and are not replayed by world snapshots.


### Platform and named-region editor projections

Public platform and region snapshots carry an `editor` projection with an opaque
`revision` and ordered `fields`. Each editable row includes its current `value`,
shared help and limits, available choices and optional `displayValue`. Region
edge limits and slide limits come from the current canonical rectangle. These
projections appear in welcome/restore snapshots and upserts and are excluded from
world persistence and checkpoints.

The clients submit existing property edits as `platform_update` or
`region_update` with a `field`, the projection's `expectedRevision`, and either a
typed `value` or a relative `operation` (`previous`, `next`, `pageUp`, or
`pageDown`). Region edge coordinates and slide positions accept absolute
coordinates for typed input. The server resolves adjustments using the current
field definition and validates the result through the live
geometry services. Platform support checks, player relocation, save scheduling
and broadcasts use the existing mutation path. A stale or rejected mutation
returns the current public snapshot before its correlated failure result so the
editor can refresh without applying a local prediction. Delete confirmations
also carry the revision they displayed.

After a platform field rejection, clients discard queued steps for that field
and keep relative steps queued for other fields. Queued absolute typed values
are discarded because they were entered against the rejected editor state.
Queued work is sent only while the same platform editor remains open. After
success, the next adjustment uses the accepted revision. A platform adjustment
announces the accepted field value. If moving a corner swaps the endpoints of
that axis, the server supplies the resulting range for the announcement.

World Builder lists, including a wall's door list, are ordered nearest first by a
`landmarks` readout. The browser requests it when World Builder or a category opens and
after a builder entity's upsert or removal while World Builder is open. An elevator upsert
counts only when its stops change, because the car's movement sends upserts too. The
newest request wins; lists re-sort on their next key and keep the selected entity.
Records carry no order of their own; an entity missing from the latest readout follows
by id.
Platform creation begins with a correlated `platform_new` request. Its
`platform_action_result` supplies the server-positioned `draft` and ordered
`fields`. The browser client edits that draft through the shared controls and submits
`platform_add` for complete server validation. Region creation keeps the
existing one-square placement behavior.
Public item snapshots carry ordered `inspectFields` and `editorFields` with current values and their display text. Editor snapshots supply current field visibility and values. The welcome catalog supplies control metadata. A write must select one projected field. To edit, send `item_update.fieldEdit` with a field and operation. Absolute `set` requests include the observed item version and a value. Relative `next`, `previous`, `pageUp`, and `pageDown` operations adjust the current authoritative value. The server checks edit permission, field visibility and validation again when applying the change.

Item property metadata includes text `minLength` and `maxLength`, and sound fields
declare `soundPurpose` (`one-shot` or `continuous`). Common defaults and plugin
overrides merge per field before projection. Absolute scalar edits share metadata
validation before existing domain and geometry rules; item numeric fields retain
their step-normalization policy, while complete coordinate edits remain atomic.

The browser client sends walking as `move` intents without predicting coordinates or
rotating against a locally cached heading. Accepted presence updates include
`movement: "walk" | "travelator"` only when the server actually changes placement
through its walking/belt path. Rejections, unchanged placement, elevator travel,
and other corrections omit this tag. Clients announce landing discovery and play
walking samples from confirmed movement once. A manual step while riding a belt
is tagged `walk`; a belt push is tagged `travelator` and suppresses ordinary
footsteps. Travelator entrance and boarding sounds keep their existing shared
presentation. Wall and platform-edge contact sounds come from the server. Held
contact repeats are suppressed until the contact changes, movement succeeds, or
input pauses for more than two walking ticks.
An unsupported optional builder control is skipped before its value is decoded.
Supported controls and required world state retain their ordinary validation.
The welcome `worldConfig.textPolicy` supplies nickname, message-body and raw
compose limits to the browser client. Lengths count Unicode code points. Browser typing,
paste and mobile input preserve supplementary characters at these limits.
The server checks submitted content and reports rejections through the existing
nickname/chat result packets. Public and private bodies remain limited to 500
code points independently of command prefixes or quoted recipients.

The server trims display nicknames and applies Unicode NFC normalization. It
rejects C0/C1 control characters and unpaired surrogates, and preserves printable
spelling including punctuation, combining scripts and emoji joiners. Nickname
collision detection and private-message addressing use the same NFC/casefold
key. Clients display the returned canonical spelling. Before welcome, stored
names are validated and reserved against authenticated connections. Invalid
stored values fall back to the account name, and colliding names receive a
bounded numeric suffix. The resulting canonical nickname is persisted.
The nickname draft has a separate `nicknameInputMaxLength` raw-input budget.
Final nickname length applies after server NFC normalization, so a decomposed
accented draft can normalize to a valid name even when its raw length is larger.
Clients send these drafts unchanged for canonical validation.
An elevator's `live.controls` holds the stop chooser: a title, ordered stop `options` and `autoOpen` on entry. These rows use the actual current or target landing, platform names and configured stops. Clients render the projection and submit the chosen stop's id through `elevator_select_stop`; the server rechecks cabin occupancy and the stop.

`item_piano_status.controls` supplies per-client piano action rows with labels, shortcuts and help. A row with `unavailableMessage` is a server-projected physical-shortcut rejection: clients omit it from menus and announce that message when the matching key is deliberately pressed, without sending an action. Enter/demo and X/saved playback use the same canonical recording denial during both recording and pause. Recording actions carry `recordingActions`; setting actions carry a `field` and either a relative `operation` or a `value`. `item_piano_recording` accepts `action: "controls"` to request a fresh projection, returned with status event `controls`. Permission changes and other nearby recording transitions refresh the projection. Clients keep held keys, note releases, key repeat and local synthesis. Existing server recording and item-field validation apply when commands execute.
Door keypad sessions publish `keypadPolicy` and `keypadDeadlineMs` in active
`door_action_result` packets. The canonical policy in `server/app/door_policy.json`
supplies the allowed range (`minLength` and `maxLength`) and prompts for both operation and confirmed builder entry. The range is the same for every door.
The builder PIN field carries the same policy. The server expires inactivity and
notifies the matching private session through `keypad_cancel`; clients close
entry when that notification arrives.

Welcome includes `doorActions`. Later `door_actions` packets replace the receiving
player's nearby choices after canonical position, elevator, structure, platform
or restore events change them. Each target includes its door revision, compass
direction, discovery label and an optional `secondaryLabel` for an available
lock/unlock action. Clients use those choices for their action menus and command
availability. Actual door operations still recheck adjacency, state and revision.
Read-only world descriptions are requested when their UI opens using
`world_readout` with a correlated request ID and kind `location`, `users`, `items`,
`people`, `held` or `landmarks`. Results contain canonical text or ordered identity/position
entries with location and relative direction. The `held` readout supplies the requesting player's inventory. Region
names are ordered by inclusive volume, then case-folded name and stable ID, before the
platform name. `locate_result.target.description` uses the same formatter.
`landmarks` entries list every platform, named region, ambiance, wall, door, travelator,
incline and elevator nearest first from the requester, by three-dimensional distance to
the nearest point of the actual geometry (a door's own wall edge, an elevator's nearest
served stop), then case-folded name, kind and id. Each entry's `landmark` names its kind,
`parent` names a door's wall, `editable` says whether the requester's World Builder can
open that kind, and its position is that nearest point. `R` and `Shift+R`
(`locateNearestLandmark`, `listLandmarks`, offered when any structure exists) use it; `app/landmarks.py` owns the order. The readout's `text` supplies the single-landmark announcement for `R`, skipping platforms whose nearest point equals the requester's current square on the same floor, and is empty when none qualifies. The complete `entries` list stays available to `Shift+R` and World Builder.
`held` entries are the requester's held items in pickup order, each labelled with its title and, for a stack of several, its quantity; `text` reads them as a sentence. `H` (`listInventory`) opens them as a list.
Clients retain local voice gain/mute indicators and locator audio rendering.

Nearby `item_actions_result` replies include explicit `itemOrder` and an optional
`defaultUseItemId`. Held items precede placed targets. Cabin interactions expose
the current elevator plus the actor's held items, keeping floor targets outside
the cabin out of keyboard selection. The default preserves Enter using the
current car directly. Eligibility is rechecked when the selected action runs.

A successful delivery of the actor's own canonical position can produce one
private `location_arrival` follow-up with ordered `entries`, `hasItem` and `hasUser`. Each entry has a `label`. Navigation entries also carry a `navigation` vector with world-relative `dx`, `dy` and `dz` (east, north and up). A zero vector plays at the center. Unchanged positions and repeated squares inside the same item footprint
retain feature identities. Other recipients' movement does not recompute this
actor's discovery. During teleportation the server waits until it delivers the
complete phase before sending destination labels and discovery cues. Cancellation,
welcome and world restore seed fresh baselines silently.
Arrival people are filtered by acoustic zone and incline so a cabin and
landing, or a ramp and the floor below it, remain separate; stepping between a
ramp square and the floor square with the same coordinates is a new arrival. Incline names, landings, incline entrances and reachable platform exits come before named regions, items, doors and users. Exit entries name the destination platform and compass direction and carry that direction in `navigation`. The same exit eligibility is used by `move`, including whole position and elevation checks on an incline and blocking walls. Ordinary platforms also offer neighboring platform exits. Continuing on the same surface produces no exit notice. A client with Navigation enabled speaks these entries in server order and plays the same cue once per distinct navigation direction. With Navigation disabled, it presents only the remaining entries and their cues. Explicit location queries are independent of this preference.


Elevator sound plans contain the canonical closed cabin material (`soundTransmission: 0.25`, `occlusionLowpassHz: 800`) and any active door phase. The browser interpolates these supplied curves. Each distinct cabin contributes one barrier; the former global welcome material and browser geometry tracing path are retired.

`elevator_position` carries `elevatorId` and the integer `x`, `y` and `z` of a moving cabin on its route. This transient square drives cabin ambience and the elevator's own sound, including an empty car passing a listener. Welcome and elevator snapshots include `live.travelX`, `live.travelY` and `live.travelZ` for a car in transit, so a joining client starts where the car is. Arrival uses the normal elevator upsert to clear it. Riders keep their authoritative progressive position updates and carried items follow them. Intermediate heights are never saved.

### Effect editing

Each effect row includes server-ordered `contextActions`. Preview is a private device action. Stage controls and mutation actions carry their page and operation and submit with the menu revision. The browser presents these offers through the shared Commands menu.

`effect_editor` requests the ordered menu for an item, ambiance, or local microphone chain. `effect_editor_result` supplies the current revision, stage list, labels, help and applicable operations. Numeric rows include a name, value, display value and range for the shared property controls and text field. Relative changes use the offered field operation. Direct entry sends the offered set action and a numeric `value`. Delay fields use milliseconds with a 0.01 ms step while their saved stage values retain the existing normalized representation. Send the offered operation with the revision that produced it. An entry action offered on the list (elevator stops use the same editor) carries an `@list` suffix; its result returns `page: "chain"` with `selectedId` naming the entry's row, so the list stays open on it. The grid rechecks item or builder access and refreshes a stale menu before another edit. World edits publish the usual item or ambiance update. Microphone settings stay per device. Existing single effects on saved items load as one-stage chains. Each listener renders the same authored chain with their own source distance for speaker delay.


A sound-library list result includes `fields` for the editable `name` and `url`, using the shared field shape. The limits come from the same server constants as sound resources and request validation. The browser consumes these fields for direct entry and mobile limits, retains drafts on a rejected mutation, and leaves permissions and resource eligibility to the current server handler. Background catalog replies are correlated so an older list cannot replace a newer result.

### Transient acoustic leases

`world_sound`, `item_use_sound` and `item_clock_announce` accept finite
fractional origins in `x`, `y` and `z`. A sound on an incline retains the
movement cell's acoustic zone. The grid uses the precise point for hearing
range, transmission and playback. Web clients before 0.3.149 reject these
fractional coordinates.

Every delivered `world_sound`, `item_use_sound` and `item_clock_announce` is
decorated by the delivery layer with a server-issued opaque `playbackId`,
`acousticAdmission` (`accepted` or `denied`) and, when accepted, its initial
`acousticPlan`. This includes listener-relative doorway and bounded-item
placement. The browser starts from that plan without a startup request roundtrip.
It sends `world_sound_interest` with `action: begin` before decoding, then
`action: release` when the owned sample or complete announcement sequence ends.
Only a rejected begin receives `world_sound_interest_result` (`playbackId`,
`action: begin`, `accepted: false`), cancelling pending or started playback.
Successful claims and all releases have no acknowledgement. A successful begin
still evaluates and indexes the current authoritative plan, since geometry can
change before the claim arrives. An unchanged non-phase plan already delivered
inline needs no second packet. Changed plans, live phases, resets and changed
listener context still publish. A rejected begin ends local playback without a
redundant release request. Releasing an active lease sends an ordered acoustic removal
so that an older queued upsert cannot leave a retired anchor on the device.

Geometrically out-of-range recipients receive no sound event or ticket. In-range
sources remain admitted even at zero transmission. Actor-local feedback still
arrives, without a ticket; neither it nor denied events send begin/release
requests. An accepted event that cannot play (muted layer, unavailable asset)
does release its pending ticket.

Broadcast sounds query the existing spatial listener index before reserving
recipient delivery work. The query covers the complete package-owned source
footprint and both door-side placements; exact geometric admission selects the
sound-start audience. Actor feedback and pending welcome admissions remain
eligible. A mixed position/sound broadcast still publishes positions to everyone,
attaching sounds only to the selected recipients. The ordered writer rechecks
current connection ownership and range before issuing any ticket. Listener
placement is committed before walking, rider or platform publication can yield,
and a joining recipient remains reserved through its welcome projections.

Claims are scoped to an authenticated current connection and an ID actually
issued to it. Repeated begin/release are idempotent. A connection may own 4096
issued pending plus active leases. At this limit only new admission is denied;
existing active playback is never removed to make room. Unclaimed pending
admissions expire after 60 seconds. Active leases have no elapsed-time or FIFO
expiry. Failed transport, unavailable assets, disabled world audio and session
teardown release ownership immediately where known. Decode cancellation prevents
a late decoded buffer from starting after its lease has ended.

Each active instance is a private `sound:<playbackId>` acoustic anchor. It uses
the same listener/path/cabin indexes and `world_acoustics` deltas as continuous
sources, including initially fully blocked paths and leaving/reentering range.
Private source eligibility on movement uses the recipient's local audible
footprints and previous subscriptions. Range exit withdraws the acoustic plan
while the lease remains active through reentry.
Coordinates never serve as playback identity. Actor-local movement feedback is
nonspatial device playback and requires no world-spatial lease. Its existing
layer preference behavior is retained.

Transient IDs are compact hexadecimal process-wide counters shared by all
transient producers and never reset by checkpoint restoration. They are opaque
correlation values, not credentials or persistent world IDs. Every claim still
requires a ticket actually issued to the current connection. Reconnect and grid
restart retire the connection's old leases; superseded socket callbacks cannot
enter the new browser session.

WebSocket packets use compact JSON without separator whitespace. Typed packets
serialize directly; user text containing an isolated Unicode surrogate falls
back to escaped JSON so the socket can still encode it safely.


### Environmental effect profiles

Platforms and named regions persist `effects` (up to 12 ordered effect stages)
and `environmentPriority` (integer -1000 through 1000, default 0). Missing fields
load as an empty unconfigured chain and zero priority. Their existing property
projections expose the generic `effects` control and shared numeric priority
field. `effect_editor` accepts `platform` and `region` targets and uses the
current entity revision and effective edit permission for every mutation.

The `elevator_stops` target reuses `effect_editor` for an elevator's stop list.
Its list page has `open:<index>` rows and `add`, which adds the actor's square;
a stop's page has `x`, `y` and `z` number rows (`<axis>:set`, `previous`,
`next`, `pageUp`, `pageDown`) plus `bypass`, `up`, `down` and `remove`. Every ordered list moves entries with `up` and `down` only; any other direction is refused.
A stop's page starts with a `name` text row (`valueType: "text"`, `maxLength`) whose `name:set` action takes the typed name in the request's `text`. The result's `chain` is empty. An elevator keeps at least one stop. A refused edit returns `ok: true` with the
reason in `message` and the current page, so the editor stays open.

World and microphone acoustic source plans carry optional `sourceEnvironmentId`
and `listenerEnvironmentId`. Selection uses generic indexed volumes, highest
priority then stable ID; the browser resolves profile IDs through maps updated
by committed platform/region packets. Actor-local `world_sound` feedback also
carries both selection IDs even though it needs no spatial playback lease.

`world_acoustics.listenerContext` is an optional replacement wrapper. An absent
wrapper leaves current listener context unchanged; a present wrapper selects its
`environmentId`, and an empty wrapper explicitly clears it. This survives the
grid's `exclude_none` serialization. A listener crossing an environment boundary
receives this context even without active spatial sources, so an ongoing local
feedback cue can retain its emission environment and follow its listener's new
context. Source upserts remain full entry replacements. The shared
`environmentListenerContexts.json` fixture checks the real server enter/leave
serialization and browser clear behavior.

The browser renderer resolves these stable IDs rather than testing world geometry
or guessing source identity from coordinates. A local feedback cue keeps the
source ID selection captured by its event while listener selection follows the
latest explicit context. Microphone source selections are keyed by peer identity;
world selections use their catalogue/lease acoustic anchor independently of
playback instance IDs.

Browsers report their own LiveKit speaking observation with `voice_speaking`.
While speaking, they refresh it every two seconds. The server expires a report
after six seconds without refresh and only accepts it from an active session
with `voice.send`. A stop report releases interruption immediately. Muting,
losing voice permission, and leaving the media room send a stop report. Permission
revocation and grid disconnection also clear the server observation directly.
Reconnecting requires a fresh speaking observation. Routing and microphone
pickup eligibility remain server decisions.
