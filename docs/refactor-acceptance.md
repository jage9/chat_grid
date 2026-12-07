# Refactor acceptance: issues 218–225

The review branch is `refactor/218-225-completion-reference`, exposed by
[PR #269](https://github.com/jage9/chat_grid/pull/269). The release is **0.3.0**.
The focused PRs and their merge history remain intact. The original #226 branch
and the earlier #244 audio reference are preserved.

The comparison base is `cdeb38ce45e12aa2b6befb40537c8129374e5afd` (main, including
#232). Architectural completion was recorded at `f88113f1`, including the
copied-world exercise and native UI audit at its identical client checkpoint.
Subsequent focused refinements are preserved in PRs #294, #295, #296 and #297.
Repeated movement/traffic measurements use `3068d1489aebb948ba2468b3ff91f279d5fef705`,
server app tree `2e6d2453bd2daa5f90059c03db7adeccf0d14ed5`. Follow-up
`94f61d0edace5acb250e6f0087f1e419205d6df3` additionally suppresses out-of-range
events when the recipient is already at the 4,096-ticket budget. That branch
was not reached in either measured workload; its regression passes separately.
Final indexed delivery is `0162bf161f3f2eac449fa71b390fa52de17524fd`, server app
tree `cf5a61e276ca42a32da81ce5949bd7526535e221`. The indexed comparisons below
measure that exact source. Its later fixture correction publishes an observer's
manual position changes and does not alter application code.

## Acceptance assessment

Client test paths below are relative to `client/src`; server tests are in
`server/tests`. Architecture and behavior documents are in `docs`.

| Issue | Assessment | Completed migration and evidence |
| --- | --- | --- |
| [218](https://github.com/jage9/chat_grid/issues/218) | Implemented | Voice, media, samples, emitters, ambiance, instruments, cabin/travelator audio, discovery and interface audio use shared rendering/resource infrastructure or the lightweight nonspatial adapter. Asset, timeline and source identities are separate. Package registration owns item audio updates, layers, retry and cleanup. Independent/shared timing, overlap, live recovery, spatial modes, preferences, allocation failures, reconnect and teardown retain regression coverage. See `audio-architecture.md`, `audio/environmentGraph.test.ts`, `audio/sourceRegistry.test.ts`, `audio/pianoSynth.test.ts` and the item audio runtime tests. |
| [219](https://github.com/jage9/chat_grid/issues/219) | Implemented | One authoritative evaluator supplies world and voice transmission, with grid-projected LiveKit eligibility applied through receiver subscriptions and publisher track allowlists. Indexed sources, listeners, paths and environments produce compact changes; historical voice pairs are evicted. Acoustic indexes update synchronously once per committed event, while per-recipient ordered writes cannot reapply older geometry. Moving/closed cabins, wall/door phases, unknown zones and silent-start leases are covered in `server/tests/test_acoustic_commit_order.py`, `test_world_acoustics.py`, `test_voice_acoustics.py` and `test_transient_acoustics.py`. |
| [220](https://github.com/jage9/chat_grid/issues/220) | Implemented | Existing packages own runtime hooks, sessions, input modes, packet claims, geometry, additional audio anchors and datasets. Piano recordings, radio link migration and elevator-specific policies no longer require central type branches. Registration conflicts fail during construction; acquired resources are rolled back. Installed examples demonstrate a runtime, a listener/waypoint and a custom mode without core dispatch changes. Physical package absence, deletion, disconnect, restore and shutdown are tested in `test_runtime_example.py`, `test_runtime_lifecycle.py` and registration tests. |
| [221](https://github.com/jage9/chat_grid/issues/221) | Implemented | Platform and region effects are configurable, inspectable, persisted and restored through normal editors. All applicable source adapters participate. Higher priority selects an overlap; stable identity breaks ties. Processing is source effects → source environment → transmission → a different listener environment → listener preferences/output. The same environment runs once. Crossfades, indexed membership, stable source identities and compatible shared buses have boundary, polyphony and cleanup coverage in `test_environment_projection.py`, `test_environment_index.py` and `audio/environmentGraph.test.ts`. |
| [222](https://github.com/jage9/chat_grid/issues/222) | Implemented | Typed committed events, indexed membership/proximity, fixed-deadline scheduling and owner-scoped tasks/subscriptions are used by existing runtimes. A failing observer cannot suppress healthy observers or the committed event. Deletion, disconnect, restore and shutdown retire owned work. Deterministic lifecycle/timing tests and installed timed/proximity examples cover extension behavior; the four-player checkpoint regression covers cancellation, queued edits/movement and retired teleport work. See `runtime-flow.md`, `test_runtime_tasks.py`, `test_proximity.py` and `test_checkpoints.py`. |
| [223](https://github.com/jage9/chat_grid/issues/223) | Implemented | Existing items compose emitter, playback, timing, destination, switch, text and interaction capabilities. Definitions retain conditional controls, overrides, actions and permission checks. Shared playback scheduling advances independently of radio. Installed examples demonstrate proximity triggers and destination travel with an authorized on-demand source playhead. Conflict/validation/order and actual old item operations are tested in `test_item_capabilities.py`, `test_item_playback.py`, the installed examples and `items/itemCapabilities.test.ts`. `item-type-template.md` documents the contracts. |
| [224](https://github.com/jage9/chat_grid/issues/224) | Implemented | Domain Pydantic/Zod models retain the validated envelope. Generated request schemas and actual serialized packet fixtures enforce parity, including defaults, capabilities, failures and correlation. Typed domain handlers own validation and mutations. World, player, session, interface, audio and device preferences have actual owners; item selection and field requests live in their controllers. Keyboard/touch invoke shared semantic commands using current grants. Reconnect, authentication, stale permissions, builder/item intents and persisted worlds have integration coverage. See `protocol-notes.md`, `test_wire_contracts.py`, `test_packet_handlers.py`, `network/wireContracts.test.ts` and state-owner tests. |
| [225](https://github.com/jage9/chat_grid/issues/225) | Implemented | Existing item, builder, administration, settings, library, checkpoint and effects menus use shared cursor/lifecycle and field sessions. Stable IDs, nested return, help, loading/empty states, confirmations and cancellation are preserved. Full signed coordinates and individual axes share one atomic draft, including migrated destination/start fields. Shared controls retain server constraints, revisions, queued adjustments, accepted feedback and rejected drafts. See `input/fieldEditorSession.test.ts`, `input/coordinateEditor.test.ts`, `input/menuControllers.test.ts`, the feature editor tests and the native audit below. |

The assessment includes migration of existing behavior, rather than only shared
interfaces. There are no intentionally deferred acceptance criteria. The limits
below describe validation scope and retained policies.

## Final investigation results

- Delayed-recipient transport regressions overlap item, wall and environment
  commits. Shared indexes remain canonical; raw packets and follow-up projections
  stay ordered for each recipient. Other recipients continue independently.
  Targeted rider status rechecks membership without rebuilding shared cabin
  geometry for every passenger.
- Generic geometry and audio no longer interpret `floorZs`. Package geometry
  supplies served levels and moving-car placement. The elevator package owns its
  shaft parser/support helper; there is no obsolete core import path.
- Empty wall indexes bypass ray traversal without bypassing enclosure, floor or
  authorization decisions. Tests retain one evaluator while adding/removing
  walls and verify identical serialized plans/admissions against distant walls.
- The client registry owns shared audio refresh/spatial scheduling and samples a
  shared listener. Its conservative candidate index preserves preload/hysteresis
  margins, carried items, occupied cabins and live-owner retirement.
- Zero-transmission playback is admitted and retained for later transitions.
  Active transient leases survive long overlaps; explicit end, disconnect and
  restore retire them. Pending expiry and a per-listener cap bound abandoned work;
  capacity rejection does not evict a valid old playhead.
- Piano teardown covers held notes, release/drum tails, running and pending
  previews. Confirmed item removal invokes package cleanup, even when a sibling
  callback fails, without stopping another piano or another item's world
  sample. Environment leases and source registrations return to zero after their
  documented retirement interval.

The 0.3.1 post-merge audio regression fixes premature retirement of short buffer
sounds. Natural input completion retains serial source/listener delay, echo and
reverb output; cancellation, layer disabling, item deletion and disconnect retire
owned tails immediately. Sequence words advance at input end, while their
acoustic lease lasts through the final tail. Fourteen native Web Audio rendering
checks include a bundled footstep delayed 500 ms, longer echo/reverb tails,
same-profile sibling cancellation and cleanup. A disposable live grid also
verified footstep retirement and disconnect through the normal movement/input
path. These are rendering/lifecycle checks, not a subjective listening verdict.

## World upgrade and concurrent operations

A disposable world was generated on main, then copied before upgrade. The copy
retained its account identity, recorded piano note-on/off data and song reference,
exact uploaded WAV bytes, and normalized legacy radio URL/volume. Its original
nine-dataset checkpoint restored and the server restarted successfully. Installing
a test package added a tenth dataset; a new ten-dataset checkpoint restored and
survived restart. Removing/reinstalling that package preserved its journal bytes.
The generated original world retained the same full-tree digest throughout.

The normal packet dispatcher also exercised four admitted players during an
actual delayed restore delivery. An old preview and stale edit were rejected;
requester cancellation held the restore gate until reconciliation; queued
movement followed the snapshot once; an old teleport task stayed retired;
disconnect completed; and a new edit succeeded on the restored revision.

Checkpoint restoration deliberately requires the installed dataset set captured
by the checkpoint. Attempting the old nine-dataset checkpoint with the tenth
package installed fails without changing the live world. If the manifest promises a registered dataset and its file is missing, startup
fails closed; additive package installation does not
silently recreate lost data.

## Measured workloads

The architectural comparisons below use real in-process dispatch/recording
transport and mocked Web Audio with the same locked dependencies. The later
movement/traffic measurements distinguish dispatch, serialization and compressed
WebSocket frames. None measures production latency, decoding or sound quality.

| Metric | Main | Completed architecture |
| --- | ---: | ---: |
| Voice candidate checks for 20 warm moves, 128 clients/608 items | 327,680 | 3,680 |
| Full voice snapshots dumped for change detection in those moves | 2,560 | 0 |
| Voice packets / compact JSON bytes in those moves | 62 / 27,574 | 62 / 27,574 |
| Client continuous playback visits per movement refresh | 1,824 | 3 |
| Cached voice pairs after 32 encounters and final departure | 32 | 0 |
| Panners/spatial updates for eight organ voices plus four drum hits | 12 | 1 |
| Timers / connected oscillators immediately after synth teardown | 12 / 24 | 0 / 0 |
| Median batch of 512 lookups across 2,000 regions | 38.300 ms | 0.851 ms |

The sparse movement fixture preserves voice packet counts/bytes while adding
authoritative world plans. Across five cabin ticks with three riders, total
voice publications fell from 33 to 18 packets by removing 15 unchanged
status-triggered snapshots. Eight admitted transient claims all
release to zero active leases/private indexes. Twenty-four environment sources
share one listener bus; crossing briefly uses two, and teardown returns to zero.
Among 2,000 proximity watches, 512 movements sample 512 providers and produce 128
entries/exits.

An earlier integrated run showed a material movement-cost increase. Profiling
identified 50,400 unnecessary edge lookups through empty geometry; the final
constant-time index guard reduces these to zero while preserving 2,580 accepted
hearing plans. A separate 256-wall fixture retains tracing and produces the same
hearing-plan digest before/after. Independent arrival and carried-item queries
still enumerate items; exact-cell rejection avoids unnecessary package geometry.

### Repeated movement and traffic refinement

The original single-run movement median, 32.047 ms on main versus 33.732 ms on
the completed refactor, was followed by three independent comparisons of ten
process pairs each. Every process registered 24 accounts in a fresh database,
loaded 500 widgets and 2,000 regions, warmed twice and measured ten concurrent
24-player ticks. Pair order alternated. No concurrent local builds/tests ran
during the final two comparisons. Bootstrap intervals resample whole pairs
20,000 times; absolute medians vary substantially between process windows.

The first repeated main/refactor comparison found a paired median dispatch
increase of 4.885 ms (95% interval +0.530 to +9.047). The refinements remove
duplicate fanout coordination, nonactor arrival geometry queries, repeated
source placement, unnecessary packet copies and sound delivery outside range.

| Metric, ms | Completed refactor to refined: paired change [95% interval] | Main to refined: paired change [95% interval] |
| --- | ---: | ---: |
| Median dispatch tick | -5.719 [-16.808, +0.395] | +3.425 [-2.488, +10.387] |
| CPU across ten dispatch ticks | -117.188 [-234.375, -7.813] | +62.500 [0.000, +93.750] |
| Median production JSON encoding/byte accounting per tick | -3.651 [-5.029, -3.145] | -2.582 [-3.097, -2.398] |
| Synthetic sequential dispatch plus encoding | -9.632 [-22.296, -2.958] | +0.768 [-6.255, +8.189] |

The last row sums each tick's measured dispatch and separate encoding pass,
then computes process medians and paired differences. It excludes compression,
transport waits, lease requests and browser processing; it is not an end-to-end
latency result. A latency improvement over main is unestablished. Dispatch alone
was slower than main in eight pairs and faster than the completed refactor in
eight pairs. Authoritative admission/plans remain an additional CPU cost.

The profile reduces tasks from 6,480 to 6,240, gathers from 250 to 10, source
point resolutions from 8,100 to 5,520 and model copies from 5,760 to 2,820 over
ten ticks. The 6,240 uncontended lock acquisitions take about 1.1 ms total;
locks are not the bottleneck in this fixture. The remaining 5,520 nonlocal
admission checks and 2,580 initial plans preserve geometry and silent starts.
All position traces, 5,760 position deliveries, 240 arrivals, 120 item discoveries
and 240 local feedback events agree. All admitted plans match by normalized
content. The recording-only fixture writes 8,820 rather than 11,760 packets;
it does not model browser playback claims.

A separate two-wave, 24-client replay keeps the first sounds active across a
wall transmission change, routes actual begin/release intents through the grid
and measures every packet in both directions. The production JSON serializer
feeds 24 negotiated WebSocket protocol pairs with permessage-deflate, 12-bit
windows, context takeover and masked client frames. Compression dictionaries
are warmed and every frame round-trips through its peer decoder.

| Both-direction exchange | Messages | JSON bytes | Compressed WebSocket frame bytes |
| --- | ---: | ---: | ---: |
| Main `cdeb38ce` | 2,496 | 404,352 | 43,152 |
| Completed refactor `0e7f335a` | 7,355 | 1,259,788 | 268,116 |
| Refined `3068d148` | 3,515 | 494,929 | 61,361 |

Compressed traffic falls **77.1%** against the completed refactor, remaining
**42.2% above main**, which has no transient acoustic lease protocol. Final
traffic is 15,637 frame bytes inbound and 45,724 outbound. It includes 1,132
begin/release requests, all 566 admitted initial plans, 31 changed active plans
and 566 ordered release removals. Every plan matches the prior contract and all
leases/indexes clear. The 730 releases for unissued IDs, 1,862 positive replies
and 566 duplicate begin plans disappear in this non-phase fixture. Changed
plans, live phases, resets and denied begins retain required feedback.

Compact JSON and process-unique short IDs reduce bytes without a catalog or
additional cache layer. Metadata sensitivity on the exact final compressed
stream found only 0.63% total savings from transparent defaults, 3.35% from
derived inline IDs and 4.25% from equal coordinates/zones. Removing URLs entirely
saved at most 2.62%, before reference/catalog costs. These are separate,
nonadditive counterfactuals. The implementation retains canonical event origins,
recipient-resolved placement, explicit environment replacement/clearing and
direct asset URLs. Actor-local IDs also identify owned local playback. The
bounded pending ticket temporarily retains its delivered plan for claim
comparison; activation clears that reference and uses the existing projection
cache. Active removal packets prevent older queued upserts resurrecting anchors.

Frame totals exclude TLS/TCP overhead, handshakes, control frames, login,
snapshots, asset downloads, device work and network latency. Saved sanitized
vectors, profile counts and reproduction scripts are in the local ignored
`plans/movement-refinement-3068d148-final.zip` evidence bundle.

### Indexed recipients before scheduling

PR #297 queries the existing spatial listener index before reserving sound
delivery work. Exact range checks cover package-owned item footprints, served
elevations and both door-side placements. Actor feedback and pending admissions
remain eligible. Mixed batches still send positions to everyone, attaching audio
only for nearby recipients. Ordered writes recheck current range and connection
ownership. Walk, rider and platform placement commits before asynchronous
publication, using the same prepared event so indexes update once. Joining
clients stay reserved through their welcome projections.

The sparse fixture has 48 accounts in twelve four-player clusters, 80 cells
apart. A listener inside the query box but outside the sphere checks exact
admission. A standalone wave emits 48 sounds; a mixed wave submits 48 concurrent
moves. Instrumented count runs verify the same recipients, plans, feedback and
position-before-sound order. Separate timed runs alternate ten process pairs,
with two warmup and ten measured waves per phase and no concurrent local builds.

| Work per sparse wave | Previous | Indexed |
| --- | ---: | ---: |
| Standalone recipient writer tasks | 2,304 | 120 |
| Mixed position writer tasks | 2,304 | 2,304 |
| Mixed writer bundles carrying sound | 2,304 | 120 |
| Exact admission calculations, either phase | 2,256 | 216 |
| Remote plans / local feedback, either phase | 72 / 48 | 72 / 48 |

Each indexed wave makes 48 index queries returning 192 broad candidates before
exact selection. Standalone writer tasks fall **94.8%**. Position-only writers
remain necessary in mixed broadcasts.

| Sparse dispatch, ms per 48-player wave | Previous median | Indexed median | Paired median difference [95% interval] |
| --- | ---: | ---: | ---: |
| Standalone sounds | 29.579 | 5.457 | -24.249 [-32.252, -20.338] |
| Mixed movement and sound | 68.590 | 45.495 | -18.154 [-23.662, -12.470] |

Both sparse phases improve in all ten pairs. The repeated dense 24-player,
500-item, 2,000-region fixture still needs all position recipients. Its paired
dispatch difference is +2.696 ms [-1.250, +4.998], slower in six pairs; this does
not establish a dense latency improvement or regression. Encoding and output
are unchanged within measurement variance. These dispatch timings exclude
serialization, compression, browser work and network latency.

The full bidirectional lease replay, using the same footstep seed in both
revisions, matches every count and plan: 3,515 messages, 494,944 JSON bytes and
61,270 compressed frame bytes (15,637 inbound, 45,633 outbound). It preserves
566 initial admissions, 31 active changes and 566 release removals. This
optimization saves recipient work rather than further changing the protocol.
The earlier unseeded 61,361-byte replay remains a separate sample.

Sparse enumeration guards, concurrent boundary crossings, delayed range checks,
gain-zero starts, admission, relocation and blocked elevator publication are
covered in `test_indexed_sound_recipients.py`,
`test_indexed_recipient_lifecycle.py` and `test_elevator_sound_recipients.py`.
The complete sanitized vectors, counters and reproduction scripts are in the
local ignored `plans/spatial-delivery-0162bf16.zip` bundle.

Consolidation also removes central dispatch and duplicate state rather than
renaming files alone. Against main, `server.py` falls from 5,179 to 3,965 lines,
`main.ts` from 3,373 to 3,069, and the old 2,336-line packet-model file becomes a
269-line domain assembly. The 1,181-line browser protocol assembly becomes 41
lines. These counts describe ownership changes, not a blanket reduction in total
code: the release adds environment processing, indexed projections and regression
coverage.

## Controls and announcement audit

Muted native Chromium, a temporary profile/fake microphone and a loopback grid
ran the same integrated code. The normal Speed control produced one grid update
and exactly one live-region announcement, `10.1`, after the accepted ACK. Escape
returned focus. A real ownership change withdrew Add item while its chooser was
open, announced the quota reason once, retained focus, and sent no stale intent.

The three-stop cabin chooser reopened through touch Commands while moving. Its
arrival refresh was silent and the grid arrival was announced once. Full signed
coordinates and an axis adjustment shared a draft through real rejection and
repair/save. Settings focus, keyboard/touch chat and mute, one-shot climb, held
Enter, cancellation and Space help passed. Background connection reset no longer
adds an unnecessary denial/cancel announcement. Detailed instructions remain in
on-demand help.

The final stale-edit audit additionally exercised concurrent item and grid
settings edits against a real muted browser/grid. Each rejection announced one
short notice, such as `Item changed. Review and retry.` Drafts, canonical values
and revisions remain internal; retry uses current authority. Coordinate drafts
and effect drafts survive rejection. Checkpoint and menu background refreshes
stay silent; accepted property adjustments announce only their value.

## Validation scope

The combined client passes 2,266 tests, lint, type checking and production build.
Protocol artifact freshness and serialized wire parity are checked separately.
The full Windows checkpoint passed 1,359 server tests with three platform skips
and three privileged-symlink exclusions. The refined `3068d148` Linux CI passes
all 1,382 server tests, lint/format, typing, security, client and Docker jobs.
The later full-budget range guard passes 32 focused server cases locally, with
1,098 browser lease/wire/stale-socket tests also passing; its final CI is recorded
in the PR. Earlier copied-world/package and muted interaction evidence is reused
where these transient protocol/copy changes do not alter persistence or controls.
The final indexed-delivery slice passes its focused geometry, ordering,
admission and relocation cases plus repository hooks. Its final complete
server/client/security/Docker CI results are recorded in PR #269 before merge.
Local Windows uses Python 3.13.13, Node 26.13.0 and TypeScript 5.9.3 with the
checkout's unchanged locks; client CI also validates its declared Node 26.5.1.
The final PR records Linux server/security, client and Docker results.

Three Windows filesystem tests need privileged symlink creation and are excluded
locally; Linux CI covers them. Existing Vite chunk-size/Rollup annotation warnings
remain. Playback stayed muted: subjective listening, physical output-device
behavior and production network latency are outside this audit. Large client
audio footprints use a conservative capped-index fallback, then the same exact
admission rules; ordinary movement does not scan the full item roster.
