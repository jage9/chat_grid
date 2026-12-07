/** Chat wire schemas and decoder policies. */
import { z } from 'zod';

export const chatDeliveryPolicySchema = z.object({
  acknowledgementTimeoutMs: z.number().int().positive().max(2_147_483_647),
  acknowledgementTimeoutMessage: z.string().min(1),
});

export type ChatDeliveryPolicy = z.infer<typeof chatDeliveryPolicySchema>;

export const chatSubmitResultSchema = z.object({
  type: z.literal('chat_submit_result'),
  requestId: z.string(), ok: z.boolean(), message: z.string(),
  private: z.boolean(), action: z.boolean(),
});

export const chatMessageSchema = z.object({
  type: z.literal('chat_message'),
  message: z.string(),
  senderId: z.string().optional(),
  senderNickname: z.string().optional(),
  system: z.boolean().optional(),
  sound: z.literal('notify').optional(),
  action: z.boolean().optional(),
});

export const privateMessageSchema = z.object({
  type: z.literal('private_message'),
  direction: z.enum(['incoming', 'outgoing']),
  peerNickname: z.string(),
  message: z.string(),
});

export const chatMessages = [chatSubmitResultSchema, chatMessageSchema, privateMessageSchema] as const;

export type ChatMessage = z.infer<(typeof chatMessages)[number]>;
