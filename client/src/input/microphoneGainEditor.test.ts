import { expect, it, vi } from 'vitest';
import { createMicrophoneGainEditor } from './microphoneGainEditor';

function setup(ensureCapture = async () => true) {
  const state = { nicknameInput: '', cursorPos: 0 };
  const status = vi.fn(), cue = vi.fn(), confirm = vi.fn(), persistGain = vi.fn(), releaseUnusedCapture = vi.fn();
  let gain = 1, active = false, loopback = false, available = true;
  const editor = createMicrophoneGainEditor({
    state, status, cue, confirm, persistGain, releaseUnusedCapture, ensureCapture,
    setReplace: vi.fn(), text: vi.fn(),
    active: () => active, available: () => available && !active,
    enter: () => { active = true; }, leave: () => { active = false; },
    getLoopback: () => loopback, setLoopback: enabled => { loopback = enabled; },
    getGain: () => gain, setGain: value => { gain = value; return gain; },
    metadata: { valueType: 'number', maxLength: 8, tooltip: 'Change microphone gain.', range: { min: 0.5, max: 4, step: 0.05 } },
  });
  const key = (code: string, repeat = false) => editor.handle({ code, key: code, ctrlKey: false, shiftKey: false, repeat });
  return { editor, key, status, cue, confirm, persistGain, releaseUnusedCapture, loopback: () => loopback, leave: () => { available = false; } };
}

it('announces microphone gain on focus and once per accepted adjustment', async () => {
  const h = setup();
  await h.editor.open();
  expect(h.status.mock.calls).toEqual([['Microphone gain, 1']]);
  expect(h.editor.getTextEntry()).toMatchObject({ value: '1', inputMode: 'decimal', maxLength: 8 });
  expect(h.loopback()).toBe(true);
  h.key('Space');
  expect(h.status.mock.lastCall![0]).toContain('Change microphone gain.');
  h.key('ArrowUp');
  expect(h.status.mock.lastCall).toEqual(['1.05']);
  expect(h.status.mock.calls.filter(([value]) => value === '1.05')).toHaveLength(1);
  h.key('Enter', true);
  expect(h.persistGain).not.toHaveBeenCalled();
  h.key('Enter');
  expect(h.persistGain).toHaveBeenCalledExactlyOnceWith(1.05);
  expect(h.confirm).toHaveBeenCalledOnce();
  expect(h.editor.getTextEntry()).toBeNull();
  expect(h.loopback()).toBe(false);
  expect(h.releaseUnusedCapture).toHaveBeenCalledOnce();
});

it('releases capture that finishes after its opening context changes', async () => {
  let complete!: (ready: boolean) => void;
  const completion = new Promise<boolean>(resolve => { complete = resolve; });
  const h = setup(() => completion);
  const opening = h.editor.open();
  h.leave();
  complete(true);
  await opening;
  expect(h.releaseUnusedCapture).toHaveBeenCalledOnce();
  expect(h.editor.getTextEntry()).toBeNull();
  expect(h.loopback()).toBe(false);
});
