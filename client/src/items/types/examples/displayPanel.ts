import type { ItemBehaviorPlugin } from '../runtimeShared';

const readout = 'item:display_panel/readout';

/** Optional browser package for the display panel in docs/examples/item-session-panel. */
export const itemBehaviorPlugin: ItemBehaviorPlugin = {
  id: 'display_panel', order: 95, modes: [readout], sessionKinds: [readout],
  create(deps) {
    let active: { itemId: string; sessionId: string } | null = null;
    function release() {
      active = null;
      if (deps.state.ui.mode === readout) deps.state.ui.mode = 'normal';
    }
    return {
      onCleanup: release,
      onIncomingMessage(message) {
        if (message.type === 'item_session_closed' && message.kind === readout) {
          if (!active || active.itemId !== message.itemId || active.sessionId !== message.sessionId) return false;
          release();
          if (message.reason) deps.updateStatus(message.reason);
          return true;
        }
        if (message.type !== 'item_interaction_result' || message.sessionKind !== readout
          || !message.ok || !message.sessionId || !message.view
          || deps.state.world.items.get(message.itemId)?.type !== 'display_panel') return false;
        active = { itemId: message.itemId, sessionId: message.sessionId };
        deps.state.ui.mode = readout;
        deps.updateStatus(message.view.message);
        return true;
      },
      handleModeInput(mode, input) {
        if (mode !== readout || input.code !== 'Escape' || !active) return false;
        deps.signalingSend({ type: 'item_session_exit', ...active });
        release();
        return true;
      },
    };
  },
};
