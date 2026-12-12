import { expect, type Page } from '@playwright/test';
import { login, position, register, status, walkTo, watch, test } from './grid';
import { startReceiver, type Packet } from './voice';
import { adminRolesListSchema } from '../src/network/protocol';

// Needs a LiveKit server; see client/README.md. Skipped when none is configured.
test.skip(!process.env.LIVEKIT_URL, 'LIVEKIT_URL is not set');
test.setTimeout(120_000);

type Receiver = Awaited<ReturnType<typeof startReceiver>>;

/** Bytes of microphone audio the browser has handed to WebRTC. */
async function trackSentAudio(page: Page) {
  await page.addInitScript(() => {
    const connections: RTCPeerConnection[] = [];
    const Native = window.RTCPeerConnection;
    window.RTCPeerConnection = class extends Native {
      constructor(config?: RTCConfiguration) { super(config); connections.push(this); }
    };
    (window as unknown as { sentAudio(): Promise<number> }).sentAudio = async () => {
      let bytes = 0;
      for (const connection of connections) {
        (await connection.getStats()).forEach(report => {
          if (report.type === 'outbound-rtp' && report.kind === 'audio') bytes += report.bytesSent;
        });
      }
      return bytes;
    };
  });
  return () => page.evaluate(() => (window as unknown as { sentAudio(): Promise<number> }).sentAudio());
}

/** LiveKit forwards new audible frames from this publisher within the timeout. */
async function hears(receiver: Receiver, identity: string) {
  const before = (await receiver.frames(identity)).audible;
  await expect.poll(async () => (await receiver.frames(identity)).audible, { timeout: 10_000 }).toBeGreaterThan(before + 20);
}

/**
 * LiveKit delivers no frames at all, silent or audible, during a quiet window
 * while the receiver keeps requesting the track. The settle time lets
 * in-flight frames drain first. Returns the bytes the browser sent meanwhile.
 */
async function silent(receiver: Receiver, identity: string, sending: () => Promise<number>) {
  await new Promise(resolve => setTimeout(resolve, 1500));
  const frames = await receiver.frames(identity);
  const sent = await sending();
  await new Promise(resolve => setTimeout(resolve, 2000));
  expect(await receiver.frames(identity)).toEqual(frames);
  return (await sending()) - sent;
}

async function wall(receiver: Receiver, preset: string): Promise<string> {
  const result = await receiver.send({ type: 'structure_add_wall', preset, direction: 'west' }, 'structure_action_result');
  expect(result.ok, String(result.message)).toBe(true);
  return result.structureId as string;
}

async function removeWall(receiver: Receiver, id: string) {
  const current = await receiver.send({ type: 'builder_authoring', requestId: 'inspect', kind: 'wall', action: 'inspect', targetId: id }, 'builder_authoring_result');
  const result = await receiver.send({ type: 'structure_delete', structureId: id, expectedRevision: current.revision }, 'structure_action_result');
  expect(result.ok, String(result.message)).toBe(true);
}

async function setVoiceSend(receiver: Receiver, role: string, enabled: boolean) {
  const catalog = adminRolesListSchema.parse(await receiver.send({ type: 'admin_roles_list' }, 'admin_roles_list'));
  const offer = catalog.roles.find(entry => entry.name === role)?.editorActions.find(row => row.id === 'voice.send');
  if (offer?.executor.kind !== 'interaction') throw new Error(`No voice permission offer for ${role}.`);
  expect(offer.enabled).toBe(!enabled);
  const result = await receiver.send({ type: 'admin_interaction', requestId: `voice-permission-${enabled}`, action: offer.executor.action }, 'admin_action_result');
  expect(result.ok, String(result.message)).toBe(true);
}

