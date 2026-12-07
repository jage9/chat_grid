# Refactor acceptance: issues 218–225

The review branch is `refactor/218-225-completion-reference`, exposed by
[PR #269](https://github.com/jage9/chat_grid/pull/269). The release is **0.3.0**.
The focused PRs and their merge history remain intact. The original #226 branch
and the earlier #244 audio reference are preserved.

The comparison base is `cdeb38ce45e12aa2b6befb40537c8129374e5afd` (main, including
#232). Final code is `f88113f1ef91cff8b24dc220adbf5b08dc4e2135`, with server app
tree `7f2c35edec4af9517566f814f625c85c394f7798`. The native UI/client audit ran at
`d55d5d02d5d848e78e7dfd7bb41a1581f0e771bf`; its complete client tree is identical
to the final code. The final performance comparison and copied-world exercise
use the final server tree.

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
  callback fails, without stopping another piano or an already-issued world
  sample. Environment leases and source registrations return to zero after their
  documented retirement interval.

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

These are synthetic, reproducible comparisons with the same locked dependencies,
using real in-process dispatch/recording transport and mocked Web Audio. They do
not measure websocket/LiveKit traffic, device latency, decoding or sound quality.

| Metric | Main | Final code |
| --- | ---: | ---: |
| Voice candidate checks for 20 warm moves, 128 clients/608 items | 327,680 | 3,680 |
| Full voice snapshots dumped for change detection in those moves | 2,560 | 0 |
| Voice packets / compact JSON bytes in those moves | 62 / 27,574 | 62 / 27,574 |
| Client continuous playback visits per movement refresh | 1,824 | 3 |
| Cached voice pairs after 32 encounters and final departure | 32 | 0 |
| Panners/spatial updates for eight organ voices plus four drum hits | 12 | 1 |
| Timers / connected oscillators immediately after synth teardown | 12 / 24 | 0 / 0 |
| Median batch of 512 lookups across 2,000 regions | 38.300 ms | 0.851 ms |
| 24-player open-area movement tick median | 32.047 ms | 33.732 ms |

The sparse movement fixture preserves voice packet counts/bytes while adding
authoritative world plans. Across five cabin ticks with three riders, total
voice publications fell from 33 to 18 packets by removing 15 unchanged
status-triggered snapshots. Eight admitted transient claims all
release to zero active leases/private indexes. Twenty-four environment sources
share one listener bus; crossing briefly uses two, and teardown returns to zero.
Among 2,000 proximity watches, 512 movements sample 512 providers and produce 128
entries/exits.

The open-area workload used two warmups and ten measured batches, 24 clients, 500
widgets and 2,000 regions. Both revisions delivered 5,760 positions, 5,760 world
sounds and 240 arrivals, with identical final coordinates. World-sound JSON grew
from 1,041,096 to 1,970,896 bytes with authoritative metadata. Main/final movement
p95 was 205.353/169.367 ms, and aggregate process CPU was 375.000/359.375 ms.
These short in-process samples do not establish an overall throughput improvement.

An earlier integrated run showed a material movement-cost increase. Profiling
identified 50,400 unnecessary edge lookups through empty geometry; the final
constant-time index guard reduces these to zero while preserving 2,580 accepted
hearing plans. In a controlled immediate before/after run, open-area movement
median was 41.792/33.732 ms. A separate 256-wall fixture retains tracing and
produces the same hearing-plan digest before/after; its timing variation is not
evidence of a dense-wall speedup. Independent arrival and carried-item queries
still enumerate items; exact-cell rejection avoids unnecessary package geometry
calls. Additional authoritative world-sound metadata remains a wire-size cost.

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

## Validation scope

The combined client passes 2,265 tests, lint, type checking and production build.
Protocol artifact freshness and serialized wire parity are checked separately.
The full Windows checkpoint passed 1,359 server tests with three platform skips
and three privileged-symlink exclusions. The final wall-index guard additionally
passes its focused acoustic/transient/ordering regressions; final Linux CI covers
the complete suite on the release head.
Local Windows uses Python 3.13.13, Node 26.13.0 and TypeScript 5.9.3 with the
checkout's unchanged locks; client CI also validates its declared Node 26.5.1.
The final PR records Linux server/security, client and Docker results.

Three Windows filesystem tests need privileged symlink creation and are excluded
locally; Linux CI covers them. Existing Vite chunk-size/Rollup annotation warnings
remain. Playback stayed muted: subjective listening, physical output-device
behavior and production network latency are outside this audit. Large client
audio footprints use a conservative capped-index fallback, then the same exact
admission rules; ordinary movement does not scan the full item roster.
