import type { CommandDescriptor } from './commandTypes';
import type { IncomingMessage } from '../network/protocol';
import type { PeerState } from '../state/gameState';
import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';

export type UserAction = Extract<IncomingMessage, { type: 'context_actions_result' }>['actions'][number];

type UserActionsDeps = {
  actions: readonly UserAction[];
  getPeer: (id: string) => PeerState | undefined;
  isMuted: (peer: PeerState) => boolean;
  toggleMute: (peer: PeerState) => void;
  announce: (message: string) => void;
  sendPrivateMessage: (peer: PeerState) => void;
  runInteraction: (peerId: string, executor: InteractionExecutor) => void;
};

/** Render the grid's menu and keep each action pinned to the selected connection. */
export function getUserActions(peerId: string, deps: UserActionsDeps): Array<CommandDescriptor & { run: () => void }> {
  const peer = deps.getPeer(peerId);
  if (!peer) return [];
  const muteAction = deps.isMuted(peer) ? 'unmute' : 'mute';
  return deps.actions.filter(({ executor }) => executor.kind !== 'client'
    || (executor.adapter !== 'mute' && executor.adapter !== 'unmute') || executor.adapter === muteAction)
    .map(({ id, label, tooltip, executor }) => ({
      id, label, tooltip, section: 'User actions', shortcut: '',
      run: () => {
        const current = deps.getPeer(peerId);
        if (!current) {
          deps.announce(`${peer.nickname} has left.`);
          return;
        }
        if (!deps.actions.some((action) => action.id === id)) {
          deps.announce('This user action is no longer available.');
          return;
        }
        dispatchContextAction(executor, {
          client: adapter => {
            if (adapter === 'message') deps.sendPrivateMessage(current);
            else if (adapter === 'mute' || adapter === 'unmute') {
              const shouldMute = adapter === 'mute';
              if (deps.isMuted(current) !== shouldMute) deps.toggleMute(current);
              deps.announce(`${current.nickname} ${shouldMute ? 'muted' : 'unmuted'} for you.`);
            } else return false;
          },
          interaction: offered => deps.runInteraction(current.id, offered),
          unsupported: () => deps.announce('This user action needs a newer web app.'),
        });
      },
    }));
}
