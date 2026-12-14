import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChannelRoutes as ChannelRoutesMessage } from '../network/domains/audio';
import type { WorldItem } from '../state/gameState';
import type { SpatialPeerRuntime } from './audioEngine';

const rendered = vi.hoisted(() => ({
  calls: [] as Array<{ id: string; gain: number | null; lowpassHz: number }>,
  released: [] as string[],
  identities: new Map<string, Record<string, unknown>>(),
  effects: new Map<string, unknown[]>(),
  media: [] as Array<{ url: string; options: Record<string, unknown>; play: ReturnType<typeof vi.fn>; dispose: ReturnType<typeof vi.fn> }>,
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
vi.mock('./mediaAdapter', () => ({
  createMediaAdapter: (_context: unknown, url: string, options: Record<string, unknown>) => {
    const adapter = {
      url, options, element: { addEventListener: vi.fn(), duration: NaN, currentTime: 0 },
      source: { id: `media:${url}`, connect: vi.fn(), disconnect: vi.fn() },
      play: vi.fn(async () => {}), dispose: vi.fn(),
    };
    rendered.media.push(adapter);
    return adapter;
  },
}));

const { ChannelRoutes } = await import('./channelRoutes');

const context = { createGain: () => ({ kind: 'effect-input' }) } as unknown as AudioContext;
const listener = { x: 10, y: 10, z: 0 };
const reverb = { effect: 'reverb', value: 50, amount: 40, bypass: false };
const mediaOutput = { id: 'items-layer' } as unknown as AudioNode;

function talker(id = 'talker'): SpatialPeerRuntime {
  return {
    id, nickname: id, x: 0, y: 0, z: 0,
    sourceNode: { connect: vi.fn(), disconnect: vi.fn() } as unknown as MediaStreamAudioSourceNode,
    preferenceGain: { id: `${id}-preference` } as unknown as GainNode,
  };
}

function item(id: string, params: Record<string, unknown> = {}, extra: Partial<WorldItem> = {}): WorldItem {
  return { id, x: 10, y: 10, z: 0, params: { emitVolume: 100, ...params }, ...extra } as unknown as WorldItem;
}

function runtime(items: WorldItem[], wallGain = 1) {
  return new ChannelRoutes({
    item: id => items.find(entry => entry.id === id),
    spatialConfig: () => ({ range: 15, directional: false, facingDeg: 0 }),
    acousticMix: () => ({ gain: wallGain, lowpassHz: 2_000 }),
    mediaOutput: () => mediaOutput,
    mediaUrl: url => url,
  });
}

function routes(outputs: Partial<ChannelRoutesMessage['outputs'][number]>[], inputs: Partial<ChannelRoutesMessage['inputs'][number]>[]): ChannelRoutesMessage {
  return {
    type: 'channel_routes',
    outputs: outputs.map(output => ({ channelId: 'lobby', gain: 1, ...output })),
    inputs: inputs.map(input => ({ channelId: 'lobby', id: 'mic:m', kind: 'voice', gain: 1, ...input })) as ChannelRoutesMessage['inputs'],
  };
}

const last = (id: string) => rendered.calls.filter(call => call.id.startsWith(id)).at(-1);
const voice = (talkerId = 'talker', gain = 1) => ({ id: 'mic:m', kind: 'voice' as const, talkerId, gain });
const atSpeaker = { sourceId: 'item:speaker:emit' };

beforeEach(() => {
  rendered.calls.length = 0; rendered.released.length = 0; rendered.identities.clear(); rendered.effects.clear(); rendered.media.length = 0;
});

describe('channel routes', () => {
  it('applies the lowest receiver local gain and restores it when routes clear', () => {
    const routing = runtime([]);
    routing.setRoutes(routes([{ sourceId: 'item:radio:emit', localGain: 0.2 }, { sourceId: 'item:radio:emit', localGain: 0.5 }], []));
    expect(routing.localGain('item:radio:emit')).toBe(0.2);
    expect(routing.localGain('item:other:emit')).toBe(1);
    routing.setRoutes(routes([{ sourceId: 'item:radio:emit', localGain: 0 }], []));
    expect(routing.localGain('item:radio:emit')).toBe(0);
    routing.clear();
    expect(routing.localGain('item:radio:emit')).toBe(1);
  });
  it('plays a talker from a receiver at the pickup gain, the channel volume, the receiver volume and its walls', () => {
    const routing = runtime([item('speaker', { emitVolume: 100 })], 0.5);
    routing.setRoutes(routes([{ ...atSpeaker, gain: 0.5 }], [voice('talker', 0.8)]));

    routing.update(context, [talker()], listener);

    // Right at the receiver, so distance doesn't reduce it: pickup, channel volume and walls.
    expect(last('channel:mic:m|talker')).toEqual(expect.objectContaining({ gain: 0.2, lowpassHz: 2_000 }));
  });

  it('runs a receiver route through the receiver\'s emitted-sound effects, in its environment', () => {
    const routing = runtime([item('speaker', { emitEffects: [reverb] })]);
    routing.setRoutes(routes([atSpeaker], [voice()]));

    routing.update(context, [talker()], listener);

    const [id] = [...rendered.identities.keys()];
    expect(rendered.effects.get(id)).toEqual([reverb]);
    expect(rendered.identities.get(id)).toMatchObject({ acousticAnchorId: 'item:speaker:emit' });
  });

  it('plays a region output evenly, in the listener\'s region environment', () => {
    const routing = runtime([]);
    routing.setRoutes(routes([{ gain: 1 }], [voice('talker', 0.33)]));

    routing.update(context, [talker()], listener);

    const [id] = [...rendered.identities.keys()];
    expect(last(id)).toEqual({ id, gain: 0.33, lowpassHz: 20_000 });
    expect(rendered.identities.get(id)).toMatchObject({ environmentMode: 'listener' });
  });

  it('plays a region output scoped to one input only for that input', () => {
    const routing = runtime([]);
    routing.setRoutes(routes([{ inputId: 'mic:other' }], [voice()]));

    routing.update(context, [talker()], listener);

    expect(routing.size).toBe(0);
  });

  it('plays your own route from your published voice, tapping it only when routed', () => {
    const routing = runtime([item('speaker')]);
    const published = { connect: vi.fn(), disconnect: vi.fn() } as unknown as AudioNode;
    const output = { id: 'voice-output' } as unknown as AudioNode;
    const self = { id: 'me', voice: vi.fn(() => ({ source: published, output })) };

    routing.setRoutes(routes([atSpeaker], [voice('someone-else')]));
    routing.update(context, [], listener, self);
    expect(self.voice).not.toHaveBeenCalled();

    routing.setRoutes(routes([atSpeaker], [voice('me', 0.8)]));
    routing.update(context, [], listener, self);
    expect(published.connect).toHaveBeenCalledWith({ kind: 'effect-input' });
    const [id] = [...rendered.identities.keys()];
    expect(rendered.identities.get(id)).toMatchObject({ ownerId: 'me', destination: output });
  });

  it('shares one media element per transmitter selection across every receiver, at its ducked gain', () => {
    const station = item('station', { channelSend: 'lobby', channelLocal: false }, {
      soundPlayback: { kind: 'stream', url: 'https://radio.test/live', elapsedMs: 0, gain: 0.5 },
    } as Partial<WorldItem>);
    const routing = runtime([station, item('speaker'), item('other')]);
    routing.setRoutes(routes(
      [atSpeaker, { sourceId: 'item:other:emit' }],
      [{ id: 'item:station', kind: 'media', itemId: 'station', gain: 0.25 }],
    ));

    routing.update(context, [], listener);
    routing.update(context, [], listener);

    // One element, kept across frames, for both receivers.
    expect(rendered.media).toHaveLength(1);
    expect(rendered.media[0].play).toHaveBeenCalledOnce();
    expect(routing.size).toBe(2);
    // Ducked to a quarter, at the station's own half volume.
    expect(last('channel:item:station||lobby|item:speaker:emit')?.gain).toBeCloseTo(0.125);

    routing.setRoutes(routes([], []));
    routing.update(context, [], listener);
    expect(rendered.media[0].dispose).toHaveBeenCalledOnce();
  });

  it('waits for the talker stream and releases routes the grid withdraws', () => {
    const routing = runtime([]);
    routing.setRoutes(routes([{}], [voice()]));

    routing.update(context, [{ ...talker(), sourceNode: undefined }], listener);
    expect(routing.size).toBe(0);

    routing.update(context, [talker()], listener);
    expect(routing.size).toBe(1);
    expect(routing.talkers()).toEqual(new Set(['talker']));

    routing.setRoutes(routes([], []));
    routing.update(context, [talker()], listener);
    expect(routing.size).toBe(0);
    expect(rendered.released).toHaveLength(1);
  });

  it('plays a channel sound from each output that hears it', () => {
    const routing = runtime([item('speaker', { emitVolume: 100 })]);
    routing.setRoutes(routes([atSpeaker, { gain: 0.5 }, { inputId: 'sound:other' }], []));
    const play = vi.fn();

    routing.playSound({ type: 'channel_sound', channelId: 'lobby', inputId: 'sound:1', sound: '/sounds/chime.ogg', gain: 0.8 }, play);

    expect(play.mock.calls.map(([url, placement, gain]) => [url, placement?.sourceId ?? null, gain])).toEqual([
      ['/sounds/chime.ogg', 'item:speaker:emit', 0.8],
      ['/sounds/chime.ogg', null, 0.4],
    ]);
  });
});
