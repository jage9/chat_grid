import type { SessionState } from '../state/sessionState';
import type { GameMode } from '../state/interfaceState';
import { gridCommandDenial } from './mainModeCommands';

/** Retire a global choice screen when its current grid offer is withdrawn. */
export function bindSessionMenuAccess(
  session: SessionState,
  ui: { mode: GameMode },
  denied: (reason: string) => void,
): () => void {
  return session.subscribe(change => {
    if (ui.mode !== 'addItem') return;
    if (change.kind === 'reset') { ui.mode = 'normal'; return; }
    if (change.kind !== 'commands' && change.kind !== 'permissions') return;
    const reason = gridCommandDenial(session.commandAccess, 'addItem');
    if (!reason) return;
    ui.mode = 'normal';
    denied(reason);
  });
}
