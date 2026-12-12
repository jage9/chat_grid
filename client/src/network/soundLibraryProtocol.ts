import { z } from 'zod';
import { builderFieldsSchema } from '../state/builderCatalog';
import type { SoundLibraryRequest } from './generated/requests';
import { clientActionExecutorSchema, contextActionDescriptorSchema } from './domains/common';
import { itemInteractionViewSchema } from './domains/items';

export const soundKindSchema = z.enum(['recording', 'stream', 'playlist']);
export type SoundKind = z.infer<typeof soundKindSchema>;
export type SoundPurpose = NonNullable<SoundLibraryRequest['purpose']>;

export const soundResourceSchema = z.object({
  id: z.string(),
  name: z.string(),
  source: z.enum(['builtin', 'link', 'upload', 'playlist']),
  kind: soundKindSchema,
  url: z.string().nullish(),
  sourceUrl: z.string().nullish(),
  entries: z.array(z.object({
    url: z.string(),
    title: z.string(),
    kind: z.enum(['recording', 'stream']),
    duration: z.number().positive().nullish(),
    gain: z.number().min(0).max(1).nullish(),
  })).nullish(),
  warning: z.string().nullish(),
  volume: z.number().int().min(0).max(100).optional(),
  canEdit: z.boolean().optional(),
  canRemove: z.boolean().optional(),
  useCount: z.number().int().nonnegative().optional(),
  eligibleCount: z.number().int().nonnegative().optional(),
});
export type SoundResource = z.infer<typeof soundResourceSchema>;

export const soundLibraryResultSchema = z.object({
  type: z.literal('sound_library_result'),
  requestId: z.string(),
  ok: z.boolean(),
  message: z.string(),
  sounds: z.array(soundResourceSchema).optional(),
  canAddLink: z.boolean().optional(),
  canUpload: z.boolean().optional(),
  maxUploadBytes: z.number().int().positive().optional(),
  fields: builderFieldsSchema.optional(),
  uploadId: z.string().nullish(),
  chunkBytes: z.number().int().positive().optional(),
  soundId: z.string().nullish(),
  actions: z.array(contextActionDescriptorSchema.extend({ source: z.enum(['sound', 'link', 'playlist']).optional() })).optional(),
  resourceActions: z.record(z.string(), z.array(contextActionDescriptorSchema)).optional(),
  view: itemInteractionViewSchema.nullish(),
  next: clientActionExecutorSchema.nullish(),
});
export type SoundLibraryResult = z.infer<typeof soundLibraryResultSchema>;

export const soundLibraryUpdateSchema = z.object({
  type: z.literal('sound_library_update'),
  sounds: z.array(soundResourceSchema),
});

export const soundLibraryMessages = [soundLibraryResultSchema, soundLibraryUpdateSchema] as const;
export type SoundLibraryMessage = z.infer<(typeof soundLibraryMessages)[number]>;
export type { SoundLibraryRequest };
