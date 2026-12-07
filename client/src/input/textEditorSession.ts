import type { ModeInput } from './commandTypes';
import { getEditSessionAction } from './editSession';
import type { MobileTextEntry } from './mobileController';
import type { TextDraft } from '../state/interfaceState';

type TextEdit = {
  value: string;
  replace?: boolean;
  allowReplace?: boolean;
  presentation: () => Omit<MobileTextEntry, 'value'>;
  submit: (value: string) => void;
  cancel: () => void;
};

export type TextEditorDependencies = {
  state: TextDraft;
  setReplace: (value: boolean) => void;
  text: (code: string, key: string, maxLength: number, ctrlKey?: boolean, replace?: boolean) => void;
};

/** Own the shared input buffer and mobile presentation for an active text editor. */
export function createTextEditorSession({ state, setReplace, text }: TextEditorDependencies) {
  let edit: TextEdit | null = null;
  return {
    reset(): void { edit = null; setReplace(false); },
    open(next: TextEdit): void {
      edit = next;
      state.nicknameInput = next.value;
      state.cursorPos = next.value.length;
      setReplace(next.replace ?? false);
    },
    handle({ code, key, ctrlKey, repeat }: Pick<ModeInput, 'code' | 'key' | 'ctrlKey' | 'repeat'>): void {
      if (!edit) return;
      const action = getEditSessionAction(code);
      if (action && repeat) return;
      if (action === 'submit') edit.submit(state.nicknameInput);
      else if (action === 'cancel') edit.cancel();
      else text(code, key, edit.presentation().maxLength, ctrlKey, edit.allowReplace ?? false);
    },
    getTextEntry(): MobileTextEntry | null {
      return edit ? { ...edit.presentation(), value: state.nicknameInput } : null;
    },
  };
}
