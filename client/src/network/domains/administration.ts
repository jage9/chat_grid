/** Administration wire schemas and decoder policies. */
import { z } from 'zod';
import { contextActionDescriptorSchema, contextActionExecutorSchema } from './common';

const roleEditorActionSchema = contextActionDescriptorSchema.extend({ enabled: z.boolean().nullish() });

export const adminRoleSummarySchema = z.object({
  id: z.number().int(),
  name: z.string(),
  isSystem: z.boolean(),
  userCount: z.number().int().nonnegative(),
  permissions: z.array(z.string()),
  executor: contextActionExecutorSchema.nullish(),
  editorActions: z.array(roleEditorActionSchema).default([]),
  replacementActions: z.array(contextActionDescriptorSchema).default([]),
});

export const adminRolesListSchema = z.object({
  type: z.literal('admin_roles_list'),
  requestId: z.string().optional(),
  userId: z.string().nullish(),
  roles: z.array(adminRoleSummarySchema),
  permissionKeys: z.array(z.string()),
  permissionTooltips: z.record(z.string(), z.string()).optional(),
  roleActions: z.object({
    add: contextActionDescriptorSchema.extend({ fieldLabel: z.string(), minLength: z.number().int().nonnegative(),
      maxLength: z.number().int().positive(), executor: contextActionExecutorSchema }).nullish(),
  }),
});

export const adminUsersListSchema = z.object({
  type: z.literal('admin_users_list'),
  requestId: z.string().optional(),
  operation: z.enum(['set_role', 'ban', 'unban', 'delete_account']).nullish(),
  users: z.array(
    z.object({
      id: z.string(),
      username: z.string(),
      role: z.string(),
      status: z.enum(['active', 'disabled']),
      label: z.string(),
      executor: contextActionExecutorSchema.nullish(),
      deleteConfirmation: z.object({ title: z.string(), choices: z.array(contextActionDescriptorSchema) }).nullish(),
      lastSeenAt: z.number().int().nonnegative(),
      online: z.boolean(),
    }),
  ),
});

export const adminActionResultSchema = z.object({
  type: z.literal('admin_action_result'),
  requestId: z.string().optional(),
  ok: z.boolean(),
  action: z.enum([
    'role_create',
    'role_update_permissions',
    'role_delete',
    'user_list',
    'user_set_role',
    'user_ban',
    'user_unban',
    'user_delete',
    'item_recover',
  ]),
  message: z.string(),
  permissionValue: z.object({ role: z.string(), permission: z.string(), enabled: z.boolean(), editorAction: roleEditorActionSchema.nullish() }).nullish(),
  /** A grid-authored list of choices opened from the Administration menu. */
  menu: z.object({ title: z.string(), choices: z.array(contextActionDescriptorSchema).min(1) }).nullish(),
});

export const administrationMessages = [adminRolesListSchema, adminUsersListSchema, adminActionResultSchema] as const;

export type AdministrationMessage = z.infer<(typeof administrationMessages)[number]>;
