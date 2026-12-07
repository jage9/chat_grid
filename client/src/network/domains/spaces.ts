/** spaces wire schemas and decoder policies. */
import { z } from 'zod';
import { builderProjectionSchema } from '../../state/builderCatalog';
import { effectStageSchema } from './audio';
import { actionMetadataSchema } from './common';

export const ambianceRegionSchema = z.object({
  effects: z.array(effectStageSchema).optional(),
  id: z.string(),
  name: z.string().min(1),
  soundId: z.string().min(1),
  floorZ: z.number().int(),
  startX: z.number().int(),
  startY: z.number().int(),
  endX: z.number().int(),
  endY: z.number().int(),
  volume: z.number().int().min(0).max(100),
  fadeDistance: z.number().finite().nonnegative(),
  sortKey: z.string().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const namedRegionSchema = z.object({
  id: z.string(),
  name: z.string().min(1),
  floorZ: z.number().int(),
  startX: z.number().int(),
  startY: z.number().int(),
  endX: z.number().int(),
  endY: z.number().int(),
  effects: z.array(effectStageSchema).optional(),
  environmentPriority: z.number().int().min(-1000).max(1000).optional(),
  editor: builderProjectionSchema.optional(),
  sortKey: z.string().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const travelatorSchema = namedRegionSchema.extend({
  secondsPerSquare: z.number().finite().positive().optional(),
});

export const travelatorDraftSchema = travelatorSchema.omit({ id: true, sortKey: true });

export type TravelatorDraft = z.infer<typeof travelatorDraftSchema>;

export const inclineSchema = z.object({
  id: z.string(),
  name: z.string().min(1),
  startX: z.number().int(),
  startY: z.number().int(),
  startZ: z.number().int(),
  direction: z.enum(['north', 'east', 'south', 'west']),
  length: z.number().int().nonnegative().max(1000),
  stepLengthTenths: z.number().int().min(0).max(100).optional(),
  heightChangeTenths: z.number().int().min(-1000).max(1000).refine((value) => value !== 0),
  travelTimeMs: z.number().int().min(100).max(1000).default(200),
  entryEnds: z.enum(['both', 'start', 'end', 'none']).optional(),
  sortKey: z.string().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const inclineDraftSchema = inclineSchema.omit({ id: true, sortKey: true, listEntry: true });

export type InclineDraft = z.infer<typeof inclineDraftSchema>;

export const ambianceTypeSchema = z.object({ id: z.string(), title: z.string(), url: z.string() });

export const platformSchema = z.object({
  id: z.string(), name: z.string().min(1),
  startX: z.number().int(), startY: z.number().int(), endX: z.number().int(), endY: z.number().int(), z: z.number().int(),
  footstepSet: z.string().min(1).optional(),
  teleportable: z.boolean().default(true),
  travelTimeMs: z.number().int().min(100).max(1000).default(200),
  effects: z.array(effectStageSchema).optional(),
  environmentPriority: z.number().int().min(-1000).max(1000).optional(),
  editor: builderProjectionSchema.optional(),
  sortKey: z.string().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const doorSchema = z.object({
  id: z.string(), offset: z.number().int().nonnegative(), title: z.string(),
  isOpen: z.boolean(), isLocked: z.boolean(), hasPin: z.boolean(),
  unlockMode: z.enum(['none','keypad']), keypadSides: z.enum(['negative','positive','both']),
  pinRequiredFor: z.enum(['unlock','lock','both']), unlockTimeoutSeconds: z.number().int().nonnegative(),
  revision: z.number().int(), unlockDeadlineMs: z.number().nullable().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const wallStructureSchema = z.object({
  doors: z.array(doorSchema).optional(),
  id: z.string(),
  floorZ: z.number().int(),
  startX: z.number().int(),
  startY: z.number().int(),
  orientation: z.enum(['horizontal', 'vertical']),
  length: z.number().int().positive(),
  title: z.string(),
  movementBlocked: z.boolean(),
  soundTransmission: z.number().min(0).max(1),
  occlusionLowpassHz: z.number().int().min(20).max(20_000),
  height: z.number().int().nonnegative(),
  preset: z.string(),
  contactSound: z.string(),
  sortKey: z.string().optional(),
  listEntry: actionMetadataSchema.nullish(),
  doorActions: z.array(actionMetadataSchema).nullish(),
});

export const structurePresetSchema = z.object({
  id: z.string(),
  title: z.string(),
  movementBlocked: z.boolean(),
  soundTransmission: z.number().min(0).max(1),
  occlusionLowpassHz: z.number().int().min(20).max(20_000),
  height: z.number().int().nonnegative(),
  contactSound: z.string(),
});
