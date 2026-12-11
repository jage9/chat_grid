import type { ContextActionExecutor } from '../network/domains/common';

export type InteractionExecutor = Extract<ContextActionExecutor, { kind: 'interaction' }>;

/** Run the offered executor. Only device adapters require a client registration. */
export function dispatchContextAction(executor: ContextActionExecutor | null | undefined, deps: {
  client: (id: string, data: Record<string, string>) => boolean | void;
  interaction: (executor: InteractionExecutor) => void;
  unsupported: () => void;
}): void {
  if (executor?.kind === 'interaction') deps.interaction(executor);
  else if (!executor || deps.client(executor.adapter, executor.data ?? {}) === false) deps.unsupported();
}
