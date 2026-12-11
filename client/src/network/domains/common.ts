/** Common wire schemas and decoder policies. */
import { z } from 'zod';
import { builderFieldSchema } from '../../state/builderCatalog';
import { contextActionExecutorSchema } from '../actionExecutors';
export { clientActionExecutorSchema, contextActionExecutorSchema, interactionActionSchema } from '../actionExecutors';
export type { ContextActionExecutor } from '../actionExecutors';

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

export const contextActionDescriptorSchema = actionMetadataSchema.extend({
  tooltip: z.string(), executor: contextActionExecutorSchema,
});
export type ContextActionDescriptor = z.infer<typeof contextActionDescriptorSchema>;

export const checkpointActionSchema = contextActionDescriptorSchema.extend({
  presentation: z.enum(['input', 'readout', 'confirm', 'empty']).optional(),
  capability: z.enum(['capture', 'view', 'restore']).optional(),
});

export const checkpointUiSchema = z.object({
  pages: z.record(z.string(), z.array(checkpointActionSchema)),
  titles: z.record(z.string(), z.string()),
  labelField: builderFieldSchema.extend({ maxLength: z.number().int().positive() }),
});

export type CheckpointUi = z.infer<typeof checkpointUiSchema>;

export const commandAccessSchema = z.record(z.string(), z.union([z.literal(true), z.string().min(1)]));

export type CommandAccess = z.infer<typeof commandAccessSchema>;
