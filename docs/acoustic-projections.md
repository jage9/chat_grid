# Authoritative world audio projections

The grid's `AcousticEvaluator` owns wall, door and cabin transmission for voices
and world sounds. `WorldAcoustics` projects nearest item points, served landings,
carrier zones, moving elevator cabins, ambiance rectangles and peer positions.
The browser retains distance attenuation, direction, device presentation and
interpolation of server-supplied cabin timelines. Browser wall tracing and cabin
eligibility calculations have been retired.

`world_acoustics` replaces a session's registered source plans. Stable prefixed
identities distinguish an item's ordinary emission from its moving elevator
motor and separate ambiance and peer sources. Identical snapshots are suppressed;
unchanged fixed paths reuse a bounded cache. Sources outside their configured
range have zero-gain plans without tracing walls. Moving cabins refresh their
server-sampled position and phase. Disconnect releases the recipient's caches.

Recipient transforms attach `acousticPlan` to world samples, item use sounds,
clock sequences and piano notes without mutating the shared broadcast packet.
Door samples use the listener's side of the wall before resolving transmission.
Transient source identities participate in subsequent projections, allowing a
sample already playing to respond to listener movement and geometry changes.
These identities are retained for five minutes, capped at 128 per listener, and
cleared on restore/disconnect. Continuous playback uses registered source plans
and has no transient timeout. Browsers only interpolate the supplied factors.

Plans include selected source/listener environment identities. The grid chooses
the highest-priority containing platform or region with a nonempty chain, using
prefixed identity order to break ties. Bounds are inclusive at exact elevation.
Cabins do not inherit floor environments. The renderer resolves selected
identities against current effect chains; each source and listener stage remains
separate from transmission and device processing.

`server/tests/test_world_acoustics.py` checks the shared acoustic geometry cases,
transient updates, range pruning, path reuse, door-sided playback and recipient
isolation. Its serialized packet fixture is consumed by
`client/src/audio/worldAcousticPlans.test.ts`; protocol contract tests cover the
same plan shape on every transient packet domain.
