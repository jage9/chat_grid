/** Session wire schemas and decoder policies. */
import { z } from 'zod';
import { doorActionTargetSchema } from '../../state/doorActions';
import { soundResourceSchema } from '../soundLibraryProtocol';
import { builderFieldsSchema } from '../../state/builderCatalog';
import { actionMetadataSchema, checkpointUiSchema, commandAccessSchema, contextActionDescriptorSchema, facingDegSchema } from './common';
import { itemSchema } from './items';
import { audioChannelSchema, ambianceRegionSchema, ambianceTypeSchema, elevatorSchema, elevatorTargetSchema, inclineSchema, namedRegionSchema, platformSchema, structurePresetSchema, travelatorSchema, wallStructureSchema } from './spaces';
import { chatDeliveryPolicySchema } from './chat';
import { movementPolicySchema } from './player';
import { itemControlType, omitUnknownItemControls } from './catalog';

const itemTemplateImportSchema = z.object({ label: z.string().min(1), tooltip: z.string(), maxLength: z.number().int().positive() });

export const welcomeMessageSchema = z.object({
  type: z.literal('welcome'),
  preflight: z.boolean().optional(),
  doorActions: z.array(doorActionTargetSchema).optional(),
  elevatorActions: z.array(elevatorTargetSchema).optional(),
  id: z.string(),
  player: z.object({
    id: z.string(),
    userId: z.string().nullable().optional(),
    nickname: z.string(),
    x: z.number().int(),
    y: z.number().int(),
    z: z.number().int(),
    facingDeg: facingDegSchema,
    acousticZoneId: z.string().min(1),
    ridingTravelatorId: z.string().nullable().optional(),
  }),
  users: z.array(
    z.object({
      id: z.string(),
      userId: z.string().nullable().optional(),
      nickname: z.string(),
      x: z.number().int(),
      y: z.number().int(),
      z: z.number().int(),
      facingDeg: facingDegSchema,
      acousticZoneId: z.string().min(1),
      ridingTravelatorId: z.string().nullable().optional(),
    }),
  ),
  items: z.array(itemSchema).optional(),
  structures: z.array(wallStructureSchema).optional(),
  ambiances: z.array(ambianceRegionSchema).optional(),
  regions: z.array(namedRegionSchema).optional(),
  channels: z.array(audioChannelSchema).optional(),
  travelators: z.array(travelatorSchema).optional(),
  inclines: z.array(inclineSchema).optional(),
  elevators: z.array(elevatorSchema).optional(),
  platforms: z.array(platformSchema).optional(),
  worldConfig: z
    .object({
      hearingRadius: z.number().positive().optional(),
      gridSize: z.number().int().positive(),
      textPolicy: z.object({
        nicknameMaxLength: z.number().int().positive(),
        nicknameInputMaxLength: z.number().int().positive(),
        messageMaxLength: z.number().int().positive(),
        composeMaxLength: z.number().int().positive(),
        lengthUnit: z.literal('unicodeCodePoints'),
      }).optional(),
      chatDeliveryPolicy: chatDeliveryPolicySchema.optional(),
      movementTickMs: z.number().int().positive().optional(),
      movementPolicy: movementPolicySchema.optional(),
      movementMaxStepsPerTick: z.number().int().positive().optional(),
      floors: z.array(
        z.object({
          id: z.string().min(1),
          name: z.string().min(1),
          z: z.number().int(),
        }),
      ),
      structurePresets: z.array(structurePresetSchema).optional(),
      ambianceTypes: z.array(ambianceTypeSchema).optional(),
      soundLibrary: z.array(soundResourceSchema).optional(),
      footstepSets: z.array(z.object({ id: z.string().min(1), title: z.string().min(1), urls: z.array(z.string().min(1)) })).optional(),
    })
    .optional(),
  serverInfo: z
    .object({
      instanceId: z.string(),
      capabilities: z.array(z.string()).optional(),
      serverVersion: z.string().optional(),
      clientVersion: z.string().optional(),
      minClientVersion: z.string().optional(),
      gridName: z.string().optional(),
      welcomeMessage: z.string().optional(),
      motd: z.string().optional(),
    })
    .optional(),
  auth: z
    .object({
      authenticated: z.boolean(),
      userId: z.string().nullable().optional(),
      username: z.string().nullable().optional(),
      role: z.string().nullable().optional(),
      voiceSendAllowed: z.boolean().optional(),
      adminMenuActions: z.array(contextActionDescriptorSchema).optional(),
      policy: z
        .object({
          usernameMinLength: z.number().int().positive(),
          usernameMaxLength: z.number().int().positive(),
          passwordMinLength: z.number().int().positive(),
          passwordMaxLength: z.number().int().positive(),
        })
        .optional(),
    })
    .optional(),
  uiDefinitions: z
    .object({
      itemTypeOrder: z.array(z.string().min(1)),
      itemPresets: z.array(z.object({ id: z.string(), label: z.string(), tooltip: z.string(), type: z.string().min(1) })).optional(),
      itemTemplateImport: itemTemplateImportSchema.optional(),
      facingLabels: z.record(z.string(), z.string()).optional(),
      commandAccess: commandAccessSchema.optional(),
      builderCatalog: z.record(z.string(), builderFieldsSchema).optional(),
      checkpointUi: checkpointUiSchema.optional(),
      itemTypes: z.array(
        z.preprocess(omitUnknownItemControls, z.object({
          type: z.string().min(1),
          label: z.string().optional(),
          tooltip: z.string().optional(),
          editableProperties: z.array(z.string()),
          interactionMetadata: z.object({
            secondaryUse: z.boolean().optional(),
            maxEntries: z.number().int().positive().optional(),
            maxMessageLength: z.number().int().positive().optional(),
          }).optional(),
          capabilities: z.array(z.string()).optional(),
          propertyMetadata: z
            .record(
              z.string(),
              z.object({
                valueType: itemControlType.optional(),
                label: z.string().optional(),
                tooltip: z.string().optional(),
                minLength: z.number().int().nonnegative().optional(),
                maxLength: z.number().int().positive().optional(),
                soundPurpose: z.enum(['one-shot', 'continuous']).optional(),
                inserts: z.array(z.object({ label: z.string(), value: z.string(), tooltip: z.string().optional() })).optional(),
                options: z.array(z.union([
                  z.string(),
                  z.object({ id: z.string(), label: z.string(), tooltip: z.string().optional() }),
                ])).optional(),
                visibleWhen: z.record(z.string(), z.union([z.string(), z.number(), z.boolean()])).optional(),
                range: z
                  .object({
                    min: z.number(),
                    max: z.number(),
                    step: z.number().optional(),
                  })
                  .optional(),
              }),
            )
            .optional(),
          globalProperties: z.record(z.string(), z.unknown()).optional(),
        })),
      ),
      adminMenu: z
        .object({
          actions: z.array(contextActionDescriptorSchema),
        })
        .optional(),
      commandMetadata: z
        .object({
          mainModeActions: z.array(actionMetadataSchema).optional(),
        })
        .optional(),
      itemManagement: z
        .object({
          actions: z.array(
            actionMetadataSchema.extend({
              anyPermission: z.string().optional(),
              ownPermission: z.string().optional(),
            }),
          ),
        })
        .optional(),
    })
    .optional(),
});

