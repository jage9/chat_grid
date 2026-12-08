import { afterEach, describe, expect, it, vi } from 'vitest';
import { createPendingAnnouncement } from './pendingAnnouncement';

describe('pending announcement', () => {
  afterEach(() => vi.useRealTimers());

  function setup() {
    vi.useFakeTimers();
    const status = vi.fn();
    let pending = true;
    const announcement = createPendingAnnouncement(status);
    return { status, announcement, stillPending: () => pending, finish: () => { pending = false; } };
  }

  it('stays quiet when the request finishes within half a second', () => {
    const { status, announcement, stillPending, finish } = setup();
    announcement.start('Loading.', stillPending);
    vi.advanceTimersByTime(499);
    finish();
    vi.advanceTimersByTime(1000);
    expect(status).not.toHaveBeenCalled();
  });

  it('speaks once when the request is still pending after half a second', () => {
    const { status, announcement, stillPending } = setup();
    announcement.start('Loading.', stillPending);
    vi.advanceTimersByTime(499);
    expect(status).not.toHaveBeenCalled();
    vi.advanceTimersByTime(5000);
    expect(status.mock.calls).toEqual([['Loading.']]);
  });

  it('drops stale speech when cancelled or replaced', () => {
    const { status, announcement, stillPending } = setup();
    announcement.start('First.', stillPending);
    vi.advanceTimersByTime(300);
    announcement.start('Second.', stillPending);
    vi.advanceTimersByTime(300);
    expect(status).not.toHaveBeenCalled();
    vi.advanceTimersByTime(200);
    expect(status.mock.calls).toEqual([['Second.']]);
    announcement.start('Third.', stillPending);
    announcement.cancel();
    vi.advanceTimersByTime(1000);
    expect(status.mock.calls).toEqual([['Second.']]);
  });

  it('keeps long-task progress quiet until the delay, then throttles it', () => {
    const { status, announcement, stillPending } = setup();
    announcement.start('Uploading.', stillPending);
    announcement.progress('Uploaded 10 percent.');
    vi.advanceTimersByTime(500);
    announcement.progress('Uploaded 20 percent.');
    vi.advanceTimersByTime(1999);
    announcement.progress('Uploaded 30 percent.');
    vi.advanceTimersByTime(1);
    announcement.progress('Uploaded 40 percent.');
    announcement.cancel();
    vi.advanceTimersByTime(5000);
    announcement.progress('Uploaded 90 percent.');
    expect(status.mock.calls).toEqual([['Uploading.'], ['Uploaded 40 percent.']]);
  });
});
