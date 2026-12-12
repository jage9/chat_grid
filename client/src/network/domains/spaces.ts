/** spaces wire schemas and decoder policies. */
import { z } from 'zod';
import { builderProjectionSchema } from '../../state/builderCatalog';
import { effectStageSchema, itemSoundPlaybackSchema } from './audio';
import { actionMetadataSchema } from './common';

const coordinate = z.number().int().min(-1_000_000).max(1_000_000);
const volumeBoundsShape = {
  startX: coordinate, startY: coordinate, startZ: coordinate,
  endX: coordinate, endY: coordinate, endZ: coordinate,
};
const orderedVolume = (bounds: { startX: number; startY: number; startZ: number; endX: number; endY: number; endZ: number }) =>
  bounds.startX <= bounds.endX && bounds.startY <= bounds.endY && bounds.startZ <= bounds.endZ;

export const ambianceRegionSchema = z.object({
  effects: z.array(effectStageSchema).optional(),
  id: z.string(),
  name: z.string().min(1),
  soundId: z.string().min(1),
  soundPlayback: itemSoundPlaybackSchema.nullish(),
  ...volumeBoundsShape,
  volume: z.number().int().min(0).max(100),
  fadeDistance: z.number().finite().nonnegative(),
  listEntry: actionMetadataSchema.nullish(),
}).refine(orderedVolume, 'Volume endpoints must be ordered.');

export const namedRegionSchema = z.object({
  id: z.string(),
  name: z.string().min(1),
  ...volumeBoundsShape,
  effects: z.array(effectStageSchema).optional(),
  environmentPriority: z.number().int().min(-1000).max(1000).optional(),
  editor: builderProjectionSchema.optional(),
  listEntry: actionMetadataSchema.nullish(),
}).refine(orderedVolume, 'Volume endpoints must be ordered.');

/** A named audio routing destination, edited in World Builder. */
export const audioChannelSchema = z.object({
  id: z.string(),
  name: z.string().min(1),
  volume: z.number().int().min(0).max(100),
  regionOutput: z.enum(['none', 'named region', 'input region']),
  region: z.string(),
  outside: z.enum(['this floor', 'everywhere', 'nowhere']),
  editor: builderProjectionSchema.optional(),
  listEntry: actionMetadataSchema.nullish(),
});

export const travelatorSchema = z.object({
  id: z.string(), name: z.string().min(1), floorZ: z.number().int(),
  startX: z.number().int(), startY: z.number().int(), endX: z.number().int(), endY: z.number().int(),
  listEntry: actionMetadataSchema.nullish(),
  secondsPerSquare: z.number().finite().positive().optional(),
});

export const travelatorDraftSchema = travelatorSchema.omit({ id: true });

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
  listEntry: actionMetadataSchema.nullish(),
});

export const inclineDraftSchema = inclineSchema.omit({ id: true, listEntry: true });

export type InclineDraft = z.infer<typeof inclineDraftSchema>;

export const elevatorStopSchema = z.object({ id: z.string(), x: z.number().int(), y: z.number().int(), z: z.number().int() });

export const elevatorAcousticPhaseSchema = z.object({
  id: z.number().int(), state: z.enum(['opening', 'arriving', 'closing']),
  elapsedMs: z.number().int().nonnegative(), durationMs: z.number().positive(),
});

export const elevatorControlsSchema = z.object({ title: z.string(), autoOpen: z.boolean(), options: z.array(actionMetadataSchema) });

/** The car's current state; never saved. */
export const elevatorLiveSchema = z.object({
  state: z.enum(['idle', 'moving', 'opening', 'arriving', 'door_open', 'closing']).default('idle'),
  doorOpen: z.boolean().default(false),
  targetStopId: z.string().nullish(),
  requestedStopIds: z.array(z.string()).default([]),
  travelX: z.number().int().nullish(),
  travelY: z.number().int().nullish(),
  travelZ: z.number().int().nullish(),
  acousticPhase: elevatorAcousticPhaseSchema.nullish(),
  controls: elevatorControlsSchema.nullish(),
});

