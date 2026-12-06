import { afterEach, expect, it, vi } from 'vitest';
import { connectEffectStages } from './effects';
import { disconnectSourceRenderer, setEnvironmentResolver, setRendererEnvironments, updateRendererEnvironments, type SourceRenderer } from './sourceRenderer';

vi.mock('./effects', () => ({
  connectEffectStages: vi.fn(() => ({ nodes: [], oscillators: [], delays: [] })),
  disconnectEffectRuntime: vi.fn(),
}));
vi.mock('./spatial', () => ({ disconnectSpatialPanner: vi.fn(), createSpatialPanner: vi.fn() }));
afterEach(() => { vi.useRealTimers(); vi.clearAllMocks(); });

it('deduplicates the same environment and releases old branches and timers', () => {
  vi.useFakeTimers();
  const context = { currentTime: 0, createGain: () => node() };
  const node = () => ({
    context, connect: vi.fn(), disconnect: vi.fn(),
    gain: { value: 1, setTargetAtTime: vi.fn(), cancelScheduledValues: vi.fn() },
  });
  const renderer = { gain: node(), occlusionFilter: node(), panner: node() } as unknown as SourceRenderer;
  const environment = { id: 'platform:one', effects: [{ effect: 'echo' as const, value: 30, amount: 100, bypass: false }] };
  setRendererEnvironments(renderer, { source: environment, listener: environment });
  expect(vi.mocked(connectEffectStages).mock.calls[0][3]).toEqual(environment.effects);
  expect(vi.mocked(connectEffectStages).mock.calls[1][3]).toEqual([]);
  // The source environment ends before attenuation, while the listener stage
  // follows transmission and ends at the panner.
  expect(vi.mocked(connectEffectStages).mock.calls[0][2].connect).toHaveBeenCalledWith(renderer.gain);
  expect(vi.mocked(connectEffectStages).mock.calls[1][2].connect).toHaveBeenCalledWith(renderer.panner);
  setRendererEnvironments(renderer, { source: environment, listener: environment });
  expect(connectEffectStages).toHaveBeenCalledTimes(2);
  setRendererEnvironments(renderer, {});
  expect(vi.getTimerCount()).toBe(2);
  disconnectSourceRenderer(renderer);
  expect(vi.getTimerCount()).toBe(0);
});

it('isolates resolvers by context and composes different source and listener effects', () => {
  const context = { currentTime: 0, createGain: () => node() };
  const node = () => ({
    context, connect: vi.fn(), disconnect: vi.fn(),
    gain: { value: 1, setTargetAtTime: vi.fn(), cancelScheduledValues: vi.fn() },
  });
  const renderer = { gain: node(), occlusionFilter: node(), panner: node() } as unknown as SourceRenderer;
  const effects = [{ effect: 'echo' as const, value: 30, amount: 100, bypass: false }];
  setEnvironmentResolver({} as AudioContext, () => { throw new Error('wrong context'); });
  setEnvironmentResolver(context as unknown as AudioContext, () => ({
    source: { id: 'one', effects }, listener: { id: 'two', effects },
  }));
  updateRendererEnvironments(renderer, { x: 0, y: 0, z: 0 }, { x: 1, y: 0, z: 0 });
  expect(vi.mocked(connectEffectStages).mock.calls.map(call => call[3])).toEqual([effects, effects]);
  disconnectSourceRenderer(renderer);
});

it('crossfades the first dry-to-environment boundary instead of replacing an active dry connection', () => {
  vi.useFakeTimers();
  const context = { currentTime: 0, createGain: () => node() };
  const node = () => ({
    context, connect: vi.fn(), disconnect: vi.fn(),
    gain: { value: 1, setTargetAtTime: vi.fn(), cancelScheduledValues: vi.fn() },
  });
  const renderer = { gain: node(), occlusionFilter: node(), panner: node() } as unknown as SourceRenderer;
  setRendererEnvironments(renderer, {});
  expect(vi.getTimerCount()).toBe(0);
  setRendererEnvironments(renderer, { source: {
    id: 'hall', effects: [{ effect: 'echo', value: 30, amount: 100, bypass: false }],
  } });
  expect(vi.getTimerCount()).toBe(2);
  vi.advanceTimersByTime(400);
  expect(vi.getTimerCount()).toBe(0);
  disconnectSourceRenderer(renderer);
});
