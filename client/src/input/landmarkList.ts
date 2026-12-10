import type { CommandDescriptor } from './commandTypes';
import { createMenuCursor } from './menuCursor';
import type { createWorldReadouts, ReadoutEntry } from './worldReadouts';

/** What the landmark commands need from the page. */
type LandmarkDeps = {
  readouts: Pick<ReturnType<typeof createWorldReadouts>, 'request' | 'rows'>;
  updateStatus: (message: string) => void;
  announceMenuEntry: (menu: string, entry: string) => void;
  blip: () => void;
  cancelSound: () => void;
  setMode: (mode: 'normal' | 'listLandmarks') => void;
  /** Open the landmark's World Builder editor, after rechecking access and that it still exists. */
  editLandmark: (kind: string, id: string, parent: string) => 'opened' | 'denied' | 'missing';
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
        if (result.entries.length) deps.updateStatus(result.entries[0].description);
      });
    },
    open(): void {
      deps.readouts.request('landmarks', result => {
        if (!result.entries.length) return;
        navigation.open(result.entries);
        deps.setMode('listLandmarks');
        const count = result.entries.length;
        deps.announceMenuEntry(`${count} ${count === 1 ? 'landmark' : 'landmarks'}`, result.entries[0].description);
      });
    },
    handleInput(code: string, key: string): void {
      const control = navigation.handle(code, key, rows(), {
        label: row => row.description,
        searchLabel: row => row.label,
        tooltip: row => row.description,
        updateStatus: deps.updateStatus,
        blip: reason => { if (reason === 'initial') deps.blip(); },
      });
      if (control.type === 'select') {
        const row = selected();
        if (row) deps.updateStatus(row.description);
      } else if (control.type === 'cancel') {
        deps.setMode('normal');
        deps.updateStatus('Exit landmark list.');
        deps.cancelSound();
      }
    },
    /** The selected landmark's context actions: Edit when it can be edited. */
    contextActions(): Array<CommandDescriptor & { run: () => void }> {
      const row = selected();
      if (!row?.editable || !row.landmark) return [];
      const kind = row.landmark;
      return [{
        id: 'edit', label: 'Edit', shortcut: '', section: 'Landmark', tooltip: `Open ${row.label} in World Builder.`,
        run: () => {
          const outcome = deps.editLandmark(kind, row.id, row.parent ?? '');
          if (outcome === 'opened') return;
          deps.updateStatus(outcome === 'missing' ? `${row.label} no longer exists.` : 'World Builder permission required.');
          deps.cancelSound();
        },
      }];
    },
    reset(): void { navigation.reset(); },
  };
}
