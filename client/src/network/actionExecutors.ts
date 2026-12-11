import { z } from 'zod';

export const interactionActionSchema = z.object({
  id: z.string(),
  data: z.record(z.string(), z.string()).default({}),
});

export const clientActionExecutorSchema = z.object({
  kind: z.literal('client'), adapter: z.string(), data: z.record(z.string(), z.string()).optional(),
});

export const contextActionExecutorSchema = z.discriminatedUnion('kind', [
  clientActionExecutorSchema,
  z.object({ kind: z.literal('interaction'), action: interactionActionSchema,
    restoreMenuOnCancel: z.boolean().optional(), pendingMessage: z.string().nullish() }),
]);

export type ContextActionExecutor = z.infer<typeof contextActionExecutorSchema>;