test('mute discards delayed microphone audio even on a quick unmute', async ({ page }) => {
  const app = await watch(page);
  await page.addInitScript(() => {
    const delay = { effect: 'delay', value: 100, amount: 0, bypass: false };
    localStorage.setItem('chatGridVoiceEffects', JSON.stringify([delay, delay]));
  });
  const receiver = await startReceiver('helper');
  try {
    await register(page, 'delayedspeaker');
    const publisher = app.received('welcome').at(-1)!.id as string;
    await hears(receiver, publisher);

    for (const quickUnmute of [true, false]) {
      await page.keyboard.press('m');
      await expect(status(page)).toHaveText('Muted.');
      if (quickUnmute) {
        await page.keyboard.press('m');
        await expect(status(page)).toHaveText('Unmuted.');
      }
      // Allow in-flight frames to drain, then listen before fresh input can
      // traverse the two-second delay. Any tone here was queued before mute.
      await page.waitForTimeout(600);
      const before = await receiver.frames(publisher);
      await page.waitForTimeout(600);
      expect.soft((await receiver.frames(publisher)).audible, quickUnmute ? 'quick unmute' : 'held mute').toBe(before.audible);
      if (!quickUnmute) {
        await page.keyboard.press('m');
        await expect(status(page)).toHaveText('Unmuted.');
      }
      await hears(receiver, publisher);
    }
    expect(app.errors).toEqual([]);
  } finally {
    await receiver.stop();
  }
});

const latest = (packets: Packet[]) => packets.at(-1) as { allowedListenerIds: string[]; sources: { id: string; gain: number; lowpassHz: number }[] } | undefined;

test('a new voice starts and follows the speaker without animation frames', async ({ browser }) => {
  const listener = await browser.newPage();
  const speaker = await browser.newPage();
  const receiving = await watch(listener);
  const sending = await watch(speaker);
  await listener.addInitScript(() => {
    // Exclude the speaker's footsteps. Measure the fake microphone tone at the speakers.
    localStorage.setItem('chatGridAudioLayers', JSON.stringify({ world: false }));
    AudioNode.prototype.connect = new Proxy(AudioNode.prototype.connect, {
      apply(connect, node, args) {
        if (args[0] instanceof AudioDestinationNode && node instanceof GainNode) {
          const split = node.context.createChannelSplitter(2);
          node.connect(split);
          const channels = [0, 1].map(index => {
            const meter = node.context.createAnalyser();
            meter.smoothingTimeConstant = 0;
            split.connect(meter, index);
            const bins = new Float32Array(meter.frequencyBinCount);
            return () => {
              meter.getFloatFrequencyData(bins);
              return bins[Math.round(440 * meter.fftSize / node.context.sampleRate)];
            };
          });
          Object.assign(window, { tone: () => channels.map(read => read()) });
        }
        return Reflect.apply(connect, node, args);
      },
    });
  });
  await register(listener, 'stilllistener');
  await listener.evaluate(() => new Promise<void>(resolve => {
    requestAnimationFrame(() => resolve());
    window.requestAnimationFrame = () => 0;
  }));
  await register(speaker, 'walkingspeaker');
  await expect.poll(() => listener.evaluate(() => Array.from(document.querySelectorAll('audio'))
    .some(element => element.srcObject instanceof MediaStream)), { timeout: 10_000 }).toBe(true);
  const tone = () => listener.evaluate(() => (window as unknown as { tone(): number[] }).tone());
  await expect.poll(async () => Math.min(...await tone()), { timeout: 10_000 }).toBeGreaterThan(-40);
  const { x, y } = position(receiving);
  await walkTo(speaker, sending, { x: x + 3, y });
  const id = sending.received('welcome').at(-1)!.id;
  await expect.poll(() => receiving.received('update_position').filter(p => p.id === id).at(-1)?.x).toBe(x + 3);
  await expect.poll(async () => {
    const [left, right] = await tone();
    return right > -50 ? right - left : 0;
  }).toBeGreaterThan(6);
  expect(receiving.errors).toEqual([]);
  expect(sending.errors).toEqual([]);
});

