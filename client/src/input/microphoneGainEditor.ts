import type { ModeInput } from './commandTypes';
import { createFieldEditorSession } from './fieldEditorSession';
import { formatSteppedNumber } from './numeric';
import { announcePropertyValue, describePropertyHelp, type PropertyControlMetadata } from './propertyControls';
import type { TextEditorDependencies } from './textEditorSession';

/** Own gain-entry focus and the temporary loopback used to preview microphone gain. */
export function createMicrophoneGainEditor(deps: TextEditorDependencies & {
  metadata: PropertyControlMetadata;
  available: () => boolean;
  active: () => boolean;
  enter: () => void;
  leave: () => void;
  ensureCapture: () => Promise<boolean>;
  releaseUnusedCapture: () => void;
  getLoopback: () => boolean;
  setLoopback: (enabled: boolean) => void;
  getGain: () => number;
  setGain: (gain: number) => number;
  persistGain: (gain: number) => void;
  status: (message: string) => void;
  cue: (ok: boolean) => void;
  confirm: () => void;
}) {
  const field = createFieldEditorSession(deps);
  const step = deps.metadata.range?.step ?? 1;
  let generation = 0;
  let acquiring = false;
  let loopbackBefore: boolean | undefined;

  function reset(restoreLoopback = true): void {
    generation += 1;
    acquiring = false;
    if (loopbackBefore === undefined) return;
    const previous = loopbackBefore;
    loopbackBefore = undefined;
    field.reset();
    if (deps.active()) deps.leave();
    deps.setLoopback(restoreLoopback && previous);
    deps.releaseUnusedCapture();
  }

  return {
    reset,
    async open(): Promise<void> {
      if (acquiring || !deps.available()) return;
      const owner = ++generation;
      acquiring = true;
      const ready = await deps.ensureCapture();
      if (owner !== generation) {
        if (ready && !acquiring && loopbackBefore === undefined) deps.releaseUnusedCapture();
        return;
      }
      acquiring = false;
      if (!ready || !deps.available()) {
        if (ready) deps.releaseUnusedCapture();
        return;
      }
      loopbackBefore = deps.getLoopback();
      deps.setLoopback(true);
      const gain = deps.getGain();
      let applied = gain;
      field.open({
        id: 'microphoneGain', label: 'Microphone gain', value: gain, initialText: formatSteppedNumber(gain, step),
        metadata: () => deps.metadata, active: deps.active,
        announcement: value => `Microphone gain, ${value}`,
        onAdjust: value => { deps.setGain(Number(value)); },
        submit: value => { applied = deps.setGain(Number(value)); deps.persistGain(applied); return true; },
        submitted: () => {
          reset();
          announcePropertyValue(deps.status, applied, deps.metadata);
          deps.confirm();
        },
        cancel: () => { reset(); deps.status('Cancelled.'); },
      });
      deps.cue(true);
    },
    handle({ code, key, ctrlKey, repeat }: ModeInput): void {
      if (code === 'Space' && !ctrlKey) {
        deps.status(describePropertyHelp('Microphone gain', deps.metadata, true));
        return;
      }
      field.handle(code, key, ctrlKey, repeat);
    },
    getTextEntry: field.getTextEntry,
  };
}
