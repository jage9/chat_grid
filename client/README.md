# chgrid client

## Run

```bash
cd client
npm install
npm run dev
```

Open `http://localhost:5173`.

## Browser tests

`npm run test:browser` starts a disposable grid and a Vite server on ports 8865 and 5273, then drives headless Chromium through the real client. Each run begins with an empty world and two admin accounts, `tester` and `helper`. Install the grid's dependencies and Chromium once:

```bash
# Linux
cd server && uv sync --no-dev && cd ../client
npx playwright install --with-deps chromium
npm run test:browser
```

```powershell
# Windows
cd server; uv sync --no-dev; cd ..\client
npx playwright install chromium
npm run test:browser
```

Set `CHGRID_E2E_PORT` if 8865 is taken. A failed run leaves a trace under `test-results/`; open it with `npx playwright show-trace <path>`.

What the suite checks:

- `audio-tails.spec.ts` runs every case on `/tests/audio-tails.html` in an `OfflineAudioContext`: delay, echo and reverb tails, cancellation, layer and disconnect cleanup, stereo position and overlapping playback. A failure names the case and prints its measured levels.
- `session.spec.ts` covers settings focus, one chat message for a held Enter, disconnect and reconnect, and touch controls that share commands and layer preferences with the keyboard.
- `editor.spec.ts` opens the start-square editor, lets a second admin change settings, and checks the stale save is refused, the retry is announced once, and a demotion closes the menu.
- `world.spec.ts` covers movement, item discovery, an emitting item through layer toggles and deletion, position after reconnect, and repeated movement, overlapping sounds and reconnects ending with no audio still playing.

Announcements are read from the `#status` live region and network traffic from the page's WebSocket. Playing audio is counted by wrapping `createBufferSource` and `HTMLMediaElement.play` from the test, so the app carries no test hooks. The suite does not cover voice, LiveKit, other browsers or a listening check, and it does not track server-side tasks or leases.
