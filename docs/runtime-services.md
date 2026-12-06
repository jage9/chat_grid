# Runtime services

`server/app/runtime_tasks.py` supplies owner-scoped work. Use a stable owner
identity (for example `item:<id>` or `session:<id>`) with `spawn` or `periodic`.
`cancel(owner)` cancels all that owner's work before yielding, and returns an
awaitable that joins cleanup. `close()` retires all current work and allows a
restored runtime to restart. Cancellation is never swallowed. Callers still
own exception handling for one-shot tasks.

Door reconciliation and travelator movement use the shared periodic runner.
Each tick completes before the next delay starts: missed time produces no
catch-up burst. Domain intervals, eligibility, movement validation, keypad
deadlines and failure logging stay in their own runtimes. Tests can inject the
runner's delay instead of waiting for wall-clock time.

`server/app/world_events.py` defines internal committed-change notifications.
`WorldEvents.subscribe(owner, kinds, callback)` returns an idempotent release
handle. Delivery awaits a registration-order snapshot. Removing a subscription
before its turn prevents that callback; new subscriptions begin at the next
notification. Observer errors are logged and isolated so remaining subscribers and committed
packet delivery continue; cancellation still propagates. Derived events are delivered depth-first. Subscribers must not mutate
authoritative state or republish their triggering kind.
Authorization and commits belong in existing operations before notification.
Release item/session subscriptions on deletion/disconnect; clear old-world
subscriptions when tearing down a restored runtime.

`Membership` accepts identities returned by an authoritative spatial query,
leaving range, boundary inclusion and permission policy in that query. It
deduplicates memberships and reports sorted exits before sorted entries.
Repeated identical observations produce no events. Removal reports final exits
once; restore clears old-world state without inventing movement.

For a future proximity announcement, query the existing acoustic evaluator for
eligible source identities after movement, pass those identities to
`Membership.update(listener_id, source_ids)`, and publish the returned events.
Subscribe the owning item's runtime to `enter`; schedule its authorized action
with `RuntimeTasks.spawn(item_owner, action())`. Cancel the owner and release its
subscription when the item is removed. Do not use an event to bypass the
action's current eligibility check.

Committed broadcasts are observed once before recipient fanout, including with
an empty roster. `WorldRuntimeEvents` translates changed position snapshots
(walking, climbing, elevator and teleport movement), item updates/removals and
region edits into internal notifications. Recipient projections remain separate.
The region membership subscriber uses the same inclusive bounds and elevation
query as location readouts. Facing-only updates do not synthesize movement;
repeated positions do not repeat notifications.
