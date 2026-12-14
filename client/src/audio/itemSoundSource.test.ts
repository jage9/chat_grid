import { describe, expect, it } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { resolveItemEmitSound, resolveTransmittedSound } from './itemSoundSource';

function item(params: Record<string, unknown>): WorldItem {
  return { id: 'radio', params, soundPlayback: { kind: 'stream', url: 'https://radio.test/live', elapsedMs: 0 } } as unknown as WorldItem;
}

describe('item sound source', () => {
  it('stops playing a transmitter where it stands only when local playback is off', () => {
    expect(resolveItemEmitSound(item({ channelSend: 'lobby', channelLocal: true }))).toBe('https://radio.test/live');
    expect(resolveItemEmitSound(item({ channelSend: 'lobby', channelLocal: false }))).toBe('');
    // Local playback only matters while it sends somewhere.
    expect(resolveItemEmitSound(item({ channelSend: '', channelLocal: false }))).toBe('https://radio.test/live');
  });

  it('still transmits what it plays when it is silent where it stands', () => {
    expect(resolveTransmittedSound(item({ channelSend: 'lobby', channelLocal: false }))).toBe('https://radio.test/live');
  });
});
