/** Items wire schemas and decoder policies. */
import { z } from 'zod';
import { itemSoundPlaybackSchema } from './audio';
import { actionMetadataSchema } from './common';

export const itemPlaybackActions = ['next', 'previous', 'repeat', 'shuffle'] as const;

export type ItemPlaybackAction = typeof itemPlaybackActions[number];

export const itemSchema = z.object({
  id: z.string(),
  type: z.string().min(1),
  title: z.string(),
  x: z.number().int(),
  y: z.number().int(),
  z: z.number().int(),
  endX: z.number().int().optional(),
  endY: z.number().int().optional(),
  endZ: z.number().int().optional(),
  createdBy: z.string(),
  updatedBy: z.string(),
  createdAt: z.number().int(),
  updatedAt: z.number().int(),
  version: z.number().int(),
  capabilities: z.array(z.string()),
  useSound: z.string().optional(),
  emitSound: z.string().optional(),
  soundPlayback: itemSoundPlaybackSchema.nullish(),
  params: z.record(z.string(), z.unknown()),
  carrierId: z.string().nullable().optional(),
  display: z.record(z.string(), z.string()).optional(),
  elevatorControls: z.object({ title: z.string(), autoOpen: z.boolean(), options: z.array(actionMetadataSchema) }).nullish(),
  elevatorTravelZ: z.number().int().optional(),
  elevatorAcousticPhase: z.object({
    id: z.number().int(), state: z.enum(['opening', 'arriving', 'closing']),
    elapsedMs: z.number().int().nonnegative(), durationMs: z.number().positive(),
  }).optional(),
  editorFields: z.array(z.object({ id: z.string(), value: z.unknown(), displayValue: z.string().optional() })).transform(rows =>
    rows.flatMap((row): Array<{ id: string; value: string | number | boolean; displayValue?: string }> => {
      const { value } = row;
      return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
        ? [{ ...row, value }] : [];
    }),
  ).nullish(),
  inspectFields: z.array(z.object({ id: z.string(), displayValue: z.string() })).nullish(),
  pianoPitchMap: z.array(z.number().int().min(0).max(127)).length(128).nullish(),
  occupiedOffsets: z.array(
    z.object({ x: z.number().int(), y: z.number().int() }),
  ),
});

export const itemUpsertSchema = z.object({
  type: z.literal('item_upsert'),
  item: itemSchema,
});

export const itemRemoveSchema = z.object({
  type: z.literal('item_remove'),
  itemId: z.string(),
});

export const itemActionsResultSchema = z.object({
  type: z.literal('item_actions_result'),
  requestId: z.string(),
  itemOrder: z.array(z.string()).optional(),
  defaultUseItemId: z.string().nullish(),
  items: z.record(z.string(), z.array(z.object({
    id: z.string(), label: z.string(), tooltip: z.string(),
    expectedRevision: z.number().int().positive().nullish(),
  }))),
});

export const itemActionResultSchema = z.object({
  type: z.literal('item_action_result'),
  acceptedField: z.object({ id: z.string(), value: z.union([z.string(), z.number(), z.boolean()]), displayValue: z.string().optional() }).nullish(),
  ok: z.boolean(),
  action: z.enum(['add', 'duplicate', 'pickup', 'drop', 'delete', 'transfer', 'hand', 'use', 'secondary_use', 'playback', 'update']),
  message: z.string(),
  itemId: z.string().optional(),
  requestId: z.string().nullish(),
});

export const itemTargetSummarySchema = z.object({
  userId: z.string(),
  username: z.string(),
  online: z.boolean(),
});

export const itemTransferTargetsSchema = z.object({
  type: z.literal('item_transfer_targets'),
  itemId: z.string(),
  targets: z.array(itemTargetSummarySchema),
});

export const itemHandTargetsSchema = z.object({
  type: z.literal('item_hand_targets'),
  itemId: z.string(),
  targets: z.array(itemTargetSummarySchema),
});

export const pianoControlSchema = z.object({
  unavailableMessage: z.string().optional(),
  id: z.string(), label: z.string(), shortcut: z.string(), tooltip: z.string(),
  recordingActions: z.array(z.enum(['toggle_record', 'playback', 'stop_playback', 'stop_record', 'demo', 'stop_demo'])).optional(),
  field: z.string().optional(), value: z.union([z.string(), z.number(), z.boolean()]).optional(), operation: z.enum(['previous', 'next']).optional(),
});

