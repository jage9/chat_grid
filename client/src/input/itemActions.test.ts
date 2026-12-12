import { describe, expect, it, vi } from 'vitest';
import { getItemActions, playlistAction } from './itemActions';

describe('item context actions', () => {
  it('uses server order, labels and help without reconstructing permissions', () => {
    const run = vi.fn();
    const actions = getItemActions([
      { id: 'duplicate', label: 'Copy here', tooltip: 'Server copy help.' },
      { id: 'edit', label: 'Edit item', tooltip: 'Server editor help.' },
    ], run);
    expect(actions.map(({ id, label, tooltip }) => ({ id, label, tooltip }))).toEqual([
      { id: 'duplicate', label: 'Copy here', tooltip: 'Server copy help.' },
      { id: 'edit', label: 'Edit item', tooltip: 'Server editor help.' },
    ]);
    actions[1].run();
    expect(run).toHaveBeenCalledWith({ id: 'edit', label: 'Edit item', tooltip: 'Server editor help.' });
    expect(getItemActions([], run)).toEqual([]);
  });

  it('sends the operator action for the selection shown when the menu opened', () => {
    const send = vi.fn();
    const rows = [{ id: 'playback_next', label: 'Next station or track', tooltip: 'Select the next entry for everyone.' }];
    const result = getItemActions(rows, (action) => send(playlistAction(action.id, 'radio', 7)));
    result[0].run();
    expect(send).toHaveBeenCalledWith({ type: 'item_playback_action', itemId: 'radio', action: 'next', expectedRevision: 7 });
    expect(playlistAction('playback_previous', 'radio')).toBeUndefined();
  });

  it('sends the radio random mode through the playlist action transport', () => {
    expect(playlistAction('playback_random', 'radio', 11)).toEqual({
      type: 'item_playback_action', itemId: 'radio', action: 'random', expectedRevision: 11,
    });
  });
});
