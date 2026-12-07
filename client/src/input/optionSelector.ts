import type { GameMode } from '../state/interfaceState';
import { createMenuSession } from './menuSession';

export type OptionSelectorEntry = { id: string; label: string; tooltip?: string };

export type OptionSelectorRequest = {
  title: string;
  options: OptionSelectorEntry[];
  selectedId?: string;
  propertyHelp?: () => string;
  onSelect: (id: string) => void;
  onCancel: () => void;
};

type OptionSelectorDeps = {
  state: { mode: GameMode };
  announceMenuEntry: (title: string, option: string) => void;
  updateStatus: (message: string) => void;
  blip: () => void;
  cancel: () => void;
};

/** Create the shared option-list interaction used by item and structure properties. */
export function createOptionSelector(deps: OptionSelectorDeps) {
  const session = createMenuSession<OptionSelectorRequest, OptionSelectorEntry>({
    rows: request => request.options, title: request => request.title,
    enter: () => { deps.state.mode = 'optionSelect'; },
    announce: deps.announceMenuEntry, status: deps.updateStatus, blip: deps.blip,
    tooltip: (row, request) => row.tooltip ?? request.propertyHelp?.(), pageKeys: true,
  });
  function open(next: OptionSelectorRequest): void {
    if (next.options.length) session.open(next, next.selectedId);
  }
  function handleInput(code: string, key: string): void {
    if (!session.request) { deps.state.mode = 'normal'; return; }
    const control = session.handle(code, key);
    if (control.type === 'select') {
      const selected = session.selected();
      const active = session.take();
      if (active && selected) active.onSelect(selected.id);
    } else if (control.type === 'cancel') {
      session.take()?.onCancel(); deps.cancel();
    }
  }
  function close(active: OptionSelectorRequest): boolean {
    if (!session.close(active)) return false;
    if (deps.state.mode === 'optionSelect') deps.state.mode = 'normal';
    return true;
  }
  function refresh(active: OptionSelectorRequest, next: OptionSelectorRequest): boolean {
    return deps.state.mode === 'optionSelect' && next.options.length > 0 && session.refresh(active, next, { announce: false });
  }
  return { open, handleInput, close, refresh, isActive: (active: OptionSelectorRequest) => session.request === active && deps.state.mode === 'optionSelect' };
}
