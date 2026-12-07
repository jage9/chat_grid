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

The installed server packet registry owns request definitions. Item packages register their Pydantic request model, handler, permission and rate budget through `RuntimePacket`. They cannot replace another package or a builtin discriminator. The normal server dispatch boundary still checks authentication, admission, revoked connections and the world operation gate before invoking the handler.

Run `cd server && uv run python -m tools.protocol_contracts --write` after changing a packet or installing a package. This generates browser request types and JSON Schemas from the live registry. `protocol.ts` reexports the generated request union; it no longer maintains a second request union. Package behavior receives `signalingSend`, backed by `SignalingClient.sendRegistered`, which validates the installed schema before sending. A rejected or disconnected send returns false. Device validation supplies no authorization: the server rechecks current grants and world state.

Response Zod schemas retain intentional device behavior such as ignoring unsupported optional controls. Generating those schemas wholesale would remove those filters. Instead, CI checks every declared response discriminator against authoritative server serialization, including omitted defaults, populated optional fields, numeric boundaries and each enum alternative. A newly added enum alternative must reach the browser decoder even when its first alternative remains unchanged. Dictionary-shaped public controls have explicit validated metadata contracts; unknown optional metadata remains available to other clients.

`server/tests/test_wire_contracts.py` rejects stale generated artifacts and checks installed package coverage, malformed envelopes and required request fields. `client/src/network/wireContracts.test.ts` consumes the serialized response cases and actual session recordings. The session recording executes real JSON handlers for authentication, admission, item creation/editing, builder creation, a revoked permission, disconnect and reconnect. Only generated identities, bearer tokens, build identifiers and timestamps are canonicalized. Metadata, accepted values, effective capabilities, denial feedback and request IDs are retained. `registeredRequests.test.ts` consumes the request cases, including their runtime field constraints; `signalingClient.test.ts` checks validated sending through the socket lifecycle.

Use `uv run python -m tools.protocol_contracts` to check artifacts without rewriting. Normal server pytest runs perform the same freshness checks, and normal browser tests validate the wire cases. The generator uses an isolated temporary authentication database and idle runtime discovery; it does not connect to a deployed grid.

This change does not alter persisted world layout. An item's `version` remains its edit revision, not a serialization schema version. Persisted parameter changes belong to the owning package's validation/normalization contract; an incompatible persisted layout must declare its own schema version and an explicit loading policy. Request registration, wire correlation and a live edit revision must not be used as implicit data migrations.
