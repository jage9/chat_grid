import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorldItem } from '../state/gameState';
import type { SpatialPeerRuntime } from './audioEngine';

const rendered = vi.hoisted(() => ({
  calls: [] as Array<{ id: string; gain: number | null; lowpassHz: number }>,
  released: [] as string[],
  identities: new Map<string, Record<string, unknown>>(),
  effects: new Map<string, unknown[]>(),
}));

vi.mock('./sourceRenderer', () => ({
  createSourceRenderer: (_context: unknown, destination: unknown, _kind: unknown, identity: { id: string }) => {
    rendered.identities.set(identity.id, { ...identity, destination });
    return { gain: { id: identity.id, destination }, occlusionFilter: {}, panner: {} };
  },
  disconnectSourceRenderer: (renderer: { gain: { id: string } }) => { rendered.released.push(renderer.gain.id); },
  renderSource: (renderer: { gain: { id: string } }, _context: unknown, mix: { gain: number } | null, transmission: { gain: number; lowpassHz: number }) => {
    rendered.calls.push({ id: renderer.gain.id, gain: mix ? mix.gain * transmission.gain : null, lowpassHz: transmission.lowpassHz });
  },
}));
vi.mock('./sourceEffects', () => ({
  updateSourceEffects: (output: { gain: { id: string }; effectKey: string }, _context: unknown, stages: unknown[]) => {
    rendered.effects.set(output.gain.id, stages);
    output.effectKey = JSON.stringify(stages);
  },
  disconnectSourceEffects: vi.fn(),
}));

const { PaVoiceRoutes } = await import('./paVoiceRoutes');

const context = { createGain: () => ({ kind: 'effect-input' }) } as unknown as AudioContext;
const listener = { x: 10, y: 10, z: 0 };
const reverb = { effect: 'reverb', value: 50, amount: 40, bypass: false };

function talker(id = 'talker'): SpatialPeerRuntime {
  return {
    id, nickname: id, x: 0, y: 0, z: 0,
    sourceNode: { connect: vi.fn(), disconnect: vi.fn() } as unknown as MediaStreamAudioSourceNode,
    preferenceGain: { id: `${id}-preference` } as unknown as GainNode,
  };
}

function speaker(params: Record<string, unknown> = {}, playback: Partial<WorldItem['soundPlayback']> = { kind: 'pa', channelId: 'lobby' }): WorldItem {
  return { id: 'speaker', x: 10, y: 10, z: 0, params: { emitVolume: 100, ...params }, soundPlayback: { elapsedMs: 0, ...playback } } as unknown as WorldItem;
}

function runtime(item: WorldItem | undefined, wallGain = 1) {
  return new PaVoiceRoutes({
    item: id => (item?.id === id ? item : undefined),
    spatialConfig: () => ({ range: 15, directional: false, facingDeg: 0 }),
    acousticMix: () => ({ gain: wallGain, lowpassHz: 2_000 }),
  });
}

const last = (id: string) => rendered.calls.filter(call => call.id === id).at(-1);
const speakerRoute = (talkerId = 'talker', gain = 1) => ({ talkerId, sourceId: 'item:speaker:emit', gain });

beforeEach(() => {
  rendered.calls.length = 0; rendered.released.length = 0; rendered.identities.clear(); rendered.effects.clear();
});

