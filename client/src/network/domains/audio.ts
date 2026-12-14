/** audio wire schemas and decoder policies. */
import { z } from 'zod';

export const itemSoundPlaybackSchema = z.object({
  kind: z.enum(['recording', 'stream', 'playlist']),
  url: z.string().nullish(),
  entryKind: z.enum(['recording', 'stream']).nullish(),
  entryName: z.string().nullish(),
  gain: z.number().nonnegative().nullish(),
  sequence: z.number().int().positive().nullish(),
  actionRevision: z.number().int().positive().nullish(),
  elapsedMs: z.number().int().nonnegative(),
  duration: z.number().positive().nullish(),
  repeat: z.enum(['off', 'one', 'all']).nullish(),
  shuffle: z.boolean().nullish(),
});

export const effectStageSchema = z.object({
  effect: z.enum(['reverb', 'echo', 'flanger', 'low_pass', 'high_pass', 'distortion', 'tremolo', 'ring_modulation', 'wah', 'delay']),
  value: z.number(), amount: z.number(), bypass: z.boolean(),
});

export const audioPosition = z.object({ x: z.number().finite(), y: z.number().finite(), z: z.number().finite() });

const acousticSource = z.object({
  sourceEnvironmentId: z.string().nullish(), listenerEnvironmentId: z.string().nullish(),
  id: z.string(),
  gain: z.number().min(0).max(1),
  lowpassHz: z.number().min(20).max(20_000),
  barriers: z.array(z.object({
    soundTransmission: z.number().min(0).max(1),
    occlusionLowpassHz: z.number().min(20).max(20_000),
    strength: z.number().min(0).max(1),
    phase: z.object({
      id: z.number().int(), state: z.enum(['opening', 'arriving', 'closing']),
      elapsedMs: z.number().nonnegative(), durationMs: z.number().positive(),
    }).nullish(),
  })),
});

export const voiceAcousticsSchema = z.object({
  type: z.literal('voice_acoustics'),
  allowedListenerIds: z.array(z.string()),
  sources: z.array(acousticSource.extend({ position: audioPosition.optional() })),
});

export type VoiceAcousticSource = z.infer<typeof voiceAcousticsSchema>['sources'][number];

/** Where this listener hears each channel from, and what plays on it, from the grid. */
export const channelRoutesSchema = z.object({
  type: z.literal('channel_routes'),
  outputs: z.array(z.object({
    channelId: z.string(), sourceId: z.string().nullish(), inputId: z.string().nullish(), gain: z.number().min(0).max(1),
    localGain: z.number().min(0).max(1).optional(),
  })).default([]),
  inputs: z.array(z.object({
    channelId: z.string(), id: z.string(), kind: z.enum(['voice', 'media']),
    talkerId: z.string().nullish(), itemId: z.string().nullish(), gain: z.number().min(0).max(1),
  })).default([]),
});
export type ChannelRoutes = z.infer<typeof channelRoutesSchema>;

/** A rule's one-shot sound, played from a channel's outputs. */
export const channelSoundSchema = z.object({
  type: z.literal('channel_sound'), channelId: z.string(), inputId: z.string(), sound: z.string(), gain: z.number().min(0).nullish(),
});
export type ChannelSound = z.infer<typeof channelSoundSchema>;

export const worldAcousticsSchema = z.object({
  type: z.literal('world_acoustics'), reset: z.boolean(),
  listenerContext: z.object({ environmentId: z.string().nullish(),
    position: audioPosition.optional(),
  }).optional(),
  upserts: z.array(acousticSource.extend({
    ...audioPosition.shape, acousticZoneId: z.string(),
  })),
  removedIds: z.array(z.string()),
  preparedIds: z.array(z.string()).nullish(),
});

export type WorldAcousticsMessage = z.infer<typeof worldAcousticsSchema>;

const worldSoundAdmission = {
  ...audioPosition.shape,
  acousticZoneId: z.string().min(1),
  range: z.number().int().positive().optional(),
  sourceEnvironmentId: z.string().nullish(), listenerEnvironmentId: z.string().nullish(),
  playbackId: z.string().min(1).optional(),
  acousticAdmission: z.enum(['accepted', 'denied']).optional(),
  acousticPlan: worldAcousticsSchema.shape.upserts.element.nullish(),
};

export const worldSoundInterestResultSchema = z.object({
  type: z.literal('world_sound_interest_result'), playbackId: z.string(),
  action: z.enum(['begin', 'release']), accepted: z.boolean(),
});

export const itemUseSoundSchema = z.object({
  ...worldSoundAdmission,
  type: z.literal('item_use_sound'),
  itemId: z.string(),
  sound: z.string(),
  gain: z.number().nonnegative().optional(),
});

export const itemClockAnnounceSchema = z.object({
  ...worldSoundAdmission,
  type: z.literal('item_clock_announce'),
  itemId: z.string(),
  sounds: z.array(z.string()),
});

export const itemPianoNoteSchema = z.object({
  type: z.literal('item_piano_note'),
  itemId: z.string(),
  senderId: z.string(),
  keyId: z.string(),
  midi: z.number().int().min(0).max(127),
  on: z.boolean(),
  instrument: z.string(),
  voiceMode: z.enum(['mono', 'poly']),
  octave: z.number().int().min(-2).max(2),
  attack: z.number().int().min(0).max(100),
  decay: z.number().int().min(0).max(100),
  release: z.number().int().min(0).max(100),
  brightness: z.number().int().min(0).max(100),
  x: z.number().int(),
  y: z.number().int(),
  z: z.number().int(),
  emitRange: z.number().int().min(1),
});

export const worldSoundSchema = z.object({
  ...worldSoundAdmission,
  type: z.literal('world_sound'),
  sound: z.string(),
  doorOrientation: z.enum(['horizontal', 'vertical']).optional(),
  actorId: z.string().optional(), localFeedback: z.boolean().optional(), gain: z.number().nonnegative().optional(),
});

export const audioMessages = [worldAcousticsSchema, worldSoundInterestResultSchema, voiceAcousticsSchema, channelRoutesSchema, channelSoundSchema, itemUseSoundSchema, itemClockAnnounceSchema, itemPianoNoteSchema, worldSoundSchema] as const;

export type AudioMessage = z.infer<(typeof audioMessages)[number]>;
