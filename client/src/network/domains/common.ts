/** Common wire schemas and decoder policies. */
import { z } from 'zod';
import { builderFieldSchema } from '../../state/builderCatalog';

export const facingDegSchema = z.union([
  z.literal(0),
  z.literal(45),
  z.literal(90),
  z.literal(135),
  z.literal(180),
  z.literal(225),
  z.literal(270),
  z.literal(315),
]);

export type RelativePropertyOperation = 'previous' | 'next' | 'pageUp' | 'pageDown';

export type FacingDeg = z.infer<typeof facingDegSchema>;

export const actionMetadataSchema = z.object({
  id: z.string(),
  label: z.string(),
  tooltip: z.string().optional(),
});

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

export const contextActionDescriptorSchema = actionMetadataSchema.extend({
  tooltip: z.string(), executor: contextActionExecutorSchema,
});
export type ContextActionDescriptor = z.infer<typeof contextActionDescriptorSchema>;

export const checkpointUiSchema = z.object({
  pages: z.record(z.string(), z.array(contextActionDescriptorSchema)),
  titles: z.record(z.string(), z.string()),
  labelField: builderFieldSchema.extend({ maxLength: z.number().int().positive() }),
});

export type CheckpointUi = z.infer<typeof checkpointUiSchema>;

export const commandAccessSchema = z.record(z.string(), z.union([z.literal(true), z.string().min(1)]));

export type CommandAccess = z.infer<typeof commandAccessSchema>;