test('grid range, walls, permissions and sessions decide what LiveKit forwards', async ({ browser }) => {
  const speaker = `speaker${Date.now() % 1_000_000}`;
  const page = await browser.newPage();
  const app = await watch(page);
  const sending = await trackSentAudio(page);
  // helper is an admin, so the receiver can also build walls and edit roles.
  const receiver = await startReceiver('helper');
  try {
    // New accounts start on the start square; stand well outside a 6-square range.
    await receiver.walk(12);
    await register(page, speaker);
    const publisher = app.received('welcome').at(-1)!.id as string;
    const x = (app.received('welcome').at(-1)!.player as { x: number }).x;

    // Initial denial: the browser publishes, LiveKit forwards nothing.
    await expect.poll(sending).toBeGreaterThan(0);
    expect(await silent(receiver, publisher, sending)).toBeGreaterThan(0);
    expect(await receiver.frames(publisher)).toEqual({ total: 0, audible: 0 });

    // Grant by walking into range.
    await receiver.walk(x + 3);
    await expect.poll(() => latest(app.received('voice_acoustics'))?.allowedListenerIds).toContain(receiver.id);
    await hears(receiver, publisher);

    // A partial wall keeps forwarding; the browser renders the barrier.
    let barrier = await wall(receiver, 'curtain');
    await expect.poll(() => {
      const source = latest(app.received('voice_acoustics'))?.sources.find(entry => entry.id === receiver.id);
      return source && [source.gain, source.lowpassHz];
    }).toEqual([0.5, 800]);
    await hears(receiver, publisher);
    await removeWall(receiver, barrier);

    // A blocking wall revokes; removing it regrants.
    barrier = await wall(receiver, 'brick');
    await expect.poll(() => latest(app.received('voice_acoustics'))?.allowedListenerIds).not.toContain(receiver.id);
    // The browser keeps publishing; only the grid's geometry stops forwarding.
    expect(await silent(receiver, publisher, sending)).toBeGreaterThan(0);
    await removeWall(receiver, barrier);
    await hears(receiver, publisher);

    // Walking out of range revokes; walking back regrants.
    await receiver.walk(x + 12);
    expect(await silent(receiver, publisher, sending)).toBeGreaterThan(0);
    await receiver.walk(x + 3);
    await hears(receiver, publisher);

    // Withdrawing the speaker's voice permission stops forwarding.
    await setVoiceSend(receiver, 'user', false);
    await expect(status(page)).toHaveText('Voice send permission revoked.');
    await silent(receiver, publisher, sending);
    await setVoiceSend(receiver, 'user', true);
    await expect(status(page)).toHaveText('Voice send permission granted.');
    await hears(receiver, publisher);

    // A second login replaces the session; only the new one is heard.
    const replacement = await browser.newPage();
    const replacementApp = await watch(replacement);
    await login(replacement, speaker, 'player-password');
    const replacing = replacementApp.received('welcome').at(-1)!.id as string;
    expect(replacing).not.toBe(publisher);
    await hears(receiver, replacing);
    await expect.poll(() => receiver.participants()).not.toContain(publisher);

    // Disconnecting leaves the room.
    await replacement.getByRole('button', { name: 'Disconnect' }).click();
    await expect.poll(() => receiver.participants()).not.toContain(replacing);
    expect(app.errors).toEqual([]);
    expect(replacementApp.errors).toEqual([]);
  } finally {
    await receiver.walk(receiver.x); // other specs expect helper where it started
    await receiver.stop();
  }
});

test('only the voice layer detaches and restores remote playback', async ({ browser }) => {
  const listener = await browser.newPage();
  const speaker = await browser.newPage();
  await register(listener, 'layerlistener');
  await register(speaker, 'layerspeaker');

  const voice = listener.locator('audio');
  await expect(voice).toHaveCount(1, { timeout: 10_000 });
  const original = await voice.elementHandle();
  const playingTrack = (element: HTMLAudioElement) =>
    !element.paused && element.srcObject instanceof MediaStream && element.srcObject.active;
  expect(await original.evaluate(playingTrack)).toBe(true);
  for (const [key, layer] of [['2', 'item'], ['3', 'media'], ['4', 'world']]) {
    await listener.keyboard.press(key);
    await expect(status(listener)).toHaveText(`${layer} layer off.`);
    expect(await original.evaluate(playingTrack)).toBe(true);
  }

  await listener.keyboard.press('1');
  await expect(voice).toHaveCount(0);
  await listener.keyboard.press('1');
  await expect(voice).toHaveCount(1);
  expect(await voice.evaluate(playingTrack)).toBe(true);
});
