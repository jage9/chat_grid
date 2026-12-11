import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import { createPendingAnnouncement } from './pendingAnnouncement';
import type { InteractionExecutor } from './contextActionDispatcher';

type Menu = Extract<IncomingMessage, { type: 'context_actions_result' }>;
type Result = Extract<IncomingMessage, { type: 'context_action_result' }>;
type Target = Pick<Result, 'targetId' | 'targetKind'>;
type Pending = Target & { id: string; context: string } & (
  { type: Menu['type']; apply: (menu: Menu) => void } |
  { type: Result['type']; apply?: (result: Result) => void }
);

/** Bind offers and submitted actions to their target and navigation context. */
export function createContextActionRequests(deps: {
  send: (packet: OutgoingMessage) => boolean;
  context: () => string;
  status: (message: string) => void;
  refused: (message: string) => void;
}) {
  const waiting = createPendingAnnouncement(deps.status);
  let menu: Menu | null = null;
  let pending: Pending | null = null;
  let sequence = 0;

  function send(request: Pending, packet: OutgoingMessage, progress?: string): void {
    waiting.cancel();
    pending = request;
    if (progress) waiting.start(progress, () => pending === request && request.context === deps.context());
    if (!deps.send(packet)) {
      waiting.cancel();
      pending = null;
      deps.refused('Connect to a grid first.');
    }
  }

  return {
    get: (targetId: string) => menu?.targetId === targetId ? menu.actions : [],
    reset() { waiting.cancel(); pending = menu = null; },
    request(targetId: string, apply: (menu: Menu) => void, announceProgress = true) {
      const id = `user-actions-${++sequence}`;
      send({ type: 'context_actions_result', id, targetId, targetKind: 'user', context: deps.context(), apply },
        { type: 'context_actions', targetKind: 'user', targetId, requestId: id },
        announceProgress ? 'Loading user actions.' : undefined);
    },
    run(target: Target, executor: InteractionExecutor, apply?: (result: Result) => void) {
      const context = deps.context();
      if (pending?.type === 'context_action_result' && pending.context === context &&
        pending.targetId === target.targetId && pending.targetKind === target.targetKind) return;
      const id = `context-action-${++sequence}`;
      send({ type: 'context_action_result', id, ...target, context, apply },
        { type: 'context_action', ...target, requestId: id, action: executor.action },
        executor.pendingMessage ?? 'Working...');
    },
    handle(result: Menu | Result) {
      if (!pending || pending.id !== result.requestId || pending.targetId !== result.targetId ||
        pending.targetKind !== result.targetKind || pending.type !== result.type) return;
      const request = pending;
      pending = null;
      waiting.cancel();
      if (request.context !== deps.context()) return;
      if (result.type === 'context_actions_result' && request.type === 'context_actions_result') {
        menu = result;
        request.apply(result);
      } else if (result.type === 'context_action_result' && request.type === 'context_action_result') {
        if (!result.ok) deps.refused(result.message);
        else {
          if (result.message) deps.status(result.message);
          request.apply?.(result);
        }
      }
    },
  };
}
