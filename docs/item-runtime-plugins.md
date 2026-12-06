# Item runtime packages

Item packages declare `runtime_factory: "create_runtime"` in `ITEM_TYPE_PLUGIN`.
Factories receive authoritative shared item operations and return an object with
`shutdown() -> Awaitable[None]`. Registration validates factory/lifecycle presence;
client package registration validates deterministic order, IDs and mode ownership.

Core calls optional hooks for start, disconnect, removal, use, secondary use,
packet dispatch, projections, placement and accepted updates. The owning package
provides its operations; core retains authorization, mutation ordering and normal
validation. Register custom packet handlers through `packet_handlers`; duplicate
packet owners are rejected before dispatch. The four established runtime aliases
retain concrete types for existing domain callers, while registry iteration owns
shared lifecycle dispatch.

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
