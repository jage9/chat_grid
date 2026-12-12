/** Builder wire schemas and decoder policies. */
import { z } from 'zod';
import { pinPolicySchema } from '../../state/pinPolicy';
import { doorActionTargetSchema } from '../../state/doorActions';
import { builderFieldSchema, builderFieldsSchema } from '../../state/builderCatalog';
import { audioChannelSchema, ambianceRegionSchema, elevatorDraftSchema, elevatorSchema, elevatorTargetSchema, inclineDraftSchema, inclineSchema, namedRegionSchema, platformSchema, travelatorDraftSchema, travelatorSchema, wallStructureSchema } from './spaces';
import { type RelativePropertyOperation, checkpointUiSchema, contextActionDescriptorSchema } from './common';

export const doorOperation = z.enum(['add','update','remove','interact','open','close','lock','unlock','keypad_begin','keypad_digit','keypad_submit','keypad_cancel']);

export const doorResultSchema = z.object({
  type: z.literal('door_action_result'), ok: z.boolean(), action: doorOperation, message: z.string(),
  structureId: z.string(), doorId: z.string().nullish(), keypadActive: z.boolean().nullish(),
  keypadAction: z.enum(['lock','unlock']).nullish(),
  keypadPolicy: pinPolicySchema.nullish(), keypadDeadlineMs: z.number().int().nullish(),
  requestId: z.string().nullish(), keypadSessionId: z.string().nullish(),
});

export const doorActionsSchema = z.object({
  type: z.literal('door_actions'), targets: z.array(doorActionTargetSchema),
  elevators: z.array(elevatorTargetSchema).default([]),
});

export const structureUpsertSchema = z.object({
  type: z.literal('structure_upsert'),
  structure: wallStructureSchema,
});

export const structureRemoveSchema = z.object({
  type: z.literal('structure_remove'),
  structureId: z.string(),
});

export const structureActionResultSchema = z.object({
  type: z.literal('structure_action_result'),
  ok: z.boolean(),
  requestId: z.string().optional(),
  action: z.enum(['add', 'resize', 'slide', 'rotate', 'update', 'delete']),
  message: z.string(),
  structureId: z.string().optional(),
});

export const ambianceUpsertSchema = z.object({
  type: z.literal('ambiance_upsert'),
  ambiance: ambianceRegionSchema,
});

export const ambianceRemoveSchema = z.object({
  type: z.literal('ambiance_remove'),
  ambianceId: z.string(),
});

export const ambianceActionResultSchema = z.object({
  type: z.literal('ambiance_action_result'),
  ok: z.boolean(),
  requestId: z.string().optional(),
  action: z.enum(['add', 'resize', 'slide', 'update', 'delete']),
  message: z.string(),
  ambianceId: z.string().optional(),
});

/** Decode one entity kind's server-projected draft authoring reply. */
export function draftAuthoringResultSchema<Type extends string, IdKey extends string, Draft extends z.ZodType>(type: Type, idKey: IdKey, draft: Draft) {
  return z.object({
    type: z.literal(type), action: z.enum(['new', 'inspect', 'set', 'create']),
    requestId: z.string(), ok: z.boolean(), message: z.string(),
    draft: draft.optional(),
    fields: builderFieldsSchema.optional(),
    revision: z.string().optional(),
  }).extend({ [idKey]: z.string().optional() } as Record<IdKey, z.ZodOptional<z.ZodString>>);
}

/** Decode one entity kind's create, update or delete outcome. */
export function draftActionResultSchema<Type extends string, IdKey extends string>(type: Type, idKey: IdKey) {
  return z.object({
    type: z.literal(type), ok: z.boolean(), action: z.enum(['add', 'update', 'delete']),
    message: z.string(), requestId: z.string().optional(),
  }).extend({ [idKey]: z.string().optional() } as Record<IdKey, z.ZodOptional<z.ZodString>>);
}

export const travelatorUpsertSchema = z.object({ type: z.literal('travelator_upsert'), travelator: travelatorSchema });

export const travelatorRemoveSchema = z.object({ type: z.literal('travelator_remove'), travelatorId: z.string() });

export const travelatorAuthoringResultSchema = draftAuthoringResultSchema('travelator_authoring_result', 'travelatorId', travelatorDraftSchema);

export const travelatorActionResultSchema = draftActionResultSchema('travelator_action_result', 'travelatorId');

export const elevatorUpsertSchema = z.object({ type: z.literal('elevator_upsert'), elevator: elevatorSchema });

export const elevatorRemoveSchema = z.object({ type: z.literal('elevator_remove'), elevatorId: z.string() });

export const elevatorAuthoringResultSchema = draftAuthoringResultSchema('elevator_authoring_result', 'elevatorId', elevatorDraftSchema);

export const elevatorActionResultSchema = draftActionResultSchema('elevator_action_result', 'elevatorId');

export const inclineUpsertSchema = z.object({ type: z.literal('incline_upsert'), incline: inclineSchema });

export const inclineRemoveSchema = z.object({ type: z.literal('incline_remove'), inclineId: z.string() });