describe('PA voice routes', () => {
  it('plays a talker from a speaker at the pickup gain, the speaker volume and its wall plan', () => {
    const full = runtime(speaker(), 0.5);
    full.update(context, [talker()], [speakerRoute('talker', 0.8)], listener);
    // Right at the speaker, so distance doesn't reduce it: pickup times walls.
    expect(last('pa:talker|item:speaker:emit')).toEqual({ id: 'pa:talker|item:speaker:emit', gain: 0.4, lowpassHz: 2_000 });

    const silent = runtime(speaker({ emitVolume: 0 }), 0.5);
    silent.update(context, [talker('quiet')], [speakerRoute('quiet', 0.8)], listener);
    expect(last('pa:quiet|item:speaker:emit')?.gain).toBe(0);
  });

  it('runs a speaker route through the speaker\'s emitted-sound effects, in its environment', () => {
    const routes = runtime(speaker({ emitEffects: [reverb] }));

    routes.update(context, [talker()], [speakerRoute()], listener);

    expect(rendered.effects.get('pa:talker|item:speaker:emit')).toEqual([reverb]);
    expect(rendered.identities.get('pa:talker|item:speaker:emit')).toMatchObject({ acousticAnchorId: 'item:speaker:emit' });
  });

  it('plays a region route evenly at the pickup gain, in the listener\'s region environment', () => {
    const routes = runtime(undefined);

    routes.update(context, [talker()], [{ talkerId: 'talker', sourceId: null, gain: 0.33 }], listener);

    expect(last('pa:talker|region')).toEqual({ id: 'pa:talker|region', gain: 0.33, lowpassHz: 20_000 });
    expect(rendered.identities.get('pa:talker|region')).toMatchObject({ environmentMode: 'listener' });
    expect(rendered.effects.get('pa:talker|region')).toEqual([]);
  });

  it('plays a talker\'s own route from their published voice, tapping it only when routed', () => {
    const routes = runtime(speaker());
    const published = { connect: vi.fn(), disconnect: vi.fn() } as unknown as AudioNode;
    const output = { id: 'voice-output' } as unknown as AudioNode;
    const voice = vi.fn(() => ({ source: published, output }));
    const self = { id: 'me', voice };

    routes.update(context, [], [speakerRoute('someone-else')], listener, self);
    expect(voice).not.toHaveBeenCalled();

    routes.update(context, [], [speakerRoute('me', 0.8)], listener, self);
    expect(published.connect).toHaveBeenCalledWith({ kind: 'effect-input' });
    expect(rendered.identities.get('pa:me|item:speaker:emit')).toMatchObject({ ownerId: 'me', destination: output });
    expect(last('pa:me|item:speaker:emit')?.gain).toBeCloseTo(0.8);
  });

  it('keeps voices on a speaker playing its channel\'s stream, at the grid\'s route gain', () => {
    // The grid already folds the channel volume into the route gain; the stream's own volume is not the voice's.
    const routes = runtime(speaker({}, { kind: 'stream', channelId: 'lobby', url: 'http://radio.test/live', gain: 0.25 }));

    routes.update(context, [talker()], [speakerRoute('talker', 0.5)], listener);

    expect(last('pa:talker|item:speaker:emit')?.gain).toBeCloseTo(0.5);
  });

  it('silences a speaker that stopped playing a PA channel', () => {
    const routes = runtime(speaker({}, { kind: 'recording', url: '/sounds/clock.ogg' }));

    routes.update(context, [talker()], [speakerRoute()], listener);

    expect(last('pa:talker|item:speaker:emit')?.gain).toBeNull();
  });

  it('waits for the talker stream and releases routes the grid withdraws', () => {
    const routes = runtime(undefined);
    const route = { talkerId: 'talker', sourceId: null, gain: 1 };

    routes.update(context, [{ ...talker(), sourceNode: undefined }], [route], listener);
    expect(routes.size).toBe(0);

    const peer = talker();
    routes.update(context, [peer], [route], listener);
    expect(routes.size).toBe(1);
    expect(peer.sourceNode!.connect).toHaveBeenCalledTimes(1);

    routes.update(context, [peer], [], listener);
    expect(routes.size).toBe(0);
    expect(rendered.released).toEqual(['pa:talker|region']);
  });

  it('feeds another talker\'s route into their own volume and mute', () => {
    const routes = runtime(undefined);
    const peer = talker();

    routes.update(context, [peer], [{ talkerId: 'talker', sourceId: null, gain: 1 }], listener);

    expect(rendered.identities.get('pa:talker|region')?.destination).toBe(peer.preferenceGain);
  });
});
