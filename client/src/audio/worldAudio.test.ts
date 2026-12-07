import initialPlan from '../state/fixtures/transientAcoustics.json';
import { worldSoundSchema } from '../network/protocol';
import { describe, expect, it, vi } from 'vitest';
import { AudioEngine } from './audioEngine';
import { WorldAudioRouter, type WorldSoundSource } from './worldAudio';

const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
const source = (id = 'one'): WorldSoundSource => ({ x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', playbackId: id,
  acousticAdmission: 'accepted', acousticPlan: { id: `sound:${id}`, x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 0, lowpassHz: 800, barriers: [] } });

function setup(enabled = true) {
  const audio = { setSpatialTransmissionResolver: vi.fn(), playOwnedSpatialSample: vi.fn<AudioEngine['playOwnedSpatialSample']>(async () => true) };
  const leases = { sendInterest: vi.fn(() => true), applyPlans: vi.fn() };
  const router = new WorldAudioRouter(audio as unknown as AudioEngine, () => listener, () => enabled, () => ({ gain: 0, lowpassHz: 800 }), leases);
  return { audio, leases, router };
}

describe('playback-owned world acoustic leases', () => {
  it('begins before decoding and keeps a gain-zero source admitted until the complete sequence ends', async () => {
    const { audio, leases, router } = setup();
    let finish!: (value: boolean) => void;
    audio.playOwnedSpatialSample.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const done = router.playSequence(['/one.ogg', '/two.ogg'], worldSoundSchema.parse(initialPlan));
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'begin');
    expect(leases.sendInterest.mock.invocationCallOrder[0]).toBeLessThan(audio.playOwnedSpatialSample.mock.invocationCallOrder[0]);
    expect(audio.playOwnedSpatialSample.mock.calls[0][1]).toEqual(expect.objectContaining({ acousticAnchorId: 'sound:one' }));
    finish(true);
    await done;
    expect(audio.playOwnedSpatialSample).toHaveBeenCalledTimes(2);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  });

  it.each(['layer disabled', 'missing plan', 'empty URL'])('releases an issued event with %s immediately without decoding', async reason => {
    const { audio, leases, router } = setup(reason !== 'layer disabled');
    const event: WorldSoundSource = worldSoundSchema.parse(initialPlan);
    if (reason === 'missing plan') delete event.acousticPlan;
    await router.playSequence([reason === 'empty URL' ? '' : '/one.ogg'], event);
    router.cleanup();
    expect(audio.playOwnedSpatialSample).not.toHaveBeenCalled();
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'release');
  });

  it.each(['denied', undefined] as const)('never releases an unissued event (%s)', async acousticAdmission => {
    const { audio, leases, router } = setup();
    await router.playSequence(['/one.ogg'], { ...source(), acousticAdmission, acousticPlan: null });
    router.cleanup();
    expect(audio.playOwnedSpatialSample).not.toHaveBeenCalled();
    expect(leases.sendInterest).not.toHaveBeenCalled();
    expect(leases.applyPlans).not.toHaveBeenCalled();
  });

  it('releases failed decoding immediately and stops the remaining words', async () => {
    const { audio, leases, router } = setup();
    audio.playOwnedSpatialSample.mockResolvedValueOnce(false);
    await router.playSequence(['/one.ogg', '/two.ogg'], source());
    expect(audio.playOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest).toHaveBeenLastCalledWith('one', 'release');
  });

  it('preserves item routing metadata while using authoritative plan coordinates', async () => {
    const { audio, router } = setup();
    await router.playSequence(['/item.ogg'], { ...source(), itemId: 'item-owner', x: 99, gain: 0.4, range: 6 });
    expect(audio.playOwnedSpatialSample).toHaveBeenCalledWith('/item.ogg', expect.objectContaining({
      itemId: 'item-owner', x: 2, y: 0, z: 0, acousticAnchorId: 'sound:one',
    }), listener, 0.4, 6, expect.any(AbortSignal));
  });

  it('cancels pending playback on layer or session cleanup and releases only once', async () => {
    const { audio, leases, router } = setup();
    let finish!: (value: boolean) => void;
    audio.playOwnedSpatialSample.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const done = router.playSequence(['/one.ogg', '/two.ogg'], source());
    const signal = audio.playOwnedSpatialSample.mock.calls[0][5];
    router.cleanup();
    expect(signal.aborted).toBe(true);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
    finish(false);
    await done;
    expect(audio.playOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest).toHaveBeenCalledTimes(2);
  });

  it('cancels a started lease when the grid rejects a stalled claim', async () => {
    const { audio, leases, router } = setup();
    let finish!: (value: boolean) => void;
    audio.playOwnedSpatialSample.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
    const done = router.playSequence(['/one.ogg'], source());
    router.interestResult('one', false);
    expect(audio.playOwnedSpatialSample.mock.calls[0][5].aborted).toBe(true);
    finish(false);
    await done;
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin']]);
    expect(leases.applyPlans).toHaveBeenLastCalledWith({ type: 'world_acoustics', reset: false, upserts: [], removedIds: ['sound:one'] });
  });
});
