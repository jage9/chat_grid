# Audio Architecture

The grid emits `world_sound` for confirmed walking, entering a travelator and boarding. Each event identifies the recording, position, gain and actor. The actor can hear a centered cue while other listeners hear the same event in space. Continuous travelator playback follows the grid's rider ID. Clients own decoding, device latency and spatial mixing.


## Audio Domains

- Voice: remote LiveKit audio tracks. Chat Grid supplies player positions and applies the positional mix.
- Media: radio station streams. HTTPS streams play directly when possible. HTTP
  streams and Dropbox media use the authenticated same-origin proxy to avoid
  mixed-content and download-page restrictions.
- Item: looping item emit sounds (`emitSound`).
- World: one-shot spatial world events from others (footsteps, teleports, structure contact, item use, and clock speech).
- UI: interface tones and status cues (not layer-controlled).

## Layer Toggles

Runtime toggles in normal mode:

- `1`: voice
- `2`: item
- `3`: media
- `4`: world

Persisted in local storage key `chatGridAudioLayers`.

## Layer Off Behavior

Layer off prefers unsubscribe/cleanup instead of only muting:

- Voice: remote peer audio graph is detached; resumes by reattaching stored remote streams.
- Media: `RadioStationRuntime.cleanupAll()` and no sync/update processing until re-enabled.
- Item: `ItemEmitRuntime.cleanupAll()` and no sync/update processing until re-enabled.
- World: world one-shots are not played while disabled.

## Item Sound Model

- `useSound`: one-shot played on successful `item_use` (`item_use_sound` packet).
- `emitSound`: continuous looping spatial source attached to an item runtime.

Current defaults:

- `radio_station`: `useSound=none`, `emitSound=none`
- `dice`: `useSound=sounds/roll.ogg`, `emitSound=none`
- `wheel`: `useSound=sounds/spin.ogg`, `emitSound=none`
- `clock`: `useSound=none`, `emitSound=sounds/clock.ogg`

`emitSound` uses a base gain multiplier of `0.3` before spatial attenuation.

## Spatialization

- Distance attenuation uses hearing radius from game state.
- Stereo panning follows horizontal offset.
- Mono output mode collapses pan to center.
- Voice and item sounds use straight-line distance in X, Y, and Z. Five squares overhead has the same distance gain as five squares horizontally. Platforms and gaps do not block sound. Directional emitters use the horizontal compass bearing for their cone.
- LiveKit subscribes to nearby voices across elevations. Closed elevator doors transmit 25 percent of sound with an 800 Hz low-pass cutoff. Opening and closing doors fade transmission. Passengers in the same cabin can hear each other while traveling.
- The grid sends `worldConfig.hearingRadius` at login, from `world.hearing_radius` in its config. The grid applies it to voice eligibility. The browser uses it for spatial fades and standard world sounds. Item-specific ranges still come from the item. Interpolation, final gain, HRTF and device selection run locally.
- Ambiance regions play at their authored elevation. Walls affect sound paths between points on their own elevation.
- The dedicated client elevator runtime loops `/sounds/elevator_inside.ogg` from a randomized offset. A passenger hears it in every car state; a nearby landing listener hears it through the opening/closing door transmission while the car is at that floor.
- An elevator's optional `emitSound` belongs to the multi-floor shaft and emits at its configured stops. A rider hears it through the door at the current landing.
- Door opening and closing play their spatial clips for landing listeners and riders. Entry/exit remains blocked for each clip's duration. `/sounds/elevator_up.ogg` or `/sounds/elevator_down.ogg` starts alongside the opening clip so the direction beep adds no delay.
- The direction chime plays directly in the cabin for passengers and in the landing zone for other listeners. The door clips use the landing zone and reach passengers as the door opens.
- On the same floor, the grid traces voice paths and the browser traces sampled world sound paths. Each traces a center-to-center ray through canonical wall edges and multiplies every crossed wall's `soundTransmission` into the existing distance gain.
- Solid walls use transmission `0`; curtains default to `0.5`. Multiple crossed walls multiply (for example, two curtains produce `0.25`).
- Wall gain applies to LiveKit voice, radios, item emitters, elevator landing audio, footsteps, teleports, clocks, piano notes, and positional item-use sounds. Active continuous and one-shot mixes update as the listener or wall layout changes.
- `WorldAudioRouter` is the single entry point for sampled world one-shots. It applies the world-layer toggle, acoustic-zone transmission, wall gain/filtering, range, distance, and pan for footsteps, teleports, structure contact, item-use sounds, and clock sequences.
- One-shot admission uses acoustic connectivity at the start of playback. A landing sample can begin at zero transmission and fade in as the door opens.
- One-shot packets carry the authoritative source acoustic-zone id. This keeps all floor sounds outside a closed or moving elevator cabin and fades them consistently with the door transition.
- A voice path with zero transmission is excluded. Partial barriers keep the subscription active. The grid supplies wall gain, cutoff and cabin transition timing. The browser interpolates those values and applies distance gain, panning, filtering and HRTF.
- A ray grazing the end of an isolated wall applies half the barrier strength. Crossing a continuous wall at a corner applies its full strength once. Two walls closing the same corner apply both transmissions. Open doors leave the corresponding edge clear.
- Wall impacts and passable-structure crossings emit their configured `contactSound`. The mover receives immediate local feedback; other users receive a server-validated positional world sound that follows normal distance, floor, layer, and wall-occlusion rules.