export const elevatorSchema = z.object({
  id: z.string(),
  name: z.string().min(1).default('Elevator'),
  stops: z.array(elevatorStopSchema).min(1),
  landingStopId: z.string(),
  soundPlayback: itemSoundPlaybackSchema.nullish(),
  outsideSoundPlayback: itemSoundPlaybackSchema.nullish(),
  emitSound: z.string().default(''),
  emitVolume: z.number().int().min(0).max(100).default(100),
  emitRange: z.number().int().min(1).max(20).default(15),
  outsideEmitSound: z.string().optional(),
  outsideEmitVolume: z.number().int().min(0).max(100).optional(),
  outsideEmitRange: z.number().int().min(1).max(20).optional(),
  outsideEmitSoundSpeed: z.number().finite().min(0).max(100).optional(),
  outsideEmitSoundTempo: z.number().finite().min(0).max(100).optional(),
  outsideEmitInitialDelay: z.number().finite().min(0).max(300).optional(),
  outsideEmitLoopDelay: z.number().finite().min(0).max(300).optional(),
  outsideEmitEffects: z.array(effectStageSchema).max(12).optional(),
  outsideDirectional: z.boolean().optional(),
  outsideFacing: z.number().finite().min(0).max(360).optional(),
  emitSoundSpeed: z.number().finite().default(50),
  emitSoundTempo: z.number().finite().default(50),
  emitInitialDelay: z.number().finite().default(0),
  emitLoopDelay: z.number().finite().default(0),
  emitEffects: z.array(effectStageSchema).default([]),
  directional: z.boolean().default(false),
  facing: z.number().finite().default(0),
  live: elevatorLiveSchema.nullish(),
  listEntry: actionMetadataSchema.nullish(),
});

/** The grid's preview of an elevator being authored; the web app only displays and returns it. */
export type ElevatorDraft = Record<string, unknown> & { name: string };

export const elevatorDraftSchema = z.record(z.string(), z.unknown()).transform(value => value as ElevatorDraft);

export const elevatorTargetSchema = z.object({ elevatorId: z.string(), label: z.string(), secondaryLabel: z.string() });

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
  listEntry: actionMetadataSchema.nullish(),
});

/** A doorway on one edge of a wall run, open only at its own elevation `z`. */
export const doorSchema = z.object({
  id: z.string(), offset: z.number().int().nonnegative(), z: coordinate, title: z.string(),
  isOpen: z.boolean(), isLocked: z.boolean(), hasPin: z.boolean(),
  unlockMode: z.enum(['none','keypad']), keypadSides: z.enum(['negative','positive','both']),
  pinRequiredFor: z.enum(['unlock','lock','both']), unlockTimeoutSeconds: z.number().int().nonnegative(),
  revision: z.number().int(), unlockDeadlineMs: z.number().nullable().optional(),
  listEntry: actionMetadataSchema.nullish(),
});

/** A wall run blocking every crossing between its inclusive bottom and top elevations. */
export const wallStructureSchema = z.object({
  doors: z.array(doorSchema).optional(),
  id: z.string(),
  startZ: coordinate,
  endZ: coordinate,
  startX: z.number().int(),
  startY: z.number().int(),
  orientation: z.enum(['horizontal', 'vertical']),
  length: z.number().int().positive(),
  title: z.string(),
  movementBlocked: z.boolean(),
  soundTransmission: z.number().min(0).max(1),
  occlusionLowpassHz: z.number().int().min(20).max(20_000),
  preset: z.string(),
  contactSound: z.string(),
  listEntry: actionMetadataSchema.nullish(),
  doorActions: z.array(actionMetadataSchema).nullish(),
}).refine((wall) => wall.startZ <= wall.endZ, 'Wall elevations must be ordered.');

export const structurePresetSchema = z.object({
  id: z.string(),
  title: z.string(),
  movementBlocked: z.boolean(),
  soundTransmission: z.number().min(0).max(1),
  occlusionLowpassHz: z.number().int().min(20).max(20_000),
  contactSound: z.string(),
});