export const itemPianoStatusSchema = z.object({
  type: z.literal('item_piano_status'),
  sessionId: z.string().nullish(),
  itemId: z.string(),
  event: z.enum([
    'controls',
    'use_mode_entered',
    'record_started',
    'record_paused',
    'record_resumed',
    'record_stopped',
    'playback_started',
    'playback_stopped',
  ]),
  recordingState: z.enum(['idle', 'recording', 'paused', 'playback']).optional(),
  controls: z.array(z.unknown()).transform(rows => rows.flatMap(row => {
    const parsed = pianoControlSchema.safeParse(row);
    return parsed.success ? [parsed.data] : [];
  })).optional(),
});

export const elevatorPassengerSchema = z.object({
  type: z.literal('elevator_passenger'),
  itemId: z.string(), playerId: z.string(), event: z.enum(['entered', 'left']), message: z.string(),
});

export const elevatorPositionSchema = z.object({ type: z.literal('elevator_position'), itemId: z.string(), z: z.number().int() });

export const itemElevatorStatusSchema = z.object({
  type: z.literal('item_elevator_status'),
  itemId: z.string(),
  event: z.enum(['entered', 'moving', 'arrived', 'exited']),
  z: z.number().int(),
  message: z.string().optional(),
});

export const itemInteractionActionSchema = z.object({id:z.string(),data:z.record(z.string(),z.string()).default({})});

export const itemInteractionRowSchema = z.object({id:z.string(),label:z.string(),tooltip:z.string(),action:itemInteractionActionSchema,shortcut:z.string().default('')});

export const itemInteractionViewSchema = z.object({
  id:z.string(),kind:z.enum(['list','text','confirm']),title:z.string(),message:z.string().default(''),
  rows:z.array(itemInteractionRowSchema).default([]),commands:z.array(itemInteractionRowSchema).default([]),
  back:itemInteractionActionSchema.nullish(),refresh:itemInteractionActionSchema.nullish(),submit:itemInteractionActionSchema.nullish(),
  label:z.string().default('Text'),value:z.string().default(''),maxLength:z.number().int().min(1).max(10000).default(1000),submitLabel:z.string().default('Save'),
});

export type ItemInteractionView = z.infer<typeof itemInteractionViewSchema>;

export type ItemInteractionAction = z.infer<typeof itemInteractionActionSchema>;

export const itemSessionKindSchema = z.string().regex(/\S/).refine(kind => Array.from(kind).length <= 96);

export const itemInteractionResultSchema = z.object({
  sessionKind: itemSessionKindSchema,
  type:z.literal('item_interaction_result'),itemId:z.string(),requestId:z.string().nullish(),ok:z.boolean(),message:z.string().default(''),
  view:itemInteractionViewSchema.nullish(),close:z.boolean().default(false),sessionId:z.string().nullish(),
});

export const itemSessionClosedSchema = z.object({
  type: z.literal('item_session_closed'), itemId: z.string(), sessionId: z.string(),
  kind: itemSessionKindSchema, reason: z.string().default(''),
});

const ruleFieldSchema = z.record(z.string(), z.unknown());

export const itemRulesAuthoringResultSchema = z.object({
  type: z.literal('item_rules_authoring_result'),
  action: z.string(),
  requestId: z.string(),
  ok: z.boolean(),
  message: z.string().optional(),
  itemId: z.string(),
  revision: z.string().nullish(),
  rules: z.array(z.object({
    id: z.string(), enabled: z.boolean(), summary: z.string(), rule: z.record(z.string(), z.unknown()),
  })).nullish(),
  variables: z.array(z.object({
    declaration: z.record(z.string(), z.unknown()), field: ruleFieldSchema, value: z.unknown(),
  })).nullish(),
  kinds: z.array(z.object({
    kind: z.string(), role: z.enum(['trigger', 'condition', 'action']), label: z.string(), help: z.string(),
    fields: z.array(ruleFieldSchema),
  })).nullish(),
  trace: z.array(z.string()).nullish(),
  watching: z.boolean().optional(),
});

export type ItemRulesAuthoringResult = z.infer<typeof itemRulesAuthoringResultSchema>;

export const itemsMessages = [itemRulesAuthoringResultSchema, itemInteractionResultSchema, itemSessionClosedSchema, itemUpsertSchema, itemRemoveSchema, itemActionsResultSchema, itemActionResultSchema, itemTransferTargetsSchema, itemHandTargetsSchema, itemPianoStatusSchema, itemElevatorStatusSchema, elevatorPositionSchema, elevatorPassengerSchema] as const;

export type ItemsMessage = z.infer<(typeof itemsMessages)[number]>;
