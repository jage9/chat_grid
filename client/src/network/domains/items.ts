/** Items wire schemas and decoder policies. */
import { z } from 'zod';
import { itemSoundPlaybackSchema } from './audio';
import { contextActionDescriptorSchema, interactionActionSchema } from './common';

export const itemPlaybackActions = ['next', 'previous', 'repeat', 'shuffle', 'random'] as const;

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
  quantity: z.number().int().positive().optional(),
  display: z.record(z.string(), z.string()).optional(),
  editorFields: z.array(z.object({ id: z.string(), value: z.unknown(), displayValue: z.string().optional(), metadata: z.record(z.string(), z.unknown()).optional() })).transform(rows =>
    rows.flatMap((row): Array<{ id: string; value: string | number | boolean; displayValue?: string; metadata?: Record<string, unknown> }> => {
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

export const itemInteractionActionSchema = interactionActionSchema;

export const itemActionsResultSchema = z.object({
  type: z.literal('item_actions_result'),
  requestId: z.string(),
  itemOrder: z.array(z.string()).optional(),
  defaultUseItemId: z.string().nullish(),
  items: z.record(z.string(), z.array(contextActionDescriptorSchema.extend({
    expectedRevision: z.number().int().positive().nullish(),
    management: z.boolean().optional(),
    executor: contextActionDescriptorSchema.shape.executor.nullish(),
  }))),
});

export const itemActionResultSchema = z.object({
  type: z.literal('item_action_result'),
  acceptedField: z.object({ id: z.string(), value: z.union([z.string(), z.number(), z.boolean()]), displayValue: z.string().optional() }).nullish(),
  ok: z.boolean(),
  action: z.enum(['add', 'duplicate', 'pickup', 'drop', 'delete', 'transfer', 'hand', 'use', 'secondary_use', 'playback', 'named_action', 'update']),
  message: z.string(),
  itemId: z.string().optional(),
  requestId: z.string().nullish(),
});

export const itemTemplateResultSchema = z.object({
  type: z.literal('item_template_result'),
  requestId: z.string(),
  action: z.enum(['export', 'preview', 'import']),
  ok: z.boolean(),
  message: z.string(),
  text: z.string().nullish(),
  itemId: z.string().nullish(),
  previewToken: z.string().nullish(),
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
  elevatorId: z.string(), playerId: z.string(), event: z.enum(['entered', 'left']), message: z.string(),
});

export const elevatorPositionSchema = z.object({ type: z.literal('elevator_position'), elevatorId: z.string(), x: z.number().int(), y: z.number().int(), z: z.number().int() });

export const elevatorStatusSchema = z.object({
  type: z.literal('elevator_status'),
  elevatorId: z.string(),
  event: z.enum(['entered', 'moving', 'arrived', 'exited', 'choose']),
  z: z.number().int(),
  message: z.string().nullish(),
});

export const elevatorResultSchema = z.object({
  type: z.literal('elevator_result'), ok: z.boolean(), message: z.string(), elevatorId: z.string().nullish(),
});

export const itemInteractionRowSchema = z.object({id:z.string(),label:z.string(),tooltip:z.string(),action:itemInteractionActionSchema,shortcut:z.string().default(''),adjust:itemInteractionActionSchema.nullish(),sound:z.object({purpose:z.enum(['one-shot','continuous']).default('one-shot'),value:z.string().default('')}).nullish(),
  field:z.object({valueType:z.string(),value:z.string().default(''),range:z.object({min:z.number(),max:z.number(),step:z.number().nullish()}).nullish(),options:z.array(z.object({id:z.string(),label:z.string(),tooltip:z.string().default('')})).default([])}).nullish(),
  // The entry's actions menu; Alt+Up and Alt+Down send its "up" and "down" entries.
  menu:z.array(z.object({id:z.string(),label:z.string(),tooltip:z.string(),action:itemInteractionActionSchema})).default([])});

export const itemInteractionViewSchema = z.object({
  id:z.string(),kind:z.enum(['list','text','confirm']),title:z.string(),message:z.string().default(''),focus:z.string().default(''),
  rows:z.array(itemInteractionRowSchema).default([]),commands:z.array(itemInteractionRowSchema).default([]),
  back:itemInteractionActionSchema.nullish(),refresh:itemInteractionActionSchema.nullish(),submit:itemInteractionActionSchema.nullish(),
  label:z.string().default('Text'),value:z.string().default(''),inserts:z.array(z.object({label:z.string(),value:z.string(),tooltip:z.string().default('')})).default([]),maxLength:z.number().int().min(1).max(10000).default(1000),submitLabel:z.string().default('Save'),
});

export type ItemInteractionView = z.infer<typeof itemInteractionViewSchema>;

export type ItemInteractionAction = z.infer<typeof itemInteractionActionSchema>;

export const itemSessionKindSchema = z.string().regex(/\S/).refine(kind => Array.from(kind).length <= 96);

export const itemInteractionResultSchema = z.object({
  sessionKind: itemSessionKindSchema,
  type:z.literal('item_interaction_result'),itemId:z.string(),requestId:z.string().nullish(),ok:z.boolean(),message:z.string().default(''),
  view:itemInteractionViewSchema.nullish(),close:z.boolean().default(false),sessionId:z.string().nullish(),
  recordMessage: z.boolean().optional(),
});

export const itemSessionClosedSchema = z.object({
  type: z.literal('item_session_closed'), itemId: z.string(), sessionId: z.string(),
  kind: itemSessionKindSchema, reason: z.string().default(''),
});



export const itemsMessages = [itemInteractionResultSchema, itemSessionClosedSchema, itemUpsertSchema, itemRemoveSchema, itemActionsResultSchema, itemActionResultSchema, itemTemplateResultSchema, itemTransferTargetsSchema, itemHandTargetsSchema, itemPianoStatusSchema, elevatorStatusSchema, elevatorResultSchema, elevatorPositionSchema, elevatorPassengerSchema] as const;

export type ItemsMessage = z.infer<(typeof itemsMessages)[number]>;
