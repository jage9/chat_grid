# Protocol contract ownership

Pydantic contracts live in `server/app/protocol_models/`, alongside a small common envelope and metadata layer. Production consumers import their owning domain directly. `models.py` remains a public catalogue namespace for existing integrations and inspection; it contains no model implementations. `protocol_models/envelope.py` owns the builtin request union and its validated adapter, while registered package requests retain their own authorization boundary. The generator discovers response models from domain modules rather than relying on facade reexports.

Browser schemas follow the same ownership in `client/src/network/domains/`; sound-library schemas retain their existing `soundLibraryProtocol.ts` module. Each domain exports a tuple of its incoming message schemas and a corresponding message type. `protocol.ts` composes those tuples into one validated incoming envelope and reexports public contracts. Shared metadata and unsupported-control filters remain shared. Adding a decoder to its domain makes it participate in the envelope and the exhaustive contract checks.

| Responsibility | Contract module |
| --- | --- |
| Envelope, coordinates, shared metadata | `common`, `envelope` |
| Authentication, admission and world snapshots | `session` |
| Movement, location and readouts | `player` |
| Chat delivery | `chat` |
| Item operations and interaction sessions | `items` |
| Acoustic/media events and effect editing | `audio`, `effects` |
| World geometry and authoring | `spaces`, `builder` |
| Administrative offers and mutations | `administration` |
| Semantic commands and grid settings | `commands` |
| Sound resources and management | `library` / `soundLibraryProtocol.ts` |

Domain modules depend on common contracts or another explicitly imported data contract, never on the server entry point or browser application state. Registration belongs to the owning domain; transport, authentication and world mutation remain separate from schema parsing. Moving contracts into these modules preserves their serialized fields, defaults and constraints, checked by the existing generated artifacts and real session recordings.

`PacketHandlers` registers concrete Pydantic request models with typed asynchronous callbacks and an explicit owner. A second model cannot shadow the same wire discriminator. The item domain uses the same dispatcher for generic operations and package-owned builtin item requests; packages cannot intercept generic operations or other domains' requests. New package messages must use `RuntimePacket`, with their schema, grant and rate policy. Adding a domain handler does not admit a schema or bypass the transport gates.

`domains/grid_settings.py` owns settings inspection, current-grant checks and versioned commits through a focused service record. `GridSettings` owns the accepted values and persistence; server title/description/MOTD accessors read that owner rather than maintaining separate mutable copies. The entry point applies derived world-store/platform settings and publishes branding. Existing settings request/reply contracts and durable layout are unchanged.

`domains/administration.py` registers concrete handlers for role and account requests. It owns eligible role/user choices, permission toggles, last-administrator restrictions, mutations, correlated denials and promotion announcements. Its service record supplies authentication storage, delivery and the session effects of a committed change. Every request refreshes the actor's committed grants after the common world gate, including account ban/unban/deletion and read-only account lists. A stale connection permission cache cannot authorize an administrative action after its grant was withdrawn. The entry point retains session revocation and permission/media synchronization.

`domains/builder.py` registers world authoring, doors, regions, walls, ambiances, travelators and inclines through `BuilderServices`. Wall, ambiance and region changes share authorization, failure refresh, save/publication and correlated replies; their store callbacks retain revision and geometry checks. `domains/platform_builder.py` owns platform support checks and player relocation. Item-specific placement rules pass through the item runtime's validated package hooks. Service callbacks resolve current clients/items/resting locations after restore, and the entry point supplies persistence and carried-item synchronization. Authoring helpers depend on these focused services rather than the websocket server. Existing rejected raw edit paths remain unable to mutate the world.

Builtin world requests recheck admission, authentication and connection replacement/revocation after waiting for the checkpoint gate. World effect edits and discovery/readout queries use that gate too, so they observe the committed world after restore. Effect handlers still recheck the current target, grant and chain revision. Local microphone effect preferences remain available while a world checkpoint holds the gate because those requests change no world state.

The installed server packet registry owns request definitions. Item packages register their Pydantic request model, handler, permission and rate budget through `RuntimePacket`. They cannot replace another package or a builtin discriminator. The normal server dispatch boundary still checks authentication, admission, revoked connections and the world operation gate before invoking the handler.

Run `cd server && uv run python -m tools.protocol_contracts --write` after changing a packet or installing a package. This generates browser request types and JSON Schemas from the live registry. `protocol.ts` reexports the generated request union; it no longer maintains a second request union. Package behavior receives `signalingSend`, backed by `SignalingClient.sendRegistered`, which validates the installed schema before sending. A rejected or disconnected send returns false. Device validation supplies no authorization: the server rechecks current grants and world state.

Response Zod schemas retain intentional device behavior such as ignoring unsupported optional controls. Generating those schemas wholesale would remove those filters. Instead, CI checks every declared response discriminator against authoritative server serialization, including omitted defaults, populated optional fields, numeric boundaries and each enum alternative. A newly added enum alternative must reach the browser decoder even when its first alternative remains unchanged. Dictionary-shaped public controls have explicit validated metadata contracts; unknown optional metadata remains available to other clients.

`server/tests/test_wire_contracts.py` rejects stale generated artifacts and checks installed package coverage, malformed envelopes and required request fields. `client/src/network/wireContracts.test.ts` consumes the serialized response cases and actual session recordings. The session recording executes real JSON handlers for authentication, admission, item creation/editing, builder creation, a revoked permission, disconnect and reconnect. Only generated identities, bearer tokens, build identifiers and timestamps are canonicalized. Metadata, accepted values, effective capabilities, denial feedback and request IDs are retained. `registeredRequests.test.ts` consumes the request cases, including their runtime field constraints; `signalingClient.test.ts` checks validated sending through the socket lifecycle.

Use `uv run python -m tools.protocol_contracts` to check artifacts without rewriting. Normal server pytest runs perform the same freshness checks, and normal browser tests validate the wire cases. The generator uses an isolated temporary authentication database and idle runtime discovery; it does not connect to a deployed grid.

This change does not alter persisted world layout. An item's `version` remains its edit revision, not a serialization schema version. Persisted parameter changes belong to the owning package's validation/normalization contract; an incompatible persisted layout must declare its own schema version and an explicit loading policy. Request registration, wire correlation and a live edit revision must not be used as implicit data migrations.