export const authRequiredSchema = z.object({
  type: z.literal('auth_required'),
  message: z.string(),
  gridName: z.string().optional(),
  welcomeMessage: z.string().optional(),
  serverVersion: z.string().optional(),
  clientVersion: z.string().optional(),
  minClientVersion: z.string().optional(),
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
  adminMenuActions: z.array(contextActionDescriptorSchema).optional(),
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

export const userLeftSchema = z.object({
  type: z.literal('user_left'),
  id: z.string(),
});

export const authPermissionsSchema = z.object({
  type: z.literal('auth_permissions'),
  role: z.string(),
  voiceSendAllowed: z.boolean(),
  commandAccess: commandAccessSchema.optional(),
  itemTemplateImport: itemTemplateImportSchema.nullish(),
  builderMenu: builderFieldsSchema.nullish(),
  checkpointUi: checkpointUiSchema.nullish(),
  adminMenuActions: z.array(contextActionDescriptorSchema).optional(),
});

export const worldRestoredSchema = z.object({
  type: z.literal('world_restored'), items: z.array(itemSchema), structures: z.array(wallStructureSchema),
  ambiances: z.array(ambianceRegionSchema), regions: z.array(namedRegionSchema), channels: z.array(audioChannelSchema).default([]),
  soundLibrary: z.array(soundResourceSchema).optional(),
  travelators: z.array(travelatorSchema).optional(),
  inclines: z.array(inclineSchema).optional(),
  elevators: z.array(elevatorSchema).optional(),
  platforms: z.array(platformSchema).optional(),
});

export const gridBrandingSchema = z.object({ type: z.literal('grid_branding'), gridName: z.string(), welcomeMessage: z.string() });

export const sessionMessages = [authRequiredSchema, gridBrandingSchema, authResultSchema, sessionReplacedSchema, welcomeMessageSchema, livekitTokenSchema, livekitUnavailableSchema, userLeftSchema, authPermissionsSchema, worldRestoredSchema] as const;

export type SessionMessage = z.infer<(typeof sessionMessages)[number]>;
