import type { ItemPropertyChange } from '../itemPropertyEditor';
import { type IncomingMessage, type OutgoingMessage } from '../../network/protocol';
import { type WorldItem } from '../../state/gameState';
import type { GameMode, InterfaceState } from '../../state/interfaceState';
import { type CommandDescriptor, type ModeInput } from '../../input/commandTypes';
import type { AcousticMix } from '../../audio/acoustics';
import type { AudioEngine, SpatialAudioPosition } from '../../audio/audioEngine';
import type { AudioPosition } from '../../audio/sourceRegistry';
import type { ConfirmationRequest } from '../../input/confirmationController';
import type { SoundPickerRequest } from '../../input/soundLibraryController';
import type { MobileTextEntry } from '../../input/mobileController';
import type { OptionSelectorRequest } from '../../input/optionSelector';
import type { WorldState } from '../../state/worldState';
import type { AudioAdmissionBounds } from './itemAudioIndex';
import type { AudioPreparation } from '../../audio/teleportTransition';

/** Shared dependencies made available to all client item behavior modules. */
export type ItemBehaviorDeps = {
  state: {
    ui: Pick<InterfaceState, 'mode' | 'nicknameInput' | 'cursorPos'>;
    world: Pick<WorldState, 'items' | 'peers' | 'subscribe'>;
    player: { id: string | null; x: number; y: number; z: number; acousticZoneId: string; elevatorItemId: string | null };
  };
  audio: Pick<AudioEngine, 'ensureContext' | 'context' | 'getOutputDestinationNode' | 'registerSpatialUpdater'
    | 'resolveSpatialTransmission' | 'sfxUiBlip' | 'sfxUiCancel'>;
  listener: () => SpatialAudioPosition;
  /** Sources the grid prepared for the active teleport, if one is running. */
  audioPreparation?: () => AudioPreparation | null;
  isSessionRunning: () => boolean;
  isItemAudioEnabled: () => boolean;
  resolveSoundUrl: (sound: string) => string;
  itemAcousticMix: (sourceId: string) => AcousticMix;
  refreshItemAudio: () => Promise<void>;
  updateWorldItem: (item: WorldItem) => void;
  occupyElevator: (itemId: string | null) => void;
  pushChatMessage: (message: string) => void;
  choices: {
    open: (request: OptionSelectorRequest) => void;
    close: (request: OptionSelectorRequest) => boolean;
    refresh: (active: OptionSelectorRequest, next: OptionSelectorRequest) => boolean;
  };
  /** Validate against the installed server packet registry before sending. */
  signalingSend: (message: OutgoingMessage) => boolean;
  requestPropertyChange: (change: ItemPropertyChange) => void;
  updateStatus: (message: string) => void;
  openHelpViewer: (lines: string[], returnMode: GameMode) => void;
  withBase: (path: string) => string;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
  openSoundPicker?: (request: SoundPickerRequest) => boolean;
  closeSoundPicker?: (request: SoundPickerRequest) => boolean;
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
  /** The package handles the item's ordinary playback source through a custom runtime. */
  ownsItemPlayback?: true;
  formatPropertyEcho?: (previous: WorldItem, item: WorldItem, field: string, value: string) => string;
  create?: (deps: ItemBehaviorDeps) => ItemBehavior;
};

export type ItemLocalAction = CommandDescriptor & { run: () => void };

/** Session-owned playback through the shared audio engine. */
export type ItemAudioBehavior = {
  layer: 'item' | 'media';
  runtime: {
    admissionBounds: (item: WorldItem) => AudioAdmissionBounds | undefined;
    activeItemIds: () => Iterable<string>;
    setLayerEnabled: (enabled: boolean) => void;
    /** Keep sources in range of the listener, and any the grid prepared for a teleport. */
    sync: (items: Iterable<WorldItem>, listener: AudioPosition, isCurrentItem: (item: WorldItem) => boolean, prepared?: (item: WorldItem) => boolean) => Promise<void>;
    updateSpatialAudio: (items: ReadonlyMap<string, WorldItem>, listener: AudioPosition) => void;
    cleanup: (itemId: string) => void;
    cleanupAll: () => void;
  };
};

/** Optional per-item behavior hooks used by the client runtime. */
export type ItemBehavior = {
  audio?: ItemAudioBehavior;
  onSpatialAudio?: (listener: SpatialAudioPosition) => void;
  getLocalItemActions?: (item: WorldItem) => ItemLocalAction[];
  onInit?: () => void | Promise<void>;
  onCleanup?: () => void;
  onItemRemoved?: (itemId: string) => void;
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
  onIncomingMessage?: (message: IncomingMessage) => boolean | Promise<boolean>;
  onPeerLeft?: (senderId: string) => void;
};
