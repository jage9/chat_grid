import { afterEach, describe, expect, it, vi } from 'vitest';
import { DecodedAssets } from './decodedAssets';

afterEach(() => vi.unstubAllGlobals());

describe('decoded assets', () => {
  it('coalesces decoding while keeping playback instances independent of the asset', async () => {
    const buffer = {} as AudioBuffer;
    const decodeAudioData = vi.fn(async () => buffer);
    const context = { decodeAudioData } as unknown as AudioContext;
    const fetcher = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) }));
    vi.stubGlobal('fetch', fetcher);
    const assets = new DecodedAssets();
    const first = assets.get(context, '/sounds/test.ogg');
    expect(assets.get(context, '/sounds/test.ogg')).toBe(first);
    expect(await first).toBe(buffer);
    expect(await assets.get(context, '/sounds/test.ogg')).toBe(buffer);
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(decodeAudioData).toHaveBeenCalledTimes(1);
  });

  it('releases failed loads for a later retry', async () => {
    const buffer = {} as AudioBuffer;
    const context = { decodeAudioData: vi.fn(async () => buffer) } as unknown as AudioContext;
    const fetcher = vi.fn()
      .mockResolvedValueOnce({ ok: false, status: 404 })
      .mockResolvedValueOnce({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) });
    vi.stubGlobal('fetch', fetcher);
    const assets = new DecodedAssets();
    await expect(assets.get(context, '/missing')).rejects.toThrow('(404)');
    expect(await assets.get(context, '/missing')).toBe(buffer);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});
