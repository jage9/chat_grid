import { afterEach, expect, it, vi } from 'vitest';
import { createMediaAdapter } from './mediaAdapter';
import { acquireStreamMedia } from './streamMedia';
import { createSourceRenderer, ownSourceRenderer } from './sourceRenderer';
import { sourceRegistry } from './sourceRegistry';

afterEach(() => vi.unstubAllGlobals());

it('shares a station connection across local and channel leases until its final listener leaves', async () => {
  const elements: Array<{ src: string; pause: ReturnType<typeof vi.fn>; play: ReturnType<typeof vi.fn> }> = [];
  vi.stubGlobal('Audio', class {
    constructor() {
      const element = { src: '', pause: vi.fn(), play: vi.fn(async () => {}) };
      elements.push(element);
      return element;
    }
  });
  const sources: Array<{ disconnect: ReturnType<typeof vi.fn> }> = [];
  const context = { createMediaElementSource: () => {
    const source = { disconnect: vi.fn() };
    sources.push(source);
    return source;
  } } as unknown as AudioContext;
  const local = acquireStreamMedia(context, 'https://audio.test/live');
  const channel = acquireStreamMedia(context, 'https://audio.test/live');
  const otherTransmitter = acquireStreamMedia(context, 'https://audio.test/live');
  expect(elements).toHaveLength(1);
  expect(channel.source).toBe(local.source);
  expect(otherTransmitter.source).toBe(local.source);
  await local.play();
  local.dispose();
  local.dispose();
  expect(elements[0].pause).not.toHaveBeenCalled();
  await channel.play();
  channel.dispose();
  expect(sources[0].disconnect).not.toHaveBeenCalled();
  otherTransmitter.dispose();
  expect(elements[0].pause).toHaveBeenCalledOnce();
  expect(sources[0].disconnect).toHaveBeenCalledOnce();
  expect(elements[0].src).toBe('');
  await expect(local.play()).rejects.toThrow('disposed');
});

it('initializes CORS before assigning a stream, and releases adapter plus renderer exactly once', async () => {
  const order: string[] = [];
  const element = { crossOrigin: '', pause: vi.fn(), play: vi.fn(async () => {}), currentTime: 0,
    set src(_value: string) { order.push(this.crossOrigin); },
  };
  vi.stubGlobal('Audio', class { constructor() { return element; } });
  const param = () => ({ value: 0, setTargetAtTime: vi.fn(), setValueAtTime: vi.fn() });
  const node = () => ({ get context() { return context; }, connect: vi.fn((target: unknown) => target), disconnect: vi.fn() });
  const media = node();
  const context = { currentTime: 0, createMediaElementSource: () => media,
    createGain: () => ({ ...node(), gain: param() }),
    createBiquadFilter: () => ({ ...node(), frequency: param() }),
    createPanner: () => ({ ...node(), positionX: param(), positionY: param(), positionZ: param() }),
  } as unknown as AudioContext;
  const adapter = createMediaAdapter(context, 'https://audio.test/live', { loop: false });
  const renderer = createSourceRenderer(context, node() as unknown as AudioNode, 'item', { id: 'source', ownerId: 'item', layer: 'item' });
  adapter.source.connect(renderer.gain);
  ownSourceRenderer(renderer, adapter.dispose);
  await adapter.play(); adapter.seek(5);
  expect(element.currentTime).toBe(5);
  expect(order[0]).toBe('anonymous');
  sourceRegistry(context).releaseOwner('item');
  sourceRegistry(context).releaseOwner('item');
  expect(element.pause).toHaveBeenCalledOnce();
  expect(media.disconnect).toHaveBeenCalledOnce();
  expect(sourceRegistry(context).sources.size).toBe(0);
  await expect(adapter.play()).rejects.toThrow('disposed');
});

it('clears a media element if graph construction fails before ownership registration', () => {
  const element = { src: '', pause: vi.fn() };
  vi.stubGlobal('Audio', class { constructor() { return element; } });
  const context = { createMediaElementSource: () => { throw new Error('Unavailable'); } } as unknown as AudioContext;
  expect(() => createMediaAdapter(context, 'https://audio.test/live', { loop: false })).toThrow('Unavailable');
  expect(element.pause).toHaveBeenCalledOnce();
  expect(element.src).toBe('');
});

it('rolls back a failed renderer factory and a duplicate registration without releasing the existing source', () => {
  const nodes: Array<{ disconnect: ReturnType<typeof vi.fn> }> = [];
  const node = () => { const value = { get context() { return context; }, connect: vi.fn((target: unknown) => target), disconnect: vi.fn(), gain: { value: 0 }, frequency: { value: 0 }, positionX: { value: 0, setTargetAtTime: vi.fn() }, positionY: { value: 0, setTargetAtTime: vi.fn() }, positionZ: { value: 0, setTargetAtTime: vi.fn() } }; nodes.push(value); return value; };
  const context = { createGain: node, createBiquadFilter: node, createPanner: vi.fn(() => { throw new Error('Panner unavailable'); }) } as unknown as AudioContext;
  expect(() => createSourceRenderer(context, {} as AudioNode)).toThrow('Panner unavailable');
  expect(nodes).toHaveLength(2);
  expect(nodes.every(value => value.disconnect.mock.calls.length === 1)).toBe(true);
  const panner = () => ({ ...node(), setPosition: vi.fn() });
  vi.mocked(context.createPanner).mockImplementation(panner as unknown as () => PannerNode);
  const identity = { id: 'unique', ownerId: 'owner', layer: 'world' };
  const existing = createSourceRenderer(context, {} as AudioNode, undefined, identity);
  const start = nodes.length;
  expect(() => createSourceRenderer(context, {} as AudioNode, undefined, identity)).toThrow('Duplicate audio source');
  expect(nodes.slice(start).every(value => value.disconnect.mock.calls.length === 1)).toBe(true);
  expect(sourceRegistry(context).sources.size).toBe(1);
  expect(existing.gain.disconnect).not.toHaveBeenCalled();
  sourceRegistry(context).releaseOwner('owner');
});
