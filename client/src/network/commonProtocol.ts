import { z } from 'zod';

export const actionMetadataSchema = z.object({
  id: z.string(),
  label: z.string(),
  tooltip: z.string().optional(),
});

export const effectStageSchema = z.object({
  effect: z.enum(['reverb', 'echo', 'flanger', 'low_pass', 'high_pass', 'distortion', 'tremolo', 'ring_modulation', 'wah', 'delay']),
  value: z.number(), amount: z.number(), bypass: z.boolean(),
});
