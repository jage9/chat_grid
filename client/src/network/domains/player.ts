/** Player wire schemas and decoder policies. */
import { z } from 'zod';
import { audioPosition } from './audio';
import { contextActionDescriptorSchema, facingDegSchema } from './common';

export const movementPolicySchema = z.object({
  walkMs: z.number().int().min(100).max(1000),
  climbUpMs: z.number().int().min(100).max(1000),
  climbDownMs: z.number().int().min(100).max(1000),
});

export type MovementPolicy = z.infer<typeof movementPolicySchema>;

export const movementPolicyMessageSchema = movementPolicySchema.extend({ type: z.literal('movement_policy') });

export const updatePositionSchema = z.object({
  type: z.literal('update_position'),
  id: z.string(),
  userId: z.string().nullable().optional(),
  x: z.number().int(),
  y: z.number().int(),
  z: z.number().int(),
  facingDeg: facingDegSchema,
  acousticZoneId: z.string().min(1),
  ridingTravelatorId: z.string().nullable().optional(),
  travelatorId: z.string().nullable().optional(),
  movement: z.enum(['walk', 'travelator']).nullish(),
});

export const teleportTransitionSchema = z.object({
  type: z.literal('teleport_transition'),
  phase: z.enum(['start', 'arrive', 'complete', 'cancel']),
  x: z.number().int(),
  y: z.number().int(),
  z: z.number().int(),
  durationMs: z.number().int().positive(),
  style: z.enum(['fade', 'travel']).optional(),
  message: z.string().optional(),
  origin: z.object({ x: z.number().int(), y: z.number().int(), z: z.number().int() }).optional(),
});

export const teleportTargetResultSchema = z.object({
  type: z.literal('teleport_target_result'), ok: z.boolean(), message: z.string(), requestId: z.string().optional(),
});

export const worldReadoutEntrySchema = z.object({
  id: z.string(), label: z.string(), x: z.number().finite(), y: z.number().finite(), z: z.number().finite(),
  location: z.string(), direction: z.string(), carrying: z.string(), presence: z.string().optional(), landmark: z.string().optional(), parent: z.string().optional(), description: z.string(),
  actions: z.array(contextActionDescriptorSchema).optional(),
});

export const worldReadoutResultSchema = z.object({
  type: z.literal('world_readout_result'), requestId: z.string(),
  kind: z.enum(['location', 'users', 'items', 'people', 'held', 'landmarks']), entries: z.array(worldReadoutEntrySchema),
  text: z.string(), hasStructures: z.boolean(),
});

export const climbRefusedSchema = z.object({ type: z.literal('climb_refused'), message: z.string() });

export const locationArrivalSchema = z.object({
  type: z.literal('location_arrival'), x: z.number().int(), y: z.number().int(), z: z.number().int(),
  acousticZoneId: z.string(),
  entries: z.array(z.object({
    label: z.string(),
    navigation: z.object({ dx: z.number(), dy: z.number(), dz: z.number() }).optional(),
  })),
  hasItem: z.boolean(), hasUser: z.boolean(),
});

export const teleportCompleteSchema = z.object({
  type: z.literal('teleport_complete'),
  id: z.string(),
  x: z.number().int(),
  y: z.number().int(),
  z: z.number().int(),
  facingDeg: facingDegSchema,
  acousticZoneId: z.string().min(1),
});

export const updateNicknameSchema = z.object({
  type: z.literal('update_nickname'),
  id: z.string(),
  nickname: z.string().min(1),
});

export const locateResultSchema = z.object({
  type: z.literal('locate_result'),
  kind: z.enum(['user', 'item']),
  target: z.object({
    id: z.string(), x: z.number().int(), y: z.number().int(), z: z.number().int(),
    description: z.string(), position: audioPosition.nullish(),
  }).nullable(),
});

export const pongSchema = z.object({
  type: z.literal('pong'),
  clientSentAt: z.number().int(),
});

export const nicknameResultSchema = z.object({
  type: z.literal('nickname_result'),
  accepted: z.boolean(),
  requestedNickname: z.string(),
  effectiveNickname: z.string(),
  reason: z.string().optional(),
});

export type RemoteUser = {
  id: string;
  userId?: string | null;
  nickname: string;
  x: number;
  y: number;
  z: number;
  facingDeg: number;
  acousticZoneId: string;
};

export const playerMessages = [worldReadoutResultSchema, locationArrivalSchema, climbRefusedSchema, movementPolicyMessageSchema, updatePositionSchema, teleportTransitionSchema, teleportTargetResultSchema, teleportCompleteSchema, updateNicknameSchema, locateResultSchema, pongSchema, nicknameResultSchema] as const;

export type PlayerMessage = z.infer<(typeof playerMessages)[number]>;
