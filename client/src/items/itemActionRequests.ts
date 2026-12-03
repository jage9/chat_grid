import type { IncomingMessage, OutgoingMessage } from '../network/protocol';

export type ItemAction = { id: string; label: string; tooltip: string };
type Actions = Record<string, ItemAction[]>;
type Selection = NonNullable<Extract<IncomingMessage, { type: 'item_actions_result' }>['selection']>;
export type ItemSelectionPurpose = Selection['purpose'];

/** Correlate action queries and discard replies after navigation or disconnect. */
export function createItemActionRequests(deps: {
  send: (packet: OutgoingMessage) => void;
  context: () => string;
}) {
  let sequence = 0;
  let actions: Actions = {};
  let management: Actions = {};
  let order: string[] = [];
  let defaultUse: string | null = null;
  let selection: Selection | null = null;
  let pending: { id: string; context: string; apply: (actions: Actions) => void } | null = null;
  return {
    get: (itemId: string) => actions[itemId] ?? [],
    management: (itemId: string) => management[itemId] ?? [],
    order: () => order,
    defaultUse: () => defaultUse,
    selection: () => selection,
    reset() { pending = null; actions = {}; management = {}; order = []; defaultUse = null; selection = null; },
    request(itemId: string | undefined, nearby: boolean, apply: (actions: Actions) => void, purpose?: ItemSelectionPurpose) {
      const id = `item-actions-${++sequence}`;
      pending = { id, context: deps.context(), apply };
      deps.send({ type: 'item_actions', requestId: id, itemId, nearby, purpose });
    },
    handle(message: Extract<IncomingMessage, { type: 'item_actions_result' }>) {
      if (!pending || pending.id !== message.requestId) return;
      const current = pending;
      pending = null;
      if (current.context !== deps.context()) return;
      actions = message.items;
      management = message.management;
      order = message.itemOrder ?? Object.keys(message.items);
      defaultUse = message.defaultUseItemId ?? null;
      selection = message.selection ?? null;
      current.apply(message.items);
    },
  };
}
