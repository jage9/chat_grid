import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';
import type { ContextActionExecutor } from '../network/domains/common';

/** Dispatch a server offered builder action through an explicit local adapter. */
export function dispatchBuilderAction(
  executor: ContextActionExecutor | undefined,
  targetId: string,
  deps: {
    runContextAction?: (targetId: string, executor: InteractionExecutor) => void;
    updateStatus: (message: string) => void;
  },
  adapters: Record<string, () => void>,
): void {
  dispatchContextAction(executor, {
    client: (adapter) => {
      if (!Object.hasOwn(adapters, adapter)) return false;
      adapters[adapter]();
    },
    interaction: (action) => {
      if (deps.runContextAction) deps.runContextAction(targetId, action);
      else deps.updateStatus('This action is unavailable.');
    },
    unsupported: () => deps.updateStatus('This action is unavailable.'),
  });
}
