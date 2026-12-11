import { parseFieldInput, fieldRegistry, type FieldValue } from './fieldRegistry';
import { applyNumericPropertyKey, announcePropertyAdjustment, describePropertyHelp, type PropertyControlMetadata } from './propertyControls';
import type { MobileTextEntry } from './mobileController';
import { createOwnedInteraction } from './ownedInteraction';
import { createTextEditorSession, type TextEditorDependencies } from './textEditorSession';

type FieldEdit = {
  id: string; label: string; value: FieldValue; metadata: () => PropertyControlMetadata | undefined;
  revision?: string; active: () => boolean;
  submit: (value: FieldValue, revision?: string) => boolean;
  cancel: () => boolean | void;
  submitted: () => void;
  numericAuthority?: 'server';
  numericEntry?: 'stepped';
  trim?: boolean;
  replace?: boolean;
  inputMode?: MobileTextEntry['inputMode'];
  initialText?: string;
  announcement?: (value: string) => string;
  onAdjust?: (value: FieldValue) => void;
};

/** Own ordinary field entry and delegated return tokens without owning domain commits. */
export function createFieldEditorSession(deps: TextEditorDependencies & {
  status: (message: string) => void; cue: (ok: boolean) => void;
  enter: () => void;
}) {
  let edit: FieldEdit | null = null;
  const ownership = createOwnedInteraction();
  const textEditor = createTextEditorSession(deps);
  let submitted = false;
  let pendingField: { id: string; text: boolean; active: () => boolean } | null = null;
  function limit(): number {
    const metadata = edit?.metadata();
    if (metadata?.maxLength !== undefined) return metadata.maxLength;
    return metadata?.range ? 64 : 100;
  }
  function reset() { ownership.reset(); edit = null; submitted = false; pendingField = null; textEditor.reset(); }
  function reconcile(): boolean {
    if (!edit) return false;
    const current = edit;
    if (!current.active()) { reset(); return false; }
    if (!current.metadata()) { reset(); current.cancel(); deps.status('This property is no longer editable.'); deps.cue(false); return false; }
    return true;
  }
  function submit(raw: string): void {
    if (!edit) return;
    const current = edit;
    const result = parseFieldInput(current.label, current.trim === false ? raw : raw.trim(), current.metadata()!,
      { numericAuthority: current.numericAuthority, numericEntry: current.numericEntry });
    if (!result.ok) { deps.status(result.message); deps.cue(false); return; }
    if (!current.submit(result.value, current.revision)) return;
    pendingField = { id: current.id, text: true, active: current.active };
    submitted = true; deps.setReplace(false); current.submitted();
  }
  return {
    get field() { return pendingField?.id ?? edit?.id; },
    get revision() { return edit?.revision; },
    get submitted() { return submitted; },
    get generation() { return ownership.generation; },
    reset,
    reconcile,
    open(next: FieldEdit, announceOpening = deps.status): void {
      ownership.reset(); edit = next; submitted = false; pendingField = null;
      const value = next.initialText ?? String(next.value);
      textEditor.open({
        value, replace: next.replace ?? true, allowReplace: true, submit,
        presentation: () => {
          const range = edit?.metadata()?.range;
          return { label: next.label, maxLength: limit(),
            inputMode: next.inputMode ?? (range && range.min >= 0 && (range.step ?? 1) < 1 ? 'decimal' : 'text'), submitLabel: 'Save', inserts: edit?.metadata()?.inserts };
        },
        cancel: () => { deps.setReplace(false); if (next.cancel() !== false) deps.cue(false); },
      });
      deps.enter();
      announceOpening(next.announcement?.(value) ?? `Edit ${next.label}: ${value}`);
    },
    /** Retire callbacks when the owning editor or another delegated interaction replaces them. */
    delegate<Value>(request: { active: () => boolean; open: (select: (value: Value) => void, cancel: () => void) => void | (() => void);
      select: (value: Value) => void; cancel: () => void }): void {
      ownership.delegate(request);
    },
    submitChoice(request: { id: string; active: () => boolean; submit: () => boolean }): boolean {
      if (!request.active() || !request.submit()) return false;
      pendingField = { id: request.id, text: false, active: request.active };
      submitted = true; return true;
    },
    accepted(): void { submitted = false; pendingField = null; },
    confirm(value: FieldValue, announce = true): void {
      submitted = false; pendingField = null;
      if (announce) announcePropertyAdjustment({ updateStatus: deps.status, cue: deps.cue }, value);
      else deps.cue(true);
    },
    reject(message: string, revision?: string, currentValue?: FieldValue): boolean {
      const rejected = pendingField;
      if (!rejected || !rejected.active()) return false;
      pendingField = null; submitted = false;
      if (rejected.text && edit) {
        edit = { ...edit, revision, value: currentValue === undefined ? edit.value : currentValue };
        deps.enter();
      }
      deps.status(message);
      deps.cue(false); return true;
    },

    handle(code: string, key: string, ctrlKey = false, repeat = false): void {
      if (!reconcile()) return;
      const current = edit!;
      const metadata = current.metadata()!;
      if (fieldRegistry.resolve(metadata).editor === 'number') {
        // A number can't contain a space, so Space reads its help; text types it.
        if (code === 'Space' && !ctrlKey) { deps.status(describePropertyHelp(current.label, metadata, true)); return; }
        const adjusted = applyNumericPropertyKey(code, deps.state, metadata,
          { setReplaceTextOnNextType: deps.setReplace, updateStatus: deps.status, cue: deps.cue }, current.value);
        if (adjusted) { current.onAdjust?.(adjusted.value); return; }
      }
      textEditor.handle({ code, key, ctrlKey, repeat });
    },
    maxLength: limit,
    getTextEntry: textEditor.getTextEntry,
  };
}
