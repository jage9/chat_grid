# Item runtime packages

Item packages declare `runtime_factory: "create_runtime"` in `ITEM_TYPE_PLUGIN`.
Factories receive authoritative shared item operations and return an object with
`shutdown() -> Awaitable[None]`. Registration validates factory/lifecycle presence;
client package registration validates deterministic order, IDs and mode ownership.

Core calls optional hooks for start, disconnect, removal, use, secondary use,
packet dispatch, projections, placement and accepted updates. The owning package
provides its operations; core retains authorization, mutation ordering and normal
validation. Register custom packet handlers through `packet_handlers`; duplicate
packet owners are rejected before dispatch. Recovery placement, pre-disconnect
relocation, session release, control refresh and acoustic phases use typed optional
hooks. Core construction does not require any particular builtin package.

Creation uses prepare_add and placement_position. Duplication prepares a detached
candidate, performs ordinary validation and geometry checks, then invokes
commit_duplicate before publishing. Piano recording copies are persisted only at
that commit boundary; a failed save preserves the source and publishes no copy.

Elevator occupancy, shaft support and accepted placement feedback live in the
package. Widget dimension display is a stateless package projection. Radio source
metadata cleanup belongs to the radio runtime. Wheel announcements are independently
owned by item and initiating session; deletion, disconnect and world teardown
cancel them before they can publish stale outcomes.

The registry tests exercise generic lifecycle/projection participation and reject
malformed factories. Wheel tests use injected sleep to verify independent results
and cancellation without waiting three seconds. Existing item, elevator, field,
duplication and cooldown tests preserve the domain contracts.

Packages can declare `event_subscriptions(services)` returning typed
`RuntimeSubscription` records. The dispatcher owns their `runtime:<type>` scope;
dynamic observers and proximity watches use `item:<id>` or `session:<id>` scopes.
`services.events` reports committed state, while `services.proximity` provides
indexed inclusive crossings with source-change invalidation. Observers schedule
owned work instead of mutating world state inline. The scheduled
`services.perform_item_use` operation rechecks live eligibility and the displayed
version through the existing action rules. The executable counter example
demonstrates an explicitly armed trigger and its lifecycle cleanup.

Optional runtime callbacks are represented by `items/runtime_contract.py:RuntimeHooks`.
Registration rejects non-callable hooks, incompatible argument counts and synchronous
implementations of asynchronous hooks. The core dispatches typed callback records;
reflection is confined to registration and replacement, not individual action paths.

Factories receive `RuntimeServices`, a frozen callback/service bundle. Item and
client mappings are read-only views and refresh with the current world. Existing
clock, radio and piano constructors consume narrower structural host protocols.
Factories construct idle runtimes; startup remains separate from discovery.

Factories are synchronous and must not start asynchronous work. Each package gets
its own `services.registration`: register an acquired synchronous resource with
`own(release)` immediately. Constructor event subscriptions and proximity watches
are captured automatically. A factory, hook, packet or subscription validation
failure releases all registrations in reverse acquisition order without scheduling
async shutdown. A release failure is logged and cannot hide the original error or
skip another resource. Async factories and awaitable factory results are rejected.

`await item_runtime.start()` serializes startup with shutdown and permanent disposal.
Package start hooks may return `None` or an awaitable. Partial startup includes the
failing package in rollback, waits for every cleanup and preserves the original
startup error. `shutdown()` cancels active work while retaining idle registrations
for restore/restart; `dispose()` also releases permanent constructor ownership.
Cleanup is idempotent and isolates package failures. Cancellation drains cleanup
before releasing the lifecycle lock. Acquire transient subscriptions/watches through
startup or interactions, with a corresponding restart path; constructor ownership
does not replay a watch cleared during restoration.

Generic use and secondary-use actions take `(item, nickname)`. The unused universal
clock formatter argument was removed; packages own their presentation and audio.

Custom request models register via `custom_packets` as `RuntimePacket` values with
an explicit permission and rate budget. The discriminator chooses a registered
Pydantic model before validation. Collisions with builtins or other packages are
rejected. The server applies authenticated/world-ready/revoked checks, the world
mutation gate, current permission and rate checks before dispatch. Each package
still validates its target, version and current action eligibility. Contract tooling
can inspect `ItemRuntime.packet_schemas.models` for builtin and registered schemas.

The counter example now includes a real runtime and `counter_pulse` request. Its
ordinary use action increments persisted state through normal item validation;
its custom request schedules a current-value readout with owned cleanup. The
executable example test installs the package in an isolated copied application,
then exercises actual startup discovery, JSON validation, authorization, stale
requests, action execution, delayed responses, deletion, disconnect and restore.
It adds no central type aliases or per-item dispatch branches.

Client plugins declare exclusive packet and command ownership. Collisions reject
registration, declared packets/commands route directly to their owner, and duplicate
dynamic palette commands reject publication. Construction/initialization failure
rolls back all constructed resources in reverse order. Cleanup releases every
behavior even if one fails; errors are reported rather than interrupting the
application's remaining disconnect cleanup.
