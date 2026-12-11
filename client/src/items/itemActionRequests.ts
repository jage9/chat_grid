import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import { createPendingAnnouncement } from '../input/pendingAnnouncement';

export type ItemAction = Extract<IncomingMessage, { type: 'item_actions_result' }>['items'][string][number];
type Actions = Record<string, ItemAction[]>;

/** Correlate action queries and discard replies after navigation or disconnect. */
export function createItemActionRequests(deps: {
  send: (packet: OutgoingMessage) => void;
  context: () => string;
  status?: (message: string) => void;
}) {
  const waiting = createPendingAnnouncement(message => deps.status?.(message));
  let sequence = 0;
  let actions: Actions = {};
  let order: string[] = [];
  let defaultUse: string | null = null;
  let pending: { id: string; context: string; apply: (actions: Actions) => void } | null = null;
  return {
    get: (itemId: string) => actions[itemId] ?? [],
    order: () => order,
    defaultUse: () => defaultUse,
    reset() { waiting.cancel(); pending = null; actions = {}; order = []; defaultUse = null; },
    /** `progress` is spoken only if the reply is still awaited after half a second on the same screen. */
    request(itemId: string | undefined, nearby: boolean, apply: (actions: Actions) => void, position?: [number, number, number], progress?: string) {
      const id = `item-actions-${++sequence}`;
      const context = deps.context();
      pending = { id, context, apply };
      if (progress) waiting.start(progress, () => pending?.id === id && deps.context() === context);
      else waiting.cancel();
      deps.send({ type: 'item_actions', requestId: id, itemId, nearby, position });
    },
    handle(message: Extract<IncomingMessage, { type: 'item_actions_result' }>) {
      if (!pending || pending.id !== message.requestId) return;
      const current = pending;
      pending = null;
      waiting.cancel();
      if (current.context !== deps.context()) return;
      actions = message.items;
      order = message.itemOrder ?? Object.keys(message.items);
      defaultUse = message.defaultUseItemId ?? null;
      current.apply(message.items);
    },
  };
}
