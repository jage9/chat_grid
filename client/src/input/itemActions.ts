import type { CommandDescriptor } from './commandTypes';
import type { ItemAction } from '../items/itemActionRequests';
import { itemPlaybackActions, type OutgoingMessage } from '../network/protocol';

/** Present the grid's applicable action rows through the global command menu. */
export function getItemActions(actions: ItemAction[], run: (action: ItemAction) => void): Array<CommandDescriptor & { run: () => void }> {
  return actions.map((action) => ({
    ...action, shortcut: '', section: 'Item actions', run: () => run(action),
  }));
}

/** Send the playlist operation against the selection shown when the menu opened. */
export function playlistAction(actionId: string, itemId: string, expectedRevision?: number | null):
  Extract<OutgoingMessage, { type: 'item_playback_action' }> | undefined {
  const action = itemPlaybackActions.find(candidate => actionId === `playback_${candidate}`);
  if (action && expectedRevision != null) return { type: 'item_playback_action', itemId, action, expectedRevision };
  return undefined;
}
