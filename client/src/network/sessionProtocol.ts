import { z } from 'zod';
import { actionMetadataSchema } from './commonProtocol';

export const authRequiredSchema = z.object({
  type: z.literal('auth_required'),
  message: z.string(),
  gridName: z.string().optional(),
  welcomeMessage: z.string().optional(),
  serverVersion: z.string().optional(),
  authPolicy: z
    .object({
      usernameMinLength: z.number().int().positive(),
      usernameMaxLength: z.number().int().positive(),
      passwordMinLength: z.number().int().positive(),
      passwordMaxLength: z.number().int().positive(),
    })
    .optional(),
});

export const sessionReplacedSchema = z.object({
  type: z.literal('session_replaced'),
  message: z.string(),
});

export const authResultSchema = z.object({
  type: z.literal('auth_result'),
  ok: z.boolean(),
  message: z.string(),
  clearResumeHint: z.boolean().optional(),
  sessionToken: z.string().optional(),
  reconnectToken: z.string().optional(),
  username: z.string().optional(),
  role: z.string().optional(),
  voiceSendAllowed: z.boolean().optional(),
  adminMenuActions: z.array(actionMetadataSchema).optional(),
  nickname: z.string().optional(),
  authPolicy: z
    .object({
      usernameMinLength: z.number().int().positive(),
      usernameMaxLength: z.number().int().positive(),
      passwordMinLength: z.number().int().positive(),
      passwordMaxLength: z.number().int().positive(),
    })
    .optional(),
});

export const livekitTokenSchema = z.object({
  type: z.literal('livekit_token'),
  token: z.string().min(1),
  url: z.string().url(),
});

export const livekitUnavailableSchema = z.object({
  type: z.literal('livekit_unavailable'),
  message: z.string(),
});
