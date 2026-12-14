import { z } from 'zod';
import { audioMessages } from './domains/audio';
import { soundLibraryMessages } from './soundLibraryProtocol';
import { builderMessages } from './domains/builder';
import { commandsMessages } from './domains/commands';
import { effectsMessages } from './domains/effects';
import { playerMessages } from './domains/player';
import { itemsMessages } from './domains/items';
import { sessionMessages } from './domains/session';
import { chatMessages } from './domains/chat';
import { administrationMessages } from './domains/administration';

export { facingDegSchema, type RelativePropertyOperation, type FacingDeg, type CheckpointUi, type CommandAccess } from './domains/common';
export { commandMenuResultSchema, type TextCommand, gridSettingsResultSchema } from './domains/commands';
export { worldAcousticsSchema, type WorldAcousticsMessage, worldSoundInterestResultSchema, itemSoundPlaybackSchema, voiceAcousticsSchema, type VoiceAcousticSource, itemUseSoundSchema, itemClockAnnounceSchema, itemPianoNoteSchema, worldSoundSchema } from './domains/audio';
export { itemPlaybackActions, type ItemPlaybackAction, itemSchema, itemUpsertSchema, itemRemoveSchema, itemActionsResultSchema, itemActionResultSchema, itemTemplateResultSchema, itemTransferTargetsSchema, itemHandTargetsSchema, itemPianoStatusSchema, elevatorPassengerSchema, elevatorPositionSchema, elevatorStatusSchema, elevatorResultSchema, itemInteractionViewSchema, type ItemInteractionView, type ItemInteractionAction, itemInteractionResultSchema, itemSessionClosedSchema } from './domains/items';
export { ambianceRegionSchema, namedRegionSchema, travelatorSchema, travelatorDraftSchema, type TravelatorDraft, inclineSchema, inclineDraftSchema, type InclineDraft, elevatorSchema, elevatorTargetSchema, type ElevatorDraft, ambianceTypeSchema, platformSchema, doorSchema, wallStructureSchema } from './domains/spaces';
export { structureUpsertSchema, structureRemoveSchema, structureActionResultSchema, ambianceUpsertSchema, ambianceRemoveSchema, ambianceActionResultSchema, travelatorUpsertSchema, travelatorRemoveSchema, travelatorAuthoringResultSchema, travelatorActionResultSchema, inclineUpsertSchema, inclineRemoveSchema, inclineAuthoringResultSchema, inclineActionResultSchema, elevatorUpsertSchema, elevatorRemoveSchema, elevatorAuthoringResultSchema, elevatorActionResultSchema, regionUpsertSchema, platformUpsertSchema, platformRemoveSchema, platformActionResultSchema, regionRemoveSchema, regionActionResultSchema, type CheckpointSummary, type CheckpointPreview, builderAuthoringResultSchema, type DraftAuthoringRequest } from './domains/builder';
export { type ChatDeliveryPolicy, chatSubmitResultSchema, chatMessageSchema, privateMessageSchema } from './domains/chat';
export { movementPolicySchema, type MovementPolicy, movementPolicyMessageSchema, updatePositionSchema, teleportTransitionSchema, teleportTargetResultSchema, worldReadoutEntrySchema, worldReadoutResultSchema, climbRefusedSchema, locationArrivalSchema, teleportCompleteSchema, updateNicknameSchema, pongSchema, nicknameResultSchema, type RemoteUser } from './domains/player';
export { welcomeMessageSchema, authRequiredSchema, sessionReplacedSchema, authResultSchema, livekitTokenSchema, livekitUnavailableSchema, userLeftSchema, authPermissionsSchema, gridBrandingSchema } from './domains/session';
export { adminRolesListSchema, adminUsersListSchema, adminActionResultSchema } from './domains/administration';
export type { BuilderAuthoringPacket as BuilderAuthoring } from './generated/requests';
export type { DoorActionPacket as DoorAction } from './generated/requests';
export type { OutgoingMessage } from './generated/requests';

/** Each domain owns its decoder entries; this is the validated incoming envelope. */
export const incomingMessageSchema = z.discriminatedUnion('type', [
  ...audioMessages,
  ...soundLibraryMessages,
  ...builderMessages,
  ...commandsMessages,
  ...effectsMessages,
  ...playerMessages,
  ...itemsMessages,
  ...sessionMessages,
  ...chatMessages,
  ...administrationMessages,
]);

export type IncomingMessage = z.infer<typeof incomingMessageSchema>;
