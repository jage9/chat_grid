/** Effects wire schemas and decoder policies. */
import { z } from 'zod';
import { effectStageSchema } from './audio';

export const effectEditorResult = z.object({
  type: z.literal('effect_editor_result'), requestId: z.string(), ok: z.boolean(), message: z.string(),
  page: z.string(), title: z.string(), revision: z.string(), chain: z.array(effectStageSchema),
  rows: z.array(z.object({ id: z.string(), label: z.string(), tooltip: z.string(),
    contextActions: z.array(z.object({ id: z.string(), label: z.string(), tooltip: z.string(), page: z.string().optional(), action: z.string().optional() })).optional(),
    valueType: z.literal('number').optional(), displayValue: z.string().optional(),
    name: z.string().optional(), value: z.number().optional(), edit: z.string().optional(),
    range: z.object({ min: z.number(), max: z.number(), step: z.number() }).optional(),
    left: z.string().optional(), right: z.string().optional(), pageUp: z.string().optional(), pageDown: z.string().optional() })),
});

export const effectsMessages = [effectEditorResult] as const;

export type EffectsMessage = z.infer<(typeof effectsMessages)[number]>;
