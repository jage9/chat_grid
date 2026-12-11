import type { CommandDescriptor } from './commandTypes';
import { createMenuCursor } from './menuCursor';
import type { createWorldReadouts, ReadoutEntry } from './worldReadouts';
import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';

/** What the landmark commands need from the page. */
type LandmarkDeps = {
  readouts: Pick<ReturnType<typeof createWorldReadouts>, 'request' | 'rows'>;
  updateStatus: (message: string) => void;
  announceMenuEntry: (menu: string, entry: string) => void;
  blip: () => void;
  cancelSound: () => void;
  setMode: (mode: 'normal' | 'listLandmarks') => void;
  runInteraction: (id: string, executor: InteractionExecutor) => void;
  runClientAction: (id: string, adapter: string, data: Record<string, string>) => void;
  cancelAction: () => void;
};

/**
 * R announces the nearest structure and Shift+R lists them nearest first,
 * both from a fresh `landmarks` readout. The list only informs: Enter reads
 * the entry, and the context menu offers Edit for a landmark you can edit.
 */
export function createLandmarkList(deps: LandmarkDeps) {
  const navigation = createMenuCursor();
  const rows = (): readonly ReadoutEntry[] => deps.readouts.rows('landmarks');
  const selected = () => rows().find(row => row.id === navigation.selectedId);

  return {
    /** Announce the nearest landmark, staying quiet when there is none. */
    locate(): void {
      deps.readouts.request('landmarks', result => {
        if (result.text) deps.updateStatus(result.text);
      });
    },
    open(): void {
      deps.readouts.request('landmarks', result => {
        if (!result.entries.length) return;
        deps.cancelAction();
        navigation.open(result.entries);
        deps.setMode('listLandmarks');
        const count = result.entries.length;
        deps.announceMenuEntry(`${count} ${count === 1 ? 'landmark' : 'landmarks'}`, result.entries[0].description);
      });
    },
    handleInput(code: string, key: string): void {
      const previous = navigation.selectedId;
      const control = navigation.handle(code, key, rows(), {
        label: row => row.description,
        searchLabel: row => row.label,
        tooltip: row => row.description,
        updateStatus: deps.updateStatus,
        blip: reason => { if (reason === 'initial') deps.blip(); },
      });
      if (previous !== navigation.selectedId) deps.cancelAction();
      if (control.type === 'select') {
        const row = selected();
        if (row) deps.updateStatus(row.description);
      } else if (control.type === 'cancel') {
        deps.cancelAction();
        deps.setMode('normal');
        deps.updateStatus('Exit landmark list.');
        deps.cancelSound();
      }
    },
    get selectedId() { return selected()?.id; },
    /** Render the selected landmark's action descriptors in the grid's order. */
    contextActions(): Array<CommandDescriptor & { run: () => void }> {
      const row = selected();
      if (!row) return [];
      return (row.actions ?? []).map(({ id, label, tooltip, executor }) => ({
        id, label, tooltip, shortcut: '', section: 'Landmark',
        run: () => dispatchContextAction(executor, {
          client: (adapter, data) => deps.runClientAction(row.id, adapter, data),
          interaction: action => deps.runInteraction(row.id, action),
          unsupported: () => { deps.updateStatus('This landmark action needs a newer web app.'); deps.cancelSound(); },
        }),
      }));
    },
    reset(): void { navigation.reset(); },
  };
}
