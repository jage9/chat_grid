import type { GameMode } from '../state/interfaceState';
import { YES_NO_OPTIONS } from './yesNoMenu';
import { createMenuSession } from './menuSession';

export type ConfirmationRequest = {
  prompt: string;
  options?: readonly { id: string; label: string; tooltip?: string }[];
  onConfirm: () => void;
  onCancel: () => void;
};

type ConfirmationDeps = {
  state: { mode: GameMode };
  announceMenuEntry: (title: string, option: string) => void;
  updateStatus: (message: string) => void;
  blip: () => void;
  cancel: () => void;
};

/** Create the shared No/Yes confirmation flow used across features. */
export function createConfirmationController(deps: ConfirmationDeps) {
  const session = createMenuSession<ConfirmationRequest, { id: string; label: string; tooltip?: string }>({
    rows: request => request.options ?? YES_NO_OPTIONS, title: request => request.prompt,
    enter: () => { deps.state.mode = 'confirmYesNo'; },
    announce: deps.announceMenuEntry, status: deps.updateStatus, blip: deps.blip,
  });
  function open(next: ConfirmationRequest): void {
    if ((next.options ?? YES_NO_OPTIONS).length) session.open(next);
  }
  function handleInput(code: string, key: string): void {
    if (!session.request) { deps.state.mode = 'normal'; return; }
    if (code === 'Space' && !session.selected()?.tooltip) return;
    const control = session.handle(code, key);
    if (control.type === 'cancel' || control.type === 'select') {
      const confirmed = control.type === 'select' && session.selected()?.id === 'yes';
      const active = session.take();
      if (active) {
        if (confirmed) active.onConfirm();
        else { active.onCancel(); deps.cancel(); }
      }
    }
  }
  function close(active: ConfirmationRequest): boolean {
    if (!session.close(active)) return false;
    if (deps.state.mode === 'confirmYesNo') deps.state.mode = 'normal';
    return true;
  }
  return { open, handleInput, close };
}
