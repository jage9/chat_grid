import { z } from 'zod';
import { builderFieldsSchema } from '../state/builderCatalog';

export const soundKindSchema = z.enum(['recording', 'stream', 'playlist']);
export type SoundKind = z.infer<typeof soundKindSchema>;
export type SoundPurpose = 'one-shot' | 'continuous' | 'ambiance' | 'manage';

export const soundResourceSchema = z.object({
  id: z.string(),
  name: z.string(),
  source: z.enum(['builtin', 'link', 'upload']),
  kind: soundKindSchema,
  url: z.string().nullish(),
  sourceUrl: z.string().nullish(),
  entries: z.array(z.object({
    url: z.string(),
    title: z.string(),
    kind: z.enum(['recording', 'stream']),
    duration: z.number().positive().nullish(),
  })).nullish(),
  warning: z.string().nullish(),
  canEdit: z.boolean().optional(),
  canRemove: z.boolean().optional(),
  useCount: z.number().int().nonnegative().optional(),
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
});
export type SoundLibraryResult = z.infer<typeof soundLibraryResultSchema>;

export const soundLibraryUpdateSchema = z.object({
  type: z.literal('sound_library_update'),
  sounds: z.array(soundResourceSchema),
});

export type SoundLibraryRequest = {
  type: 'sound_library';
  requestId: string;
  action: 'list' | 'add_link' | 'rename' | 'replace_link' | 'replace_all' | 'remove' | 'test'
    | 'begin_upload' | 'upload_chunk' | 'finish_upload' | 'cancel_upload';
  purpose?: SoundPurpose;
  soundId?: string;
  replacementId?: string;
  name?: string;
  url?: string;
  kind?: SoundKind;
  filename?: string;
  uploadId?: string;
  data?: string;
};