## Voice connectivity and forwarding

Use the server's `AcousticEvaluator.hearing_plan` for a world listener, including a listener without a player connection. Supply its position and acoustic zone, the source position and zone, and the hearing radius. The plan uses the world structure index, door openings and cabin state. Shared geometry fixtures also exercise the browser tracer used for non-voice sounds.

The grid sends each session its eligible sources and the listeners allowed to receive its microphone. The receiving browser disables automatic subscription. The publishing browser starts with an empty track allowlist and installs the grid's allowed listener identities in LiveKit. LiveKit enforces that list when forwarding media, including when a receiver requests a disallowed track. Changes take effect when publisher signaling reaches LiveKit. A modified publisher can change its own allowlist. Room-level subscribe grants and the RoomService operation to change current subscriptions do not supply a durable per-publisher access policy. [LiveKit subscription permission implementation](https://github.com/livekit/livekit/blob/v1.13.11/pkg/rtc/uptrackmanager.go) and [RoomService API](https://docs.livekit.io/reference/other/roomservice-api/#updatesubscriptions)

To verify forwarding independently of the web app, start a loopback LiveKit development server on port 7880 and run `uv run --python 3.13 --script deploy/tests/voice_forwarding_smoke.py`. The two participants use a temporary room and synthetic audio. The receiver keeps requesting the track through denial, grant, revocation and regrant.

## Stale Stream Mitigation

Radio stream startup appends a cache-busting query token on runtime creation to avoid stale buffered playback after reconnect/layer re-enable.
The media element sets anonymous CORS mode before assigning its stream URL so direct HTTPS playback initializes consistently across browsers.
If a browser leaves a stream-start request pending, the runtime resets that attempt after 15 seconds and resumes its bounded retry schedule.
Re-entering the audible range clears a retained source's retry cooldown and starts a fresh attempt.

## Shared source rendering and playback ownership

`sourceRenderer.ts` owns the common gain, transmission filter and panner graph.
`renderSource` applies transmission/filtering and gain smoothing after each
source's intentional distance/shape policy. `sourceEffects.ts` shares effect-chain
replacement and teardown. Voice, emitters, radio, ambiance, buffer playback,
instruments, elevator loops and positional oscillators use this infrastructure;
interface cues keep their lightweight nonspatial path. Existing acoustic callbacks
remain authoritative for this change; server projection migration is separate.

`mediaAdapter.ts` owns element creation, CORS-before-URL setup, play/pause, seek,
rate/pitch controls and idempotent disposal. Emitters, radio and ambiance retain
intentional scheduling/retry policies through this shared adapter. Equal-asset
ordinary emitters keep independent playheads; radios and ambiance retain their
existing compatible pools. URL equality alone does not imply compatible timing.
`DecodedAssets` shares pending/completed decode work, while independent buffer
instances share one construction/completion/stop path. Instrument envelopes and
polyphony remain in the synthesizer.

`SourceRegistry` separates spatial, owner, asset and timeline identities per
AudioContext; listener positions are independent of connection records.
`ownSourceRenderer` binds runtime/adapter cleanup to graph ownership: deleting an
owner stops playback, callbacks and synth tail timers, not just its graph.
Releasing one radio output retains its compatible timeline until its final user
releases it. Rate-limited diagnostics distinguish missing resources and temporary
playback failures. Regression tests cover overlapping completion, independent
versus shared timelines, adapter/graph release, synth timers and CORS setup.
