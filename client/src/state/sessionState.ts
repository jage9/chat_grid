import type { BuilderCatalog } from './builderCatalog';
import type { CommandAccess, CheckpointUi } from '../network/protocol';
import type { IncomingMessage } from '../network/protocol';
export type TextPolicy = {
  nicknameMaxLength: number;
  nicknameInputMaxLength: number;
  messageMaxLength: number;
  composeMaxLength: number;
  lengthUnit: 'unicodeCodePoints';
};

/** Server session offers and metadata; device preferences and media handles have separate owners. */
export type SessionState = {
  textPolicy?: TextPolicy;
  userActions?: import('../input/optionSelector').OptionSelectorEntry[];
  serverCapabilities: string[];
  facingLabels?: Record<string, string>;
  commandAccess?: CommandAccess;
  builderCatalog: BuilderCatalog;
  checkpointUi?: CheckpointUi;
  running: boolean;
  isMuted: boolean;
};

export function createSessionState(): SessionState {
  return { serverCapabilities: [], builderCatalog: {}, running: false, isMuted: false };
}

type SessionProjection = Pick<SessionState, 'textPolicy' | 'userActions' | 'serverCapabilities'
  | 'facingLabels' | 'commandAccess' | 'builderCatalog' | 'checkpointUi'>;

/** A welcome replaces session metadata, clearing offers left over from a previous grid. */
export function replaceSessionProjection(state: SessionProjection, welcome: Extract<IncomingMessage, { type: 'welcome' }>): void {
  state.facingLabels = welcome.uiDefinitions?.facingLabels;
  state.commandAccess = welcome.uiDefinitions?.commandAccess;
  state.textPolicy = welcome.worldConfig?.textPolicy;
  state.builderCatalog = welcome.uiDefinitions?.builderCatalog ?? {};
  state.checkpointUi = welcome.uiDefinitions?.checkpointUi;
  state.userActions = welcome.uiDefinitions?.userActions;
  state.serverCapabilities = [...(welcome.serverInfo?.capabilities ?? [])];
}
