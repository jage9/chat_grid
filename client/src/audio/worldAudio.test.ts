import initialPlan from '../state/fixtures/transientAcoustics.json';
import { worldSoundSchema } from '../network/protocol';
import { describe, expect, it, vi } from 'vitest';
import type { AudioEngine } from './audioEngine';
import { WorldAudioRouter, type WorldSoundSource } from './worldAudio';

const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
const source = (id = 'one'): WorldSoundSource => ({ x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', playbackId: id,
  acousticAdmission: 'accepted', acousticPlan: { id: `sound:${id}`, x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 0, lowpassHz: 800, barriers: [] } });

type Playback = NonNullable<Awaited<ReturnType<AudioEngine['startOwnedSpatialSample']>>>;

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(done => { resolve = done; });
  return { promise, resolve };
}

function heldPlayback() {
  const sourceEnded = deferred<boolean>();
  const finished = deferred<void>();
  const playback: Playback = {
    sourceEnded: sourceEnded.promise, finished: finished.promise, stop: vi.fn(), updateSource: vi.fn(),
  };
  return { playback, sourceEnded, finished };
}

function setup(enabled = true) {
  const audio = {
    setSpatialTransmissionResolver: vi.fn(),
    startOwnedSpatialSample: vi.fn<AudioEngine['startOwnedSpatialSample']>(async () => ({
      sourceEnded: Promise.resolve(true), finished: Promise.resolve(), stop: vi.fn(), updateSource: vi.fn(),
    })),
  };
  const leases = { sendInterest: vi.fn(() => true), applyPlans: vi.fn() };
  const router = new WorldAudioRouter(audio as unknown as AudioEngine, () => listener, () => enabled, () => ({ gain: 0, lowpassHz: 800 }), leases);
  return { audio, leases, router };
}

