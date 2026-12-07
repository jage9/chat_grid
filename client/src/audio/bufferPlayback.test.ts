import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { startBufferPlayback } from './bufferPlayback';

beforeEach(() => vi.useFakeTimers());
afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); });

function setup(tail = .5) {
  const source = { buffer: null, loop: false, onended: null as (() => void) | null,
    connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn(() => source.onended?.()) };
  const context = { currentTime: 0, state: 'running', createBufferSource: () => source };
  const release = vi.fn();
  const controller = new AbortController();
  const duration = { value: tail };
  const playback = startBufferPlayback(context as unknown as AudioContext, {} as AudioBuffer, {} as AudioNode,
    { signal: controller.signal, release, tailSeconds: () => duration.value })!;
  return { source, context, release, controller, duration, playback };
}

it('separates natural input completion from the last delayed output', async () => {
  const a = setup();
  a.context.currentTime = .2;
  a.source.onended!();
  expect(await a.playback.sourceEnded).toBe(true);
  expect(a.source.disconnect).toHaveBeenCalledOnce();
  expect(a.release).not.toHaveBeenCalled();
  a.context.currentTime = .7;
  await vi.advanceTimersByTimeAsync(500);
  expect(a.release).not.toHaveBeenCalled();
  a.context.currentTime = .72;
  await vi.advanceTimersByTimeAsync(20);
  await a.playback.finished;
  expect(a.release).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});

it('uses rendered audio time and retains a tail while the context is suspended', async () => {
  const a = setup();
  a.context.currentTime = .2;
  a.source.onended!();
  a.context.state = 'suspended';
  await vi.advanceTimersByTimeAsync(2000);
  expect(a.release).not.toHaveBeenCalled();
  a.context.state = 'running'; a.context.currentTime = .72;
  await vi.advanceTimersByTimeAsync(600);
  await a.playback.finished;
  expect(a.release).toHaveBeenCalledOnce();
});

it('extends retirement when a distance-based effect delay grows', async () => {
  const a = setup();
  a.context.currentTime = .2; a.source.onended!();
  a.duration.value = 1.2; a.context.currentTime = .7;
  await vi.advanceTimersByTimeAsync(600);
  expect(a.release).not.toHaveBeenCalled();
  a.context.currentTime = 1.42;
  await vi.advanceTimersByTimeAsync(800);
  await a.playback.finished;
  expect(a.release).toHaveBeenCalledOnce();
});

it('cancels input immediately and reports cancellation instead of a natural end', async () => {
  const a = setup(5);
  a.playback.stop(); a.playback.stop();
  expect(await a.playback.sourceEnded).toBe(false);
  await a.playback.finished;
  expect(a.source.stop).toHaveBeenCalledOnce();
  expect(a.release).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});

it('aborts an already draining tail immediately without trying to stop its ended input', async () => {
  const a = setup(5);
  a.context.currentTime = .2; a.source.onended!();
  a.controller.abort();
  await a.playback.finished;
  expect(a.source.stop).not.toHaveBeenCalled();
  expect(a.release).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});

it('does not delay ordinary dry completion', async () => {
  const a = setup(0);
  a.source.onended!();
  expect(await a.playback.sourceEnded).toBe(true);
  await a.playback.finished;
  expect(a.release).toHaveBeenCalledOnce();
  expect(vi.getTimerCount()).toBe(0);
});
