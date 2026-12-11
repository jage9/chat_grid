/** Commands wire schemas and decoder policies. */
import { z } from 'zod';
import { builderFieldSchema } from '../../state/builderCatalog';
import { actionMetadataSchema, clientActionExecutorSchema, commandAccessSchema, contextActionDescriptorSchema } from './common';

export const commandAccessUpdateSchema = z.object({
  type: z.literal('command_access'), commandAccess: commandAccessSchema,
});

export const commandMenuResultSchema = z.object({
  type: z.literal('command_menu_result'), requestId: z.string(),
  actions: z.array(actionMetadataSchema.extend({ shortcut: z.string(), section: z.string() })),
});

const contextResponseSchema = z.object({
  requestId: z.string(), targetId: z.string(),
});

export const contextActionsResultSchema = contextResponseSchema.extend({
  type: z.literal('context_actions_result'), targetKind: z.literal('user'), actions: z.array(contextActionDescriptorSchema),
  defaultActionId: z.string().nullish(), defaultDenial: z.string().nullish(),
});

export const contextActionResultSchema = contextResponseSchema.extend({
  type: z.literal('context_action_result'), targetKind: z.enum(['user', 'builder']),
  ok: z.boolean(), message: z.string(), next: clientActionExecutorSchema.nullish(),
  readout: z.object({ title: z.string(), lines: z.array(z.string()) }).nullish(),
});

export const textCommandSchema = z.enum(['editNickname', 'openChat', 'openPrivateChat']);

export type TextCommand = z.infer<typeof textCommandSchema>;

export const commandTextResultSchema = z.object({
  type: z.literal('command_text_result'), requestId: z.string(), commandId: textCommandSchema,
  ok: z.boolean(), message: z.string().nullish(),
  prompt: z.object({ title: z.string(), label: z.string(), initial: z.string(), maxLength: z.number().int().nonnegative(), submitLabel: z.string() }).nullish(),
});

export const gridSettingsResultSchema = z.object({
  type: z.literal('grid_settings_result'), action: z.enum(['inspect', 'set']),
  requestId: z.string(), ok: z.boolean(), message: z.string(), revision: z.number().int().optional(),
  fields: z.array(builderFieldSchema.extend({ editable: z.boolean().optional() })).default([]),
  values: z.record(z.string(), z.string()).default({}),
});

export const commandsMessages = [commandMenuResultSchema, commandTextResultSchema, commandAccessUpdateSchema, contextActionsResultSchema, contextActionResultSchema, gridSettingsResultSchema] as const;

export type CommandsMessage = z.infer<(typeof commandsMessages)[number]>;
