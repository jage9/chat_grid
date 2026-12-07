import { parseFieldInput, fieldRegistry, type FieldValue } from './fieldRegistry';
import { applyNumericPropertyKey, announcePropertyAdjustment, type PropertyControlMetadata } from './propertyControls';
import type { MobileTextEntry } from './mobileController';
import { createOwnedInteraction } from './ownedInteraction';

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
  onAdjust?: (value: FieldValue) => void;
};

/** Own ordinary field entry and delegated return tokens without owning domain commits. */
export function createFieldEditorSession(deps: {
  state: { nicknameInput: string; cursorPos: number };
  status: (message: string) => void; cue: (ok: boolean) => void;
  setReplace: (value: boolean) => void;
  text: (code: string, key: string, maxLength: number, ctrlKey?: boolean, replace?: boolean) => void;
  enter: () => void;
}) {
  let edit: FieldEdit | null = null;
  const ownership = createOwnedInteraction();
  let submitted = false;
  let pendingField: { id: string; revision?: string; draft: string; text: boolean; active: () => boolean } | null = null;
  function limit(): number {
    const metadata = edit?.metadata();
    if (metadata?.maxLength !== undefined) return metadata.maxLength;
    return metadata?.range ? 64 : 100;
  }
  function reset() { ownership.reset(); edit = null; submitted = false; pendingField = null; deps.setReplace(false); }
  function reconcile(): boolean {
    if (!edit) return false;
    const current = edit;
    if (!current.active()) { reset(); return false; }
    if (!current.metadata()) { reset(); current.cancel(); deps.status('This property is no longer editable.'); deps.cue(false); return false; }
    return true;
  }
  return {
    get field() { return pendingField?.id ?? edit?.id; },
    get revision() { return edit?.revision; },
    get submitted() { return submitted; },
    get generation() { return ownership.generation; },
    reset,
    reconcile,
    open(next: FieldEdit): void {
      ownership.reset(); edit = next; submitted = false; pendingField = null;
      deps.state.nicknameInput = String(next.value); deps.state.cursorPos = deps.state.nicknameInput.length;
      deps.setReplace(next.replace ?? true); deps.enter(); deps.status(`Edit ${next.label}: ${deps.state.nicknameInput}`);
    },
    /** Retire callbacks when the owning editor or another delegated interaction replaces them. */
    delegate<Value>(request: { active: () => boolean; open: (select: (value: Value) => void, cancel: () => void) => void | (() => void);
      select: (value: Value) => void; cancel: () => void }): void {
      ownership.delegate(request);
    },
    submitChoice(request: { id: string; value: FieldValue; revision?: string; active: () => boolean; submit: () => boolean }): boolean {
      if (!request.active() || !request.submit()) return false;
      pendingField = { id: request.id, revision: request.revision, draft: String(request.value), text: false, active: request.active };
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
      const changed = revision !== rejected.revision;
      pendingField = null; submitted = false;
      if (rejected.text && edit) { edit = { ...edit, revision }; deps.enter(); }
      deps.status(changed ? `${message} Current value: ${currentValue ?? ''}. Your draft: ${rejected.draft}.` : message);
      deps.cue(false); return true;
    },

    handle(code: string, key: string, ctrlKey = false): void {
      if (!reconcile()) return;
      const current = edit!;
      const metadata = current.metadata()!;
      if (code === 'Escape') { deps.setReplace(false); if (current.cancel() !== false) deps.cue(false); return; }
      if (fieldRegistry.resolve(metadata).editor === 'number') {
        const adjusted = applyNumericPropertyKey(code, deps.state, metadata,
          { setReplaceTextOnNextType: deps.setReplace, updateStatus: deps.status, cue: deps.cue }, current.value);
        if (adjusted) { current.onAdjust?.(adjusted.value); return; }
      }
      if (code === 'Enter') {
        const result = parseFieldInput(current.label, current.trim === false ? deps.state.nicknameInput : deps.state.nicknameInput.trim(), metadata,
          { numericAuthority: current.numericAuthority, numericEntry: current.numericEntry });
        if (!result.ok) { deps.status(result.message); deps.cue(false); return; }
        if (!current.submit(result.value, current.revision)) return;
        pendingField = { id: current.id, revision: current.revision, draft: deps.state.nicknameInput, text: true, active: current.active };
        submitted = true; deps.setReplace(false); current.submitted(); return;
      }
      deps.text(code, key, limit(), ctrlKey, true);
    },
    maxLength: limit,
    getTextEntry(): MobileTextEntry | null {
      if (!edit) return null;
      const range = edit.metadata()?.range;
      return { label: edit.label, value: deps.state.nicknameInput, maxLength: limit(),
        inputMode: edit.inputMode ?? (range && range.min >= 0 && (range.step ?? 1) < 1 ? 'decimal' : 'text'), submitLabel: 'Save' };
    },
  };
}