export const inclineAuthoringResultSchema = draftAuthoringResultSchema('incline_authoring_result', 'inclineId', inclineDraftSchema);

export const inclineActionResultSchema = draftActionResultSchema('incline_action_result', 'inclineId');

export const channelUpsertSchema = z.object({ type: z.literal('channel_upsert'), channel: audioChannelSchema });

export const channelRemoveSchema = z.object({ type: z.literal('channel_remove'), channelId: z.string() });

export const channelActionResultSchema = z.object({
  type: z.literal('channel_action_result'), ok: z.boolean(), requestId: z.string().nullish(),
  action: z.enum(['add', 'update', 'delete']), message: z.string(), channelId: z.string().nullish(),
});

export const regionUpsertSchema = z.object({
  type: z.literal('region_upsert'),
  region: namedRegionSchema,
});

export const platformUpsertSchema = z.object({ type: z.literal('platform_upsert'), platform: platformSchema });

export const platformRemoveSchema = z.object({ type: z.literal('platform_remove'), platformId: z.string() });

export const platformActionResultSchema = z.object({
  type: z.literal('platform_action_result'), ok: z.boolean(), message: z.string(), platformId: z.string().optional(), requestId: z.string().optional(),
  draft: platformSchema.omit({ id: true, editor: true }).nullish(),
  fields: builderFieldsSchema.nullish(),
});

export const regionRemoveSchema = z.object({
  type: z.literal('region_remove'),
  regionId: z.string(),
});

export const regionActionResultSchema = z.object({
  type: z.literal('region_action_result'),
  ok: z.boolean(),
  requestId: z.string().optional(),
  action: z.enum(['add', 'resize', 'slide', 'update', 'delete']),
  message: z.string(),
  regionId: z.string().optional(),
});

export const checkpointSummarySchema = z.object({
  id: z.string(), label: z.string(), createdAt: z.number().int(), createdBy: z.string(),
  counts: z.record(z.string(), z.number().int().nonnegative()),
  displayLabel: z.string().default(''), tooltip: z.string().default(''),
  previewAction: contextActionDescriptorSchema.nullish(),
});

export const checkpointPreviewSchema = z.object({
  checkpoint: checkpointSummarySchema, worldRevision: z.string(),
  changes: z.record(z.string(), z.object({ added: z.number().int(), removed: z.number().int(), modified: z.number().int() })),
  warnings: z.array(z.string()),
  summary: z.string().default(''), confirmationPrompt: z.string().default(''),
  restoreAction: contextActionDescriptorSchema.nullish(),
});

export const checkpointResultSchema = z.object({
  type: z.literal('checkpoint_result'), ok: z.boolean(), action: z.enum(['capture', 'list', 'preview', 'restore']), message: z.string(),
  requestId: z.string().nullish(),
  checkpoints: z.array(checkpointSummarySchema).nullish(), page: z.number().int().nonnegative().nullish(), hasNext: z.boolean().nullish(),
  preview: checkpointPreviewSchema.nullish(),
  checkpointUi: checkpointUiSchema.nullish(),
});

export type CheckpointSummary = z.infer<typeof checkpointSummarySchema>;

export type CheckpointPreview = z.infer<typeof checkpointPreviewSchema>;

export const builderAuthoringResultSchema = z.object({
  type: z.literal('builder_authoring_result'), requestId: z.string(),
  kind: z.enum(['wall', 'door', 'ambiance']), action: z.enum(['inspect', 'set', 'create']),
  ok: z.boolean(), message: z.string(), pinSetupRequired: z.boolean().optional(), targetId: z.string().nullish(), parentId: z.string().nullish(),
  entity: z.record(z.string(), z.unknown()).nullish(), revision: z.string().nullish(),
  fields: builderFieldsSchema.nullish(),
  placement: builderFieldSchema.extend({ value: z.string(), displayValue: z.string() }).nullish(),
});

/** Fields shared by every draft-entity authoring request; the kind adds its packet type and target id. */
export type DraftAuthoringRequest<Draft> = {
  action: 'new' | 'inspect' | 'set' | 'create'; requestId: string; draft?: Draft; field?: string;
  value?: string | number | boolean; operation?: RelativePropertyOperation; expectedRevision?: string;
};

export const builderMessages = [doorActionsSchema, builderAuthoringResultSchema, doorResultSchema, structureUpsertSchema, structureRemoveSchema, structureActionResultSchema, ambianceUpsertSchema, ambianceRemoveSchema, ambianceActionResultSchema, travelatorUpsertSchema, travelatorRemoveSchema, travelatorActionResultSchema, travelatorAuthoringResultSchema, inclineUpsertSchema, inclineRemoveSchema, inclineActionResultSchema, inclineAuthoringResultSchema, elevatorUpsertSchema, elevatorRemoveSchema, elevatorActionResultSchema, elevatorAuthoringResultSchema, regionUpsertSchema, regionRemoveSchema, regionActionResultSchema, channelUpsertSchema, channelRemoveSchema, channelActionResultSchema, platformUpsertSchema, platformRemoveSchema, platformActionResultSchema, checkpointResultSchema] as const;

export type BuilderMessage = z.infer<(typeof builderMessages)[number]>;