describe('playback-owned world acoustic leases', () => {
  it('begins before decoding, advances words at source end, and retains gain-zero admission through overlapping tails', async () => {
    const { audio, leases, router } = setup();
    const first = heldPlayback(), second = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(first.playback).mockResolvedValueOnce(second.playback);
    const done = router.playSequence(['/one.ogg', '/two.ogg'], worldSoundSchema.parse(initialPlan));
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'begin');
    expect(leases.sendInterest.mock.invocationCallOrder[0]).toBeLessThan(audio.startOwnedSpatialSample.mock.invocationCallOrder[0]);
    expect(audio.startOwnedSpatialSample.mock.calls[0][1]).toEqual(expect.objectContaining({ acousticAnchorId: 'sound:one' }));
    expect(leases.applyPlans).toHaveBeenCalledWith(expect.objectContaining({ upserts: [expect.objectContaining({ gain: 0 })] }));

    await Promise.resolve();
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(1);
    first.sourceEnded.resolve(true);
    await Promise.resolve();
    expect(audio.startOwnedSpatialSample.mock.calls.map(([url]) => url)).toEqual(['/one.ogg', '/two.ogg']);

    second.sourceEnded.resolve(true);
    second.finished.resolve();
    await new Promise<void>(resolve => setTimeout(resolve, 0));
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'begin');
    first.finished.resolve();
    await done;
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  });

  it.each(['layer disabled', 'missing plan', 'empty URL'])('releases an issued event with %s immediately without decoding', async reason => {
    const { audio, leases, router } = setup(reason !== 'layer disabled');
    const event: WorldSoundSource = worldSoundSchema.parse(initialPlan);
    if (reason === 'missing plan') delete event.acousticPlan;
    await router.playSequence([reason === 'empty URL' ? '' : '/one.ogg'], event);
    router.cleanup();
    expect(audio.startOwnedSpatialSample).not.toHaveBeenCalled();
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'release');
  });

  it.each(['denied', undefined] as const)('never releases an unissued event (%s)', async acousticAdmission => {
    const { audio, leases, router } = setup();
    await router.playSequence(['/one.ogg'], { ...source(), acousticAdmission, acousticPlan: null });
    router.cleanup();
    expect(audio.startOwnedSpatialSample).not.toHaveBeenCalled();
    expect(leases.sendInterest).not.toHaveBeenCalled();
    expect(leases.applyPlans).not.toHaveBeenCalled();
  });

  it('releases failed decoding immediately and stops the remaining words', async () => {
    const { audio, leases, router } = setup();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(null);
    await router.playSequence(['/one.ogg', '/two.ogg'], source());
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest).toHaveBeenLastCalledWith('one', 'release');
  });

  it('does not advance the sequence when its current source is stopped', async () => {
    const { audio, leases, router } = setup();
    const sample = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(sample.playback);
    const done = router.playSequence(['/one.ogg', '/two.ogg'], source());
    sample.sourceEnded.resolve(false);
    sample.finished.resolve();
    await done;
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  });

  it('preserves item routing metadata while using authoritative plan coordinates', async () => {
    const { audio, router } = setup();
    await router.playSequence(['/item.ogg'], { ...source(), itemId: 'item-owner', x: 99, gain: 0.4, range: 6 });
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledWith('/item.ogg', expect.objectContaining({
      itemId: 'item-owner', x: 2, y: 0, z: 0, acousticAnchorId: 'sound:one',
    }), expect.any(Function), 0.4, 6, expect.any(AbortSignal));
    expect(audio.startOwnedSpatialSample.mock.calls[0][2]()).toEqual(listener);
  });

  it('cancels pending playback on layer or session cleanup and releases only once', async () => {
    const { audio, leases, router } = setup();
    const pending = deferred<Playback | null>();
    audio.startOwnedSpatialSample.mockReturnValueOnce(pending.promise);
    const done = router.playSequence(['/one.ogg', '/two.ogg'], source());
    const signal = audio.startOwnedSpatialSample.mock.calls[0][5];
    router.cleanup();
    expect(signal.aborted).toBe(true);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
    pending.resolve(null);
    await done;
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest).toHaveBeenCalledTimes(2);
  });

  it('removes every lease for a deleted item during playback or decoding while other sounds continue', async () => {
    const { audio, leases, router } = setup();
    const decoding = deferred<Playback | null>();
    const playing = heldPlayback(), sibling = heldPlayback(), ambient = heldPlayback();
    audio.startOwnedSpatialSample.mockReturnValueOnce(decoding.promise)
      .mockResolvedValueOnce(playing.playback).mockResolvedValueOnce(sibling.playback).mockResolvedValueOnce(ambient.playback);
    const pendingDone = router.playSequence(['/pending.ogg', '/next.ogg'], { ...source('pending'), itemId: 'clock' });
    const playingDone = router.playSequence(['/playing.ogg', '/next.ogg'], { ...source('playing'), itemId: 'clock' });
    const siblingDone = router.playSequence(['/sibling.ogg'], { ...source('sibling'), itemId: 'other-clock' });
    const ambientDone = router.playSequence(['/world.ogg'], source('world'));
    await Promise.resolve();

    router.cleanupItem('clock');
    router.cleanupItem('clock');
    expect(audio.startOwnedSpatialSample.mock.calls.map(call => call[5].aborted)).toEqual([true, true, false, false]);
    expect(leases.sendInterest.mock.calls.slice(4)).toEqual([['pending', 'release'], ['playing', 'release']]);
    expect(leases.applyPlans.mock.calls.slice(4).map(([p]) => p.removedIds)).toEqual([['sound:pending'], ['sound:playing']]);

    decoding.resolve(null);
    playing.sourceEnded.resolve(false);
    playing.finished.resolve();
    await Promise.all([pendingDone, playingDone]);
    expect(leases.sendInterest).toHaveBeenCalledTimes(6);
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(4);

    sibling.sourceEnded.resolve(true); sibling.finished.resolve();
    ambient.sourceEnded.resolve(true); ambient.finished.resolve();
    await Promise.all([siblingDone, ambientDone]);
    expect(leases.sendInterest).toHaveBeenCalledTimes(8);
    expect(leases.sendInterest).toHaveBeenCalledWith('sibling', 'release');
    expect(leases.sendInterest).toHaveBeenCalledWith('world', 'release');
  });

  it('removes a deleted item sequence after both inputs ended while their tails still overlap', async () => {
    const { audio, leases, router } = setup();
    const first = heldPlayback(), second = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(first.playback).mockResolvedValueOnce(second.playback);
    const done = router.playSequence(['/first.ogg', '/second.ogg'], { ...source(), itemId: 'clock' });
    await Promise.resolve();
    first.sourceEnded.resolve(true);
    await Promise.resolve();
    second.sourceEnded.resolve(true);
    await Promise.resolve();
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'begin');

    router.cleanupItem('clock');
    expect(audio.startOwnedSpatialSample.mock.calls.map(call => call[5].aborted)).toEqual([true, true]);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
    first.finished.resolve(); second.finished.resolve();
    await done;
    expect(leases.sendInterest).toHaveBeenCalledTimes(2);
    expect(leases.applyPlans).toHaveBeenCalledTimes(2);
  });

  it('cancels all overlapping tails once on cleanup and ignores duplicate playback', async () => {
    const { audio, leases, router } = setup();
    const first = heldPlayback(), second = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(first.playback).mockResolvedValueOnce(second.playback);
    const done = router.playSequence(['/one.ogg', '/two.ogg'], source());
    await Promise.resolve();
    first.sourceEnded.resolve(true);
    await Promise.resolve();
    second.sourceEnded.resolve(true);
    await router.playSequence(['/duplicate.ogg'], source());
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(2);
    expect(leases.sendInterest).toHaveBeenCalledExactlyOnceWith('one', 'begin');

    router.cleanup();
    router.cleanup();
    for (const call of audio.startOwnedSpatialSample.mock.calls) expect(call[5].aborted).toBe(true);
    first.finished.resolve();
    second.finished.resolve();
    await done;
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
    expect(leases.applyPlans).toHaveBeenCalledTimes(2);
  });

  it('keeps a replacement lease active when the previous controller finally settles', async () => {
    const { audio, leases, router } = setup();
    const previous = heldPlayback(), replacement = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(previous.playback).mockResolvedValueOnce(replacement.playback);
    const oldDone = router.playSequence(['/previous.ogg'], source());
    await Promise.resolve();
    previous.sourceEnded.resolve(true);
    await Promise.resolve();
    router.cleanup();

    const newDone = router.playSequence(['/replacement.ogg'], source());
    const replacementSignal = audio.startOwnedSpatialSample.mock.calls[1][5];
    previous.finished.resolve();
    await oldDone;
    expect(replacementSignal.aborted).toBe(false);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release'], ['one', 'begin']]);
    expect(leases.applyPlans).toHaveBeenCalledTimes(3);

    replacement.sourceEnded.resolve(true);
    replacement.finished.resolve();
    await newDone;
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release'], ['one', 'begin'], ['one', 'release']]);
    expect(leases.applyPlans).toHaveBeenCalledTimes(4);
  });

  it('removes the local plan without another RPC when the grid rejects an active claim', async () => {
    const { audio, leases, router } = setup();
    const sample = heldPlayback();
    audio.startOwnedSpatialSample.mockResolvedValueOnce(sample.playback);
    const done = router.playSequence(['/one.ogg', '/two.ogg'], source());
    await Promise.resolve();
    router.interestResult('one', false);
    expect(audio.startOwnedSpatialSample.mock.calls[0][5].aborted).toBe(true);
    sample.sourceEnded.resolve(false);
    sample.finished.resolve();
    await done;
    expect(audio.startOwnedSpatialSample).toHaveBeenCalledTimes(1);
    expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin']]);
    expect(leases.applyPlans).toHaveBeenCalledTimes(2);
    expect(leases.applyPlans).toHaveBeenLastCalledWith({ type: 'world_acoustics', reset: false, upserts: [], removedIds: ['sound:one'] });
  });
});
