import type { ItemPropertyChange } from '../itemPropertyEditor';
import { type IncomingMessage, type OutgoingMessage } from '../../network/protocol';
import { type WorldItem } from '../../state/gameState';
import type { GameMode, InterfaceState } from '../../state/interfaceState';
import { type CommandDescriptor, type ModeInput } from '../../input/commandTypes';
import type { AcousticMix } from '../../audio/acoustics';
import type { SpatialAudioPosition } from '../../audio/audioEngine';
import type { ConfirmationRequest } from '../../input/confirmationController';
import type { MobileTextEntry } from '../../input/mobileController';

/** Shared dependencies made available to all client item behavior modules. */
export type ItemBehaviorDeps = {
  state: {
    ui: Pick<InterfaceState, 'mode' | 'nicknameInput' | 'cursorPos'>;
    world: { items: ReadonlyMap<string, WorldItem>;
      peers: ReadonlyMap<string, { acousticZoneId: string }> };
    player: { id: string | null; x: number; y: number; z: number; acousticZoneId: string };
  };
  audio: {
    ensureContext: () => Promise<void>;
    context: AudioContext | null;
    getOutputDestinationNode: () => AudioNode | null;
    registerSpatialUpdater: (update: () => void) => () => void;
    resolveSpatialTransmission: (source: SpatialAudioPosition, listener: SpatialAudioPosition) => AcousticMix;
    sfxUiBlip: () => void;
    sfxUiCancel: () => void;
  };
  /** Validate against the installed server packet registry before sending. */
  signalingSend: (message: OutgoingMessage) => boolean;
  requestPropertyChange: (change: ItemPropertyChange) => void;
  updateStatus: (message: string) => void;
  openHelpViewer: (lines: string[], returnMode: GameMode) => void;
  withBase: (path: string) => string;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey: boolean) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
};

/** Item geometry that differs from the shared inclusive footprint. */
export type ItemGeometryHooks = {
  isOnFloor?: (item: WorldItem, z: number) => boolean | undefined;
  nearestFloor?: (item: WorldItem, z: number) => number | undefined;
};

/** Package declarations used for client item geometry and runtime behavior. */
export type ItemBehaviorPlugin = {
  id: string;
  order: number;
  modes?: readonly GameMode[];
  sessionKinds?: readonly string[];
  packets?: readonly IncomingMessage['type'][];
  commands?: readonly string[];
  geometry?: ItemGeometryHooks;
  formatPropertyEcho?: (previous: WorldItem, item: WorldItem, field: string, value: string) => string;
  create?: (deps: ItemBehaviorDeps) => ItemBehavior;
};

/** Optional per-item behavior hooks used by the client runtime. */
export type ItemBehavior = {
  onInit?: () => void | Promise<void>;
  onCleanup?: () => void;
  onUseResultMessage?: (message: IncomingMessage) => void;
  onActionResultStatus?: (message: Extract<IncomingMessage, { type: 'item_action_result' }>) => boolean;
  onPropertyPreviewChange?: (item: WorldItem, key: string, value: unknown) => void;
  onWorldUpdate?: () => void;
  handleModeInput?: (mode: GameMode, input: ModeInput) => boolean;
  handleModeKeyUp?: (mode: GameMode, input: Pick<ModeInput, 'code' | 'shiftKey'>) => boolean;
  releaseHeldKeys?: () => void;
  canOpenModeCommandPalette?: (mode: GameMode) => boolean;
  onModeCommandsOpen?: (mode: GameMode) => void;
  getModeKeyUpTarget?: (activeMode: GameMode, returnMode: GameMode) => GameMode | null;
  getModeCommands?: (mode: GameMode) => Array<CommandDescriptor & { run?: () => void }>;
  getTextEntry?: () => MobileTextEntry | null;
  runModeCommand?: (mode: GameMode, commandId: string) => boolean;
  onIncomingMessage?: (message: IncomingMessage) => boolean;
  onPeerLeft?: (senderId: string) => void;
};
