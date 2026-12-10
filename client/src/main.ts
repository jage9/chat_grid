import { createCoordinateEditor } from './input/coordinateEditor';
import { createLandmarkList } from './input/landmarkList';
import { createChatLog } from './ui/chatLog';
import { configureSourceOutputLayers, refreshSourceOutputLayers } from './audio/sourceOutput';
import { createAudioLayerPreferences } from './audio/audioLayerPreferences';
import { configureSourceEnvironments, type EnvironmentSelection } from './audio/environmentGraph';
import { EnvironmentProfiles } from './audio/environmentProfiles';
import { voiceAudioId } from './audio/worldAudioIdentity';
import { WorldAcousticStore } from './audio/worldAcoustics';
import './styles.css';
import { closeItemSessionUi } from './input/itemSessionLifecycle';
import { CLIMBING_KEYS, MOVEMENT_KEYS, WALKING_LETTERS } from './input/movement';
import { createMovementController } from './input/movementController';
import { TravelatorPresentation } from './input/travelatorMovement';
import motionAudio from '../../server/app/motion_audio.json';
import { PeerTravelatorAudio } from './audio/peerTravelatorAudio';
import { AudioEngine, type SpatialAudioPosition } from './audio/audioEngine';
import { createEffectEditor } from './input/effectEditor';
import { EffectPreview } from './audio/effectPreview';
import { getProxyUrlForMedia, shouldProxyExternalMediaUrl } from './audio/mediaUrl';
import { withAppBase as withBase } from './appPath';
import { AmbianceRuntime } from './audio/ambianceRuntime';
import { TeleportTransitionController, travelPosition, type AudioPreparation, type TeleportTravel } from './audio/teleportTransition';
import { WorldAudioRouter, WORLD_FOOTSTEP_GAIN } from './audio/worldAudio';
import {
  applyPastedText,
  applyTextInput,
  describeBackspaceDeletedCharacter,
  describeDeleteDeletedCharacter,
  describeCursorCharacter,
  describeCursorWordOrCharacter,
  mapTextInputKey,
  moveCursorWordLeft,
  moveCursorWordRight,
  shouldReplaceCurrentText,
} from './input/textInput';
import { formatCommandMenuLabel, type CommandDescriptor, type ModeInput } from './input/commandTypes';
import { insertAtCursor, insertCommands } from './input/textInserts';
import { createMainCommandMenu, runGridCommand, type MainPaletteCommand } from './input/mainModeCommands';
import { createCommandText } from './input/commandText';
import { createCommandComposeController } from './input/commandComposeController';
import { createDeviceSettingsDialog } from './input/deviceSettingsDialog';
import { createMicrophoneGainEditor } from './input/microphoneGainEditor';
import { climbCommand, resolveMainModeCommand, type MainModeCommand } from './input/mainCommandRouter';
import { dispatchModeInput } from './input/modeDispatcher';
import { createAdminController } from './input/adminController';
import { createGridSettingsController } from './input/gridSettingsController';
import { createDoorControls } from './input/doorControls';
import { createWorldBuilderController } from './input/worldBuilderController';
import { setupKeyboardInputHandlers } from './input/keyboardController';
import {
  setupMobileControls,
  type MobileCommand,
  type MobileController,
  type MobileTextEntry,
} from './input/mobileController';
import { createOptionSelector } from './input/optionSelector';
import { createSoundLibraryController } from './input/soundLibraryController';
import { createSoundCatalog } from './state/soundCatalog';
import { createConfirmationController } from './input/confirmationController';
import { formatSteppedNumber } from './input/numeric';
import { adjustPropertyValue, announcePropertyValue } from './input/propertyControls';
import { type IncomingMessage, type MovementPolicy, type OutgoingMessage, type TextCommand } from './network/protocol';
import { acceptWelcome } from './session/welcomeHandshake';
import { itemTitle } from './items/carriedItems';
import { createOnMessageHandler } from './network/messageHandlers';
import { SignalingClient } from './network/signalingClient';
import { nextHeartbeatState } from './network/reconnectPolicy';
import { CanvasRenderer } from './render/canvasRenderer';
import {
  GRID_SIZE,
  MOVE_COOLDOWN_MS,
  createInitialState,
  type StructurePreset,
  type PeerState,
  type WorldItem,
} from './state/gameState';
import type { GameMode } from './state/interfaceState';
import {
  applyServerItemUiDefinitions,
  getItemTypeSequence,
  getItemPresets,
  getEditableItemPropertyKeys,
  getInspectItemPropertyKeys,
  getItemPropertyOptionValues,
  getItemPropertyMetadata,
  itemPropertyLabel,
  getItemTypeTooltip,
  itemTypeLabel,
} from './items/itemRegistry';
import { createItemInteractionController } from './items/itemInteractionController';
import { bindSessionMenuAccess } from './input/sessionMenuAccess';
import { createItemPropertyEditor } from './items/itemPropertyEditor';
import { createMenuCursor } from './input/menuCursor';
import { createItemPropertyPresentation } from './items/itemPropertyPresentation';
import { ItemBehaviorRegistry } from './items/types/behaviorRegistry';
import { SettingsStore } from './settings/settingsStore';
import { VoiceMutePreferences } from './settings/voiceMutePreferences';
import { getItemActions, playlistAction } from './input/itemActions';
import { createItemActionRequests } from './items/itemActionRequests';
import { createWorldReadouts, presentArrival } from './input/worldReadouts';
import { getUserActions } from './input/userActions';
import { loadGridBranding } from './session/gridBranding';
import { clientUpdateTarget, type ReleaseInfo } from './session/releaseVersion';
import { createAuthController } from './session/authController';
import { createMicrophoneCapture } from './session/microphoneCapture';
import { runConnectFlow, runDisconnectFlow, type ConnectFlowDeps } from './session/connectionFlow';
import { RECONNECT_MAX_ATTEMPTS, runReconnectAttempts } from './session/reconnect';
import { MediaSession } from './session/mediaSession';
import { type AudioLayerState } from './types/audio';
import { setupUiHandlers as setupDomUiHandlers } from './ui/domBindings';
import { PeerManager } from './webrtc/peerManager';
import { createElevatorControls, createElevatorMessages } from './elevators/elevatorControls';
import { ElevatorAudio } from './elevators/elevatorAudio';

const MIC_CALIBRATION_DURATION_MS = 5000;
const MIC_CALIBRATION_SAMPLE_INTERVAL_MS = 50;
const MIC_CALIBRATION_MIN_GAIN = 0.5;
const MIC_CALIBRATION_MAX_GAIN = 4;
const MIC_CALIBRATION_TARGET_RMS = 0.12;
const MIC_CALIBRATION_ACTIVE_RMS_THRESHOLD = 0.003;
const MIC_INPUT_GAIN_SCALE_MULTIPLIER = 2;
const MIC_INPUT_GAIN_STEP = 0.05;
const MIC_GAIN_METADATA = {
  valueType: 'number',
  maxLength: 8,
  tooltip: 'Change how strongly the microphone is heard in voice chat.',
  range: { min: MIC_CALIBRATION_MIN_GAIN, max: MIC_CALIBRATION_MAX_GAIN, step: MIC_INPUT_GAIN_STEP },
};
const HEARTBEAT_INTERVAL_MS = 10_000;
const AUTH_POLICY_STORAGE_KEY = 'chgridAuthPolicy';

declare global {
  /** This bundle's web app build, fixed when it is compiled (see vite.config.ts). */
  const __CHGRID_CLIENT_BUILD__: string;
}

type Dom = {
  gridTitle: HTMLElement;
  connectionStatus: HTMLElement;
  appVersion: HTMLElement;
  loginView: HTMLElement;
  registerView: HTMLElement;
  authUsername: HTMLInputElement;
  authPassword: HTMLInputElement;
  registerUsername: HTMLInputElement;
  registerPassword: HTMLInputElement;
  registerPasswordConfirm: HTMLInputElement;
  registerEmail: HTMLInputElement;
  authPolicyHintRegister: HTMLParagraphElement;
  authSessionView: HTMLElement;
  authSessionText: HTMLParagraphElement;
  authModeSeparator: HTMLElement;
  showRegisterButton: HTMLButtonElement;
  helpSection: HTMLElement;
  helpToggle: HTMLButtonElement;
  updatesSection: HTMLElement;
  updatesToggle: HTMLButtonElement;
  updatesPanel: HTMLDivElement;
  connectButton: HTMLButtonElement;
  logoutButton: HTMLButtonElement;
  disconnectButton: HTMLButtonElement;
  focusGridButton: HTMLButtonElement;
  settingsButton: HTMLButtonElement;
  closeSettingsButton: HTMLButtonElement;
  settingsModal: HTMLDivElement;
  audioInputSelect: HTMLSelectElement;
  audioOutputSelect: HTMLSelectElement;
  audioInputCurrent: HTMLParagraphElement;
  audioOutputCurrent: HTMLParagraphElement;
  canvas: HTMLCanvasElement;
  status: HTMLDivElement;
  chatLog: HTMLElement;
  instructions: HTMLDivElement;
  mobileControls: HTMLElement;
  mobileControlsBody: HTMLElement;
  mobileControlsToggle: HTMLButtonElement;
  mobileControlsEnabled: HTMLInputElement;
  mobileUp: HTMLButtonElement;
  mobileDown: HTMLButtonElement;
  mobileLeft: HTMLButtonElement;
  mobileRight: HTMLButtonElement;
  mobileUse: HTMLButtonElement;
  mobileBack: HTMLButtonElement;
  mobileChat: HTMLButtonElement;
  mobileCommands: HTMLButtonElement;
  mobileMute: HTMLButtonElement;
  mobileCommandDialog: HTMLDialogElement;
  mobileSelectedUserRow: HTMLButtonElement;
  mobileCommandTitle: HTMLElement;
  mobileCommandList: HTMLElement;
  mobileCommandClose: HTMLButtonElement;
  mobileTextEntry: HTMLFormElement;
  mobileTextEntryLabel: HTMLLabelElement;
  mobileTextInput: HTMLInputElement;
  mobileTextSubmit: HTMLButtonElement;
  mobileTextCancel: HTMLButtonElement;
};

const dom: Dom = {
  gridTitle: requiredById('gridTitle'),
  connectionStatus: requiredById('connectionStatus'),
  appVersion: requiredById('appVersion'),
  loginView: requiredById('loginView'),
  registerView: requiredById('registerView'),
  authUsername: requiredById('authUsername'),
  authPassword: requiredById('authPassword'),
  registerUsername: requiredById('registerUsername'),
  registerPassword: requiredById('registerPassword'),
  registerPasswordConfirm: requiredById('registerPasswordConfirm'),
  registerEmail: requiredById('registerEmail'),
  authPolicyHintRegister: requiredById('authPolicyHintRegister'),
  authSessionView: requiredById('authSessionView'),
  authSessionText: requiredById('authSessionText'),
  authModeSeparator: requiredById('authModeSeparator'),
  showRegisterButton: requiredById('showRegisterButton'),
  helpSection: requiredById('helpSection'),
  helpToggle: requiredById('helpToggle'),
  updatesSection: requiredById('updatesSection'),
  updatesToggle: requiredById('updatesToggle'),
  updatesPanel: requiredById('updatesPanel'),
  connectButton: requiredById('connectButton'),
  logoutButton: requiredById('logoutButton'),
  disconnectButton: requiredById('disconnectButton'),
  focusGridButton: requiredById('focusGridButton'),
  settingsButton: requiredById('settingsButton'),
  closeSettingsButton: requiredById('closeSettingsButton'),
  settingsModal: requiredById('settingsModal'),
  audioInputSelect: requiredById('audioInputSelect'),
  audioOutputSelect: requiredById('audioOutputSelect'),
  audioInputCurrent: requiredById('audioInputCurrent'),
  audioOutputCurrent: requiredById('audioOutputCurrent'),
  canvas: requiredById('gameCanvas'),
  status: requiredById('status'),
  chatLog: requiredById('chatLog'),
  instructions: requiredById('instructions'),
  mobileControls: requiredById('mobileControls'),
  mobileControlsBody: requiredById('mobileControlsBody'),
  mobileControlsToggle: requiredById('mobileControlsToggle'),
  mobileControlsEnabled: requiredById('mobileControlsEnabled'),
  mobileUp: requiredById('mobileUp'),
  mobileDown: requiredById('mobileDown'),
  mobileLeft: requiredById('mobileLeft'),
  mobileRight: requiredById('mobileRight'),
  mobileUse: requiredById('mobileUse'),
  mobileBack: requiredById('mobileBack'),
  mobileChat: requiredById('mobileChat'),
  mobileCommands: requiredById('mobileCommands'),
  mobileMute: requiredById('mobileMute'),
  mobileCommandDialog: requiredById('mobileCommandDialog'),
  mobileSelectedUserRow: requiredById('mobileSelectedUserRow'),
  mobileCommandTitle: requiredById('mobileCommandTitle'),
  mobileCommandList: requiredById('mobileCommandList'),
  mobileCommandClose: requiredById('mobileCommandClose'),
  mobileTextEntry: requiredById('mobileTextEntry'),
  mobileTextEntryLabel: requiredById('mobileTextEntryLabel'),
  mobileTextInput: requiredById('mobileTextInput'),
  mobileTextSubmit: requiredById('mobileTextSubmit'),
  mobileTextCancel: requiredById('mobileTextCancel'),
};
const chatLog = createChatLog(dom.chatLog);

type ChangelogSection = {
  date: string;
  items: Array<string | { text: string; thanks: string }>;
};

type ChangelogData = {
  sections: ChangelogSection[];
};

type HelpItem = {
  keys: string;
  description: string;
};

type HelpSection = {
  title: string;
  items: HelpItem[];
};

type HelpData = {
  sections: HelpSection[];
};

/** Builds linearized help-view lines from sectioned help content. */
function buildHelpLines(help: HelpData): string[] {
  const lines: string[] = [];
  for (const section of help.sections) {
    lines.push(section.title);
    for (const item of section.items) {
      lines.push(`${item.keys}: ${item.description}`);
    }
  }
  return lines;
}

/** Announces standardized menu entry as `Title. First option.` */
function announceMenuEntry(title: string, firstOption: string): void {
  const trimmedTitle = title.trim();
  const trimmedOption = firstOption.trim();
  const titleSuffix = /[.!?]$/.test(trimmedTitle) ? '' : '.';
  const optionSuffix = /[.!?]$/.test(trimmedOption) ? '' : '.';
  updateStatus(`${trimmedTitle}${titleSuffix} ${trimmedOption}${optionSuffix}`);
  audio.sfxUiBlip();
}

// The build this bundle was compiled as, not version.js, which may be cached or newer.
const APP_VERSION = __CHGRID_CLIENT_BUILD__;
dom.appVersion.textContent = APP_VERSION
  ? `Another AI experiment with Jage. Version ${APP_VERSION}`
  : 'Another AI experiment with Jage. Version unknown';
const DEFAULT_GRID_NAME = 'Chat Grid';
const soundCatalog = createSoundCatalog();
const SYSTEM_SOUND_URLS = {
  logon: withBase('sounds/logon.ogg'),
  logout: withBase('sounds/logout.ogg'),
  notify: withBase('sounds/notify.ogg'),
} as const;
const AUTH_SESSION_COOKIE_SET_URL = withBase('auth/session/set');
const AUTH_SESSION_COOKIE_CLEAR_URL = withBase('auth/session/clear');
const AUTH_SESSION_COOKIE_CLIENT_HEADER = 'X-Chgrid-Auth-Client';
const ACTION_SOUND_URL = withBase('sounds/action.ogg');
const CHAT_SOUND_URL = withBase('sounds/chat.ogg');
const TRAVELATOR_SOUNDS = {
  slide: resolveIncomingSoundUrl(motionAudio.travelatorLoop),
};
const PRIVATE_SOUND_URL = withBase('sounds/private.ogg');
const TELEPORT_START_SOUND_URL = resolveIncomingSoundUrl(motionAudio.teleportStart);
const TELEPORT_START_GAIN = motionAudio.teleportStartGain;

const state = createInitialState();
const ui = state.ui;
const setReplaceTextOnNextType = (value: boolean) => { ui.replaceTextOnNextType = value; };
const renderer = new CanvasRenderer(dom.canvas);
const audio = new AudioEngine();
const settings = new SettingsStore();
const voiceMutes = new VoiceMutePreferences(settings);
let worldGridSize = GRID_SIZE;
let movementTickMs = MOVE_COOLDOWN_MS;
let movementPolicy: MovementPolicy | null = null;
let statusTimeout: number | null = null;
let lastAnnouncementText = '';
let lastAnnouncementAt = 0;
let chatHistoryGeneration = 0;
let activeGridName = DEFAULT_GRID_NAME;
let receivedGridBranding = false;
const messageBuffer: string[] = [];
let messageCursor = -1;
const worldAcousticStore = new WorldAcousticStore();
const environmentProfiles = new EnvironmentProfiles();
const voiceEnvironmentIds = new Map<string, EnvironmentSelection>();
configureSourceEnvironments((source, position) => {
  const anchor = source.acousticAnchorId ?? position?.acousticAnchorId;
  const selection = source.environmentMode === 'listener'
    ? { sourceEnvironmentId: worldAcousticStore.listenerEnvironmentId }
    : source.environmentSelection ?? (anchor ? worldAcousticStore.environmentIds(anchor) ?? voiceEnvironmentIds.get(anchor) : undefined);
  if (!selection) return {};
  return {
    source: environmentProfiles.get(selection.sourceEnvironmentId),
    listener: environmentProfiles.get(worldAcousticStore.listenerEnvironmentId),
  };
});
const audioLayerPreferences = createAudioLayerPreferences({ settings, apply: applyAudioLayerState });
configureSourceOutputLayers(audioLayerPreferences.isEnabled);
const travelatorPresentation = new TravelatorPresentation({
  position: () => state.player,
  startLoop: () => audio.startLoopingSample(TRAVELATOR_SOUNDS.slide, WORLD_FOOTSTEP_GAIN),
});

function resolveWorldAcousticMix(source: SpatialAudioPosition, _listener: SpatialAudioPosition) {
  return worldAcousticStore.mix(source.acousticAnchorId ?? '');
}

const ambianceRuntime = new AmbianceRuntime(audio, resolveWorldAcousticMix, (reference) => {
  const sound = soundCatalog.find(reference);
  if (!sound?.url || sound.kind === 'playlist') return undefined;
  return { id: sound.id, title: sound.name, url: resolveIncomingSoundUrl(reference), kind: sound.kind, volume: sound.volume };
});

const worldAudio = new WorldAudioRouter(
  audio,
  currentListener,
  () => audioLayerPreferences.isEnabled('world'),
  resolveWorldAcousticMix,
  {
    sendInterest: (playbackId, action) => signaling.send({ type: 'world_sound_interest', playbackId, action }),
    applyPlans: message => worldAcousticStore.apply(message),
  },
);
const peerTravelatorAudio = new PeerTravelatorAudio({
  startLoop: (source, listener) => audio.startLoopingSpatialSample(TRAVELATOR_SOUNDS.slide, source, listener, WORLD_FOOTSTEP_GAIN),
  canHear: (source, listener) => resolveWorldAcousticMix(source, listener).gain > 0,
});
let pendingEscapeDisconnect = false;
let mainHelpViewerLines: string[] = [];
let helpViewerLines: string[] = [];
let helpViewerIndex = 0;
let helpViewerReturnMode: GameMode = 'normal';
const commandPaletteCommands: Array<CommandDescriptor & { run: () => void | Promise<void> }> = [];
const commandPaletteNavigation = createMenuCursor();
const userListNavigation = createMenuCursor();
const itemListNavigation = createMenuCursor();
// Which list the item list mode shows: Shift+I's unheld items, or H's held items.
let itemListKind: 'items' | 'held' = 'items';
const addItemNavigation = createMenuCursor();
let commandPaletteReturnMode: GameMode = 'normal';
let commandPalettePeerId: string | undefined;
let commandPaletteItemId: string | undefined;
/** A palette list kept as opened rather than rebuilt from item or mode state: inserts, and U's named actions. */
let commandPaletteFixed: Array<CommandDescriptor & { run: () => void }> | undefined;
let mainCommandRows: Array<CommandDescriptor<MainPaletteCommand>> = [];
const mainCommandMenu = createMainCommandMenu(packet => signaling.send(packet));
const commandText = createCommandText(packet => signaling.send(packet), (id, prompt, targetId) => {
  if (!state.session.running || deviceSettings.isOpen() || ui.mode !== (targetId ? 'listUsers' : 'normal')) return;
  if (targetId && selectedReadoutId('users') !== targetId) return;
  commandCompose.open(id, prompt, targetId);
}, reason => { updateStatus(reason); audio.sfxUiCancel(); });

function requestNormalCommands(ready: () => void): boolean {
  const owner = state.player.id;
  const mode = ui.mode;
  if (!owner) return false;
  return mainCommandMenu.open({
    mainHelpAvailable: mainHelpViewerLines.length > 0,
    chatMessageCount: messageBuffer.length > 0,
  }, rows => {
    if (!state.session.running || state.player.id !== owner || ui.mode !== mode) return;
    mainCommandRows = rows;
    ready();
  });
}

function presentNormalCommands(): void {
  const commands = getAvailableCommandPaletteEntriesForMode('normal');
  commandPaletteCommands.splice(0, commandPaletteCommands.length, ...commands);
  commandPaletteNavigation.open(commands);
  if (!commands.length) {
    ui.mode = 'normal';
    updateStatus('No commands available.');
    audio.sfxUiCancel();
    return;
  }
  announceMenuEntry('Commands', formatCommandMenuLabel(commands[0]));
}
let heartbeatTimerId: number | null = null;
let heartbeatNextPingId = -1;
let heartbeatAwaitingPong = false;
let heartbeatMissedPongs = 0;
let reconnectInFlight = false;
let reconnectAbort: AbortController | null = null;
let connectionAbort: AbortController | null = null;
let activeServerInstanceId: string | null = null;
let reloadScheduledForVersionMismatch = false;
let peerListenGainByNickname = settings.loadPeerListenGains();
let activeTeleportLoopStop: (() => void) | null = null;
let activeTeleportLoopToken = 0;
let mobileControls: MobileController | null = null;
let activeTeleport: TeleportTravel | null = null;

const signalingProtocol = window.location.protocol === 'https:' ? 'wss' : 'ws';
const signalingUrl = `${signalingProtocol}://${window.location.host}${withBase('ws')}`;
const signaling = new SignalingClient(signalingUrl, handleSignalingStatus);
const localTextEditor = {
  state: ui,
  setReplace: setReplaceTextOnNextType,
  text: applyTextInputEdit,
};
const focusGrid = () => dom.canvas.focus({ preventScroll: true });
const commandCompose = createCommandComposeController({
  ...localTextEditor, focusGrid: () => { if (!deviceSettings.isOpen()) focusGrid(); },
  send: packet => signaling.send(packet),
  status: updateStatus,
  blip: () => audio.sfxUiBlip(),
  cancel: () => audio.sfxUiCancel(),
  confirm: () => audio.sfxUiConfirm(),
});
const microphoneGain = createMicrophoneGainEditor({
  ...localTextEditor, metadata: MIC_GAIN_METADATA,
  available: () => state.session.running && ui.mode === 'normal' && state.session.commandAccess?.openMicGainEdit === true && !deviceSettings.isOpen(),
  active: () => ui.mode === 'micGainEdit',
  enter: () => { ui.mode = 'micGainEdit'; focusGrid(); },
  leave: () => { ui.mode = 'normal'; if (!deviceSettings.isOpen()) focusGrid(); },
  ensureCapture: () => microphoneCapture.ensureForLocalUse(),
  releaseUnusedCapture: () => {
    if (!audio.isLoopbackEnabled() && !deviceSettings.isOpen() && !state.session.serverCapabilities.includes('livekit_voice')) stopLocalMedia();
  },
  getLoopback: () => audio.isLoopbackEnabled(),
  setLoopback: enabled => audio.setLoopbackEnabled(enabled),
  getGain: () => audio.getOutboundInputGain(),
  setGain: gain => audio.setOutboundInputGain(gain),
  persistGain: persistMicInputGain,
  status: updateStatus,
  cue: ok => ok ? audio.sfxUiBlip() : audio.sfxUiCancel(),
  confirm: () => audio.sfxUiConfirm(),
});

const peerManager = new PeerManager(audio, updateStatus, {
  isSessionRunning: () => state.session.running,
  requestToken: () => {
    if (state.session.serverCapabilities.includes('livekit_voice')) signaling.send({ type: 'livekit_token_request' });
  },
});

peerManager.setVoiceMuteResolver((peer) => voiceMutes.isMuted(state.world.peers.get(peer.id) ?? peer));

const teleportTransition = new TeleportTransitionController({
  setWorldTransitionGain: (gain, durationMs) => audio.setWorldTransitionGain(gain, durationMs),
  onStart: (destination) => {
    travelatorPresentation.cleanup();
    activeTeleport = destination.style === 'travel' ? {
      origin: destination.origin ?? { x: state.player.x, y: state.player.y, z: state.player.z },
      destination,
      durationMs: destination.durationMs, startedAtMs: performance.now(),
    } : null;
    stopTeleportLoopAudio();
    const token = ++activeTeleportLoopToken;
    ui.releaseKeys(MOVEMENT_KEYS);
    void audio.startLoopingSample(TELEPORT_START_SOUND_URL, TELEPORT_START_GAIN, { localFeedback: true }).then((stop) => {
      if (teleportTransition.isActive() && token === activeTeleportLoopToken) activeTeleportLoopStop = stop;
      else stop?.();
    });
    void refreshAudioSubscriptions(true);
  },
  onArrive: () => { void refreshAudioSubscriptions(true); },
  onComplete: (event) => {
    activeTeleport = null;
    worldAcousticStore.clearPrepared();
    stopTeleportLoopAudio();
    activeTeleportLoopToken += 1;
    void refreshAudioSubscriptions(true);
    if (event.message) updateStatus(event.message);
  },
  onCancel: (event) => {
    activeTeleport = null;
    worldAcousticStore.clearPrepared();
    stopTeleportLoopAudio();
    activeTeleportLoopToken += 1;
    void refreshAudioSubscriptions(true);
    updateStatus(event.message ?? 'Teleport cancelled.');
  },
});

const mediaSession = new MediaSession({
  isVoiceSendAllowed: () => authController.getVoiceSendAllowed(),
  isRunning: () => state.session.running,
  audio,
  peerManager,
  settings,
  dom,
  updateStatus,
  micCalibrationDurationMs: MIC_CALIBRATION_DURATION_MS,
  micCalibrationSampleIntervalMs: MIC_CALIBRATION_SAMPLE_INTERVAL_MS,
  micCalibrationMinGain: MIC_CALIBRATION_MIN_GAIN,
  micCalibrationMaxGain: MIC_CALIBRATION_MAX_GAIN,
  micCalibrationTargetRms: MIC_CALIBRATION_TARGET_RMS,
  micCalibrationActiveRmsThreshold: MIC_CALIBRATION_ACTIVE_RMS_THRESHOLD,
  micInputGainScaleMultiplier: MIC_INPUT_GAIN_SCALE_MULTIPLIER,
  micInputGainStep: MIC_INPUT_GAIN_STEP,
});
const microphoneCapture = createMicrophoneCapture({
  isRunning: () => state.session.running,
  isVoiceConfigured: () => state.session.serverCapabilities.includes('livekit_voice'),
  isVoiceSendAllowed: () => authController.getVoiceSendAllowed(),
  hasCapture: () => mediaSession.getOutboundStream() !== null,
  preferredInputDeviceId: () => mediaSession.getPreferredInputDeviceId(),
  checkPermission: checkMicPermission,
  startCapture: (deviceId) => mediaSession.setupLocalMedia(deviceId),
  stopCapture: () => mediaSession.stopLocalMedia(),
  onPermissionRequired: () => setConnectionStatus('Microphone access is required.'),
  onFailure: (error) => {
    console.error(error);
    setConnectionStatus(describeMediaError(error));
  },
});

const itemBehaviorRegistry = new ItemBehaviorRegistry({
  state,
  audio,
  listener: currentListener,
  audioPreparation: teleportAudioPreparation,
  isSessionRunning: () => state.session.running,
  isItemAudioEnabled: () => audioLayerPreferences.isEnabled('item'),
  resolveSoundUrl: resolveIncomingSoundUrl,
  itemAcousticMix: id => worldAcousticStore.mix(id),
  refreshItemAudio: () => refreshAudioSubscriptions(true),
  signalingSend: (message) => signaling.sendRegistered(message),
  requestPropertyChange: (change) => itemPropertyEditor.requestPropertyChange(change),
  updateStatus,
  openHelpViewer: (lines, returnMode) => openHelpViewer(lines, returnMode),
  withBase,
  confirm: (request) => confirmationController.open(request),
  closeConfirmation: (request) => confirmationController.close(request),
  openSoundPicker: (request) => {
    if (!state.session.serverCapabilities.includes('sound_library')) return false;
    soundLibrary.open(request);
    return true;
  },
  closeSoundPicker: (request) => soundLibrary.close(request),
  applyTextInputEdit,
  setReplaceTextOnNextType,
});

const elevatorControls = createElevatorControls({
  state,
  choose: request => optionSelector.open(request),
  closeChoice: request => optionSelector.close(request),
  refreshChoice: (active, next) => optionSelector.refresh(active, next),
  send: message => signaling.sendRegistered(message),
  updateStatus,
});

const elevatorAudio = new ElevatorAudio({
  audio,
  resolveSoundUrl: resolveIncomingSoundUrl,
  librarySoundUrl: reference => soundCatalog.url(reference),
  acousticMix: id => worldAcousticStore.mix(id),
  elevators: () => state.world.elevators,
  occupiedElevatorId: () => state.player.elevatorId,
});
audio.registerSpatialUpdater(listener => elevatorAudio.updateSpatialAudio(listener));
state.world.subscribe(change => {
  if (change.kind === 'replace') elevatorAudio.cleanupAll();
  if (change.kind !== 'replace' && change.collection !== 'elevators') return;
  elevatorControls.reconcile();
  if (state.session.running) void elevatorAudio.sync(currentListener());
});

const handleElevatorMessage = createElevatorMessages({
  state, controls: elevatorControls, updateStatus, pushChatMessage,
  cancel: () => audio.sfxUiCancel(), refreshAudio: () => refreshAudioSubscriptions(true),
});

audio.setOutputMode(settings.loadOutputMode());
audio.setSpatialMode(settings.loadSpatialMode());

audio.setVoiceEffects(settings.loadVoiceEffects());
audio.setVoiceLayerEnabled(audioLayerPreferences.isEnabled('voice'));
loadMicInputGain();
loadMasterVolume();
void loadHelp();
void itemBehaviorRegistry.initialize();
void loadChangelog();

function applyGridName(gridName: string | null | undefined): void {
  receivedGridBranding = true;
  const nextGridName = String(gridName ?? '').trim() || DEFAULT_GRID_NAME;
  activeGridName = nextGridName;
  document.title = nextGridName;
  dom.gridTitle.textContent = nextGridName;
  dom.focusGridButton.textContent = nextGridName;
  dom.canvas.setAttribute('aria-label', `${nextGridName}, press question mark for help.`);
}

/** Fetches a required DOM element and casts it to the requested element type. */
function requiredById<T extends HTMLElement>(id: string): T {
  const found = document.getElementById(id);
  if (!found) {
    throw new Error(`Missing element: ${id}`);
  }
  return found as T;
}

const itemPropertyPresentation = createItemPropertyPresentation();
const getItemPropertyValue = itemPropertyPresentation.getItemPropertyValue;
const isItemPropertyEditable = itemPropertyPresentation.isItemPropertyEditable;
const describeItemPropertyHelp = itemPropertyPresentation.describeItemPropertyHelp;
const authController = createAuthController({
  dom,
  authPolicyStorageKey: AUTH_POLICY_STORAGE_KEY,
  authSessionCookieSetUrl: AUTH_SESSION_COOKIE_SET_URL,
  authSessionCookieClearUrl: AUTH_SESSION_COOKIE_CLEAR_URL,
  authSessionCookieClientHeader: AUTH_SESSION_COOKIE_CLIENT_HEADER,
  initialAuthUsername: settings.loadAuthUsername(),
  isRunning: () => state.session.running,
  isVoiceConfigured: () => state.session.serverCapabilities.includes('livekit_voice'),
  isConnecting: () => mediaSession.isConnecting(),
  setConnecting: (value) => mediaSession.setConnecting(value),
  onVoiceGrant: () => mediaSession.applyMicrophonePolicy(),
  signalingSend: (message) => signaling.send(message),
  disconnect,
  saveAuthUsername: (username) => {
    settings.saveAuthUsername(username);
  },
  setConnectionStatus,
  updateStatus,
  pushChatMessage,
  clearChatHistory: () => {
    commandCompose.reset();
    messageBuffer.length = 0;
    messageCursor = -1;
    chatHistoryGeneration += 1;
    lastAnnouncementText = '';
    lastAnnouncementAt = 0;
    ui.setDraft('');
    dom.status.textContent = '';
    chatLog.reset();
  },
  onServerAdminMenuActions: (actions) => {
    // Grid settings closes itself first so a withdrawn grant is announced
    // before the admin menu reconciles the remaining actions.
    gridSettingsController.setAvailable(actions?.some(action => action.id === 'grid_settings') ?? false);
    adminController.setServerAdminMenuActions(actions);
  },
});
const adminController = createAdminController({
  openGridSettings: () => gridSettingsController.open(),
  state: ui,
  signalingSend: (message) => signaling.send(message),
  announceMenuEntry,
  updateStatus,
  sfxUiBlip: () => audio.sfxUiBlip(),
  sfxUiCancel: () => audio.sfxUiCancel(),
  applyTextInputEdit,
  setReplaceTextOnNextType,
});
const coordinateEditor = createCoordinateEditor({
  state: ui, status: updateStatus, blip: () => audio.sfxUiBlip(), cancel: () => audio.sfxUiCancel(),
  focus: () => dom.canvas.focus({ preventScroll: true }), applyTextInputEdit,
  setReplaceTextOnNextType,
});
const gridSettingsController = createGridSettingsController({
  openCoordinates: request => coordinateEditor.open(request),
  closeCoordinates: request => coordinateEditor.close(request),
  state: ui, send: message => signaling.send(message), status: updateStatus,
  blip: () => audio.sfxUiBlip(),
  cue: success => { if (success) audio.sfxUiBlip(); else audio.sfxUiCancel(); },
  back: announce => adminController.openAdminMenu(announce), applyTextInputEdit,
  focusGrid: () => dom.canvas.focus({ preventScroll: true }),
  setReplaceTextOnNextType,
});
/** The grid presents an item's rules as an ordinary item interaction. */
function openItemRules(itemId: string): void {
  itemBehaviorRegistry.openInteraction(itemId, { id: 'rules.list', data: { fresh: '1' } });
}
/** Variables is the same editor's own screen, opened directly from the item's actions. */
function openItemVariables(itemId: string): void {
  itemBehaviorRegistry.openInteraction(itemId, { id: 'rules.variables', data: { fresh: '1' } });
}
const effectPreview = new EffectPreview(audio, updateStatus);
let previewingMicrophone = false;
const effectEditor = createEffectEditor({
  enter: () => { ui.mode = 'effectSelect'; },
  active: () => ui.mode === 'effectSelect' || (ui.mode === 'commandPalette' && commandPaletteReturnMode === 'effectSelect'),
  text: { state: ui, applyTextInputEdit, setReplaceTextOnNextType },
  send: packet => signaling.send(packet), status: updateStatus, blip: () => audio.sfxUiBlip(), cancel: () => audio.sfxUiCancel(),
  voice: () => audio.getVoiceEffects(),
  quickActive: () => ui.mode === 'normal',
  voiceAdjusted: atDefault => audio.sfxEffectLevel(atDefault),
  applyVoice: (chain, index) => { audio.setVoiceEffects(chain, index); settings.saveVoiceEffects(chain); },
  preview: (target, id, chain) => {
    if (target === 'voice') {
      if (previewingMicrophone) { audio.setLoopbackEnabled(false); previewingMicrophone = false; updateStatus('Preview stopped.'); }
      else if (audio.isLoopbackEnabled()) updateStatus('Microphone monitor is already on.');
      else if (mediaSession.getOutboundStream()) { audio.setLoopbackEnabled(true); previewingMicrophone = true; updateStatus('Microphone preview on.'); }
      else updateStatus('Enable the microphone to preview voice effects.');
      return;
    }
    const item = state.world.items.get(id);
    const ambiance = state.world.ambiances.get(id);
    const elevator = state.world.elevators.get(id);
    const url = target === 'elevator' ? resolveIncomingSoundUrl(soundCatalog.url(elevator?.emitSound ?? ''))
      : target === 'platform' || target === 'region' ? resolveIncomingSoundUrl('/sounds/roll.ogg') : target === 'item'
      ? resolveIncomingSoundUrl(String(item?.soundPlayback?.url ?? item?.params.emitSound ?? item?.emitSound ?? ''))
      : ambianceRuntime.soundType(ambiance?.soundId ?? '')?.url;
    void effectPreview.toggle(url ?? '', chain);
  },
  updatePreview: chain => effectPreview.update(chain),
  stopPreview: () => { effectPreview.stop(); if (previewingMicrophone) audio.setLoopbackEnabled(false); previewingMicrophone = false; },
});
const optionSelector = createOptionSelector({
  state: ui,
  announceMenuEntry,
  updateStatus,
  blip: () => audio.sfxUiBlip(),
  cancel: () => audio.sfxUiCancel(),
});
const soundLibrary = createSoundLibraryController({
  state: ui, status: updateStatus, announce: announceMenuEntry, focus: () => dom.canvas.focus(),
  applyTextInputEdit, setReplaceTextOnNextType,
  confirm: request => confirmationController.open(request),
  closeConfirmation: request => confirmationController.close(request),
  send: message => signaling.send(message),
  url: resolveIncomingSoundUrl,
  blip: () => audio.sfxUiBlip(),
  cue: ok => { if (ok) audio.sfxUiConfirm(); else audio.sfxUiCancel(); },
  createPreview: (url, signal, gain) => audio.createUiMedia(url, { preload: 'metadata', signal, gain }),
});
const confirmationController = createConfirmationController({
  state: ui,
  announceMenuEntry,
  updateStatus,
  blip: () => audio.sfxUiBlip(),
  cancel: () => audio.sfxUiCancel(),
});
const doorControls = createDoorControls({
  sendBuilder: (packet) => signaling.send(packet),
  getFields: () => state.session.builderCatalog.door ?? [],
  blip: () => audio.sfxUiBlip(),
  textState: ui,
  applyTextInputEdit,
  setReplaceTextOnNextType,
  getMode: () => ui.mode,
  setMode: (mode) => { ui.mode = mode; },
  getWall: (id) => state.world.structures.get(id),
  send: (message) => signaling.send(message),
  choose: (request): void => worldBuilderController.openOptionSelector(request),
  closeChoice: (request) => optionSelector.close(request),
  confirm: (request): void => worldBuilderController.openConfirmation(request),
  closeConfirmation: request => confirmationController.close(request),
  status: updateStatus, normal: () => { ui.mode = 'normal'; },
  focusGrid: () => dom.canvas.focus(),
  cue: (success) => success ? audio.sfxUiConfirm() : audio.sfxUiCancel(),
  keypadSound: (name) => audio.playSample(resolveIncomingSoundUrl(`/sounds/${name}.ogg`), 1, 0, true),
});
const worldBuilderController = createWorldBuilderController({
  openEffects: (id, back) => effectEditor.open('ambiance', id, back),
  openEnvironmentEffects: (target, id, back) => effectEditor.open(target, id, back),
  editDoors: doorControls.edit,
  state,
  send: (message) => signaling.send(message),
  updateStatus,
  announceMenuEntry,
  blip: () => audio.sfxUiBlip(),
  confirm: () => audio.sfxUiConfirm(),
  cancel: () => audio.sfxUiCancel(),
  applyTextInputEdit,
  setReplaceTextOnNextType,
  openOptionSelector: (request) => optionSelector.open(request),
  openSoundPicker: (request) => {
    soundLibrary.open(request);
    return true;
  },
  closeSoundPicker: (request) => soundLibrary.close(request),
  openConfirmation: (request) => confirmationController.open(request),
  closeOptionSelector: (request) => optionSelector.close(request),
  closeConfirmation: (request) => confirmationController.close(request),
  closeBuilderDoorSettings: () => doorControls.closeBuilderSettings(),
});
const itemActionRequests = createItemActionRequests({
  send: (packet) => signaling.send(packet),
  context: () => `${ui.mode}:${state.player.id}`,
  status: updateStatus,
});
const worldReadouts = createWorldReadouts({
  send: (packet) => signaling.send(packet),
  context: () => `${ui.mode}:${state.player.id}:${state.session.running}`,
});
const landmarkList = createLandmarkList({
  readouts: worldReadouts,
  updateStatus,
  announceMenuEntry: (menu, entry) => announceMenuEntry(menu, entry),
  blip: () => audio.sfxUiBlip(),
  cancelSound: () => audio.sfxUiCancel(),
  setMode: mode => { ui.mode = mode; },
  editLandmark: (kind, id, parent) => worldBuilderController.editLandmark(kind, id, parent),
});
const itemInteractionController = createItemInteractionController({
  onBeginProperties: () => itemPropertyEditor.reset(),
  state,
  signalingSend: (message) => signaling.send(message),
  announceMenuEntry,
  updateStatus,
  sfxUiBlip: () => audio.sfxUiBlip(),
  sfxUiCancel: () => audio.sfxUiCancel(),
  getActions: itemActionRequests.get,
  requestActions: (itemId, apply) => itemActionRequests.request(itemId, false, apply),
  itemLabel,
  getEditableItemPropertyKeys,
  getInspectItemPropertyKeys,
  getItemPropertyValue,
  itemPropertyLabel,
  useItem: (item) => useItem(item),
  pickupDropItem,
  openRules: item => openItemRules(item.id),
  openVariables: item => openItemVariables(item.id),
  secondaryUseItem: (item) => secondaryUseItem(item),
  openConfirmation: (request) => confirmationController.open(request),
  closeConfirmation: request => confirmationController.close(request),
});

/** Toggles updates panel visibility and syncs associated ARIA state. */
function setUpdatesExpanded(expanded: boolean): void {
  dom.updatesToggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
  dom.updatesToggle.textContent = expanded ? 'Hide updates' : 'Show updates';
  dom.updatesPanel.hidden = !expanded;
  dom.updatesPanel.classList.toggle('hidden', !expanded);
}

/** Toggles help panel visibility and syncs associated ARIA state. */
function setHelpExpanded(expanded: boolean): void {
  dom.helpToggle.setAttribute('aria-expanded', expanded ? 'true' : 'false');
  dom.helpToggle.textContent = expanded ? 'Hide help' : 'Show help';
  dom.instructions.hidden = !expanded;
  dom.instructions.classList.toggle('hidden', !expanded);
}

/** Renders help sections into the footer help container and builds linearized viewer lines. */
function renderHelp(help: HelpData): void {
  const lines = buildHelpLines(help);
  dom.instructions.innerHTML = '';
  for (const section of help.sections) {
    const sectionHeading = document.createElement('h3');
    sectionHeading.textContent = section.title;
    dom.instructions.appendChild(sectionHeading);
    for (const item of section.items) {
      const line = document.createElement('p');
      const keys = document.createElement('b');
      keys.textContent = `${item.keys}:`;
      line.appendChild(keys);
      line.append(` ${item.description}`);
      dom.instructions.appendChild(line);
    }
  }
  mainHelpViewerLines = lines;
  helpViewerLines = lines;
  helpViewerIndex = 0;
  dom.helpSection.classList.remove('hidden');
  setHelpExpanded(false);
}

/** Loads runtime help content from `help.json` and applies it when available. */
async function loadHelp(): Promise<void> {
  try {
    const response = await fetch(withBase('help.json'), { cache: 'no-store' });
    if (!response.ok) {
      dom.helpSection.classList.add('hidden');
      return;
    }
    const help = (await response.json()) as HelpData;
    if (!Array.isArray(help.sections) || help.sections.length === 0) {
      dom.helpSection.classList.add('hidden');
      return;
    }
    renderHelp(help);
    dom.helpToggle.addEventListener('click', () => {
      const expanded = dom.helpToggle.getAttribute('aria-expanded') === 'true';
      setHelpExpanded(!expanded);
    });
  } catch {
    dom.helpSection.classList.add('hidden');
  }
}

/** Renders changelog sections into the collapsible updates panel. */
function renderChangelog(changelog: ChangelogData): void {
  dom.updatesPanel.innerHTML = '';
  for (const section of changelog.sections) {
    const heading = document.createElement('h3');
    heading.textContent = section.date;
    dom.updatesPanel.appendChild(heading);

    const list = document.createElement('ul');
    for (const item of section.items) {
      const li = document.createElement('li');
      if (typeof item === 'string') {
        li.textContent = item;
      } else {
        const profile = document.createElement('a');
        profile.href = `https://github.com/${encodeURIComponent(item.thanks)}`;
        profile.textContent = `@${item.thanks}`;
        li.append(item.text, ' Thanks ', profile, '.');
      }
      list.appendChild(li);
    }
    dom.updatesPanel.appendChild(list);
  }
}

/** Loads changelog entries from `changelog.json` and wires the panel toggle button. */
async function loadChangelog(): Promise<void> {
  try {
    const response = await fetch(withBase('changelog.json'), { cache: 'no-store' });
    if (!response.ok) {
      dom.updatesSection.classList.add('hidden');
      return;
    }
    const changelog = (await response.json()) as ChangelogData;
    if (!Array.isArray(changelog.sections) || changelog.sections.length === 0) {
      dom.updatesSection.classList.add('hidden');
      return;
    }
    renderChangelog(changelog);
    setUpdatesExpanded(false);
    dom.updatesToggle.addEventListener('click', () => {
      const expanded = dom.updatesToggle.getAttribute('aria-expanded') === 'true';
      setUpdatesExpanded(!expanded);
    });
  } catch {
    dom.updatesSection.classList.add('hidden');
  }
}

/** Announces status text via ARIA with brief de-duplication and auto-clear timing. */
function updateStatus(message: string): void {
  if (!state.session.running) {
    return;
  }
  const normalized = String(message)
    .replace(/\s*\n+\s*/g, ' ')
    .replace(/\s{2,}/g, ' ')
    .trim();
  const now = performance.now();
  if (normalized && normalized === lastAnnouncementText && now - lastAnnouncementAt < 300) {
    return;
  }
  lastAnnouncementText = normalized;
  lastAnnouncementAt = now;

  if (statusTimeout !== null) {
    window.clearTimeout(statusTimeout);
  }
  dom.status.textContent = '';
  const generation = chatHistoryGeneration;
  requestAnimationFrame(() => {
    if (generation === chatHistoryGeneration) dom.status.textContent = normalized;
  });
  statusTimeout = window.setTimeout(() => {
    if (dom.status.textContent === normalized) {
      dom.status.textContent = '';
    }
  }, 4000);
}

/** Updates persistent connection/update status shown under the page heading. */
function setConnectionStatus(message: string): void {
  dom.connectionStatus.textContent = String(message).trim();
}

/** Enables/disables the connect button based on state and nickname validity. */
function updateConnectAvailability(): void {
  authController.updateConnectAvailability();
}

/** Clamps microphone input gain to the supported calibration bounds. */
function clampMicInputGain(value: number): number {
  if (!Number.isFinite(value)) return 1;
  return Math.max(MIC_CALIBRATION_MIN_GAIN, Math.min(MIC_CALIBRATION_MAX_GAIN, value));
}

/** Loads persisted microphone input gain and applies default when missing. */
function loadMicInputGain(): void {
  const parsed = settings.loadMicInputGain();
  if (parsed === null) {
    audio.setOutboundInputGain(2);
    return;
  }
  audio.setOutboundInputGain(clampMicInputGain(parsed));
}

/** Persists microphone input gain to local storage. */
function persistMicInputGain(value: number): void {
  settings.saveMicInputGain(value);
}

/** Loads persisted master output volume and applies default when missing. */
function loadMasterVolume(): void {
  const parsed = settings.loadMasterVolume();
  if (parsed === null) {
    audio.setMasterVolume(50);
    return;
  }
  audio.setMasterVolume(parsed);
}

/** Persists master output volume to local storage. */
function persistMasterVolume(value: number): void {
  settings.saveMasterVolume(value);
}

/** Normalizes nickname for local per-user listen-gain preference keys. */
function peerListenGainKey(nickname: string): string {
  return nickname.trim().toLowerCase();
}

/** Returns configured listen gain for a nickname (default 1.0). */
function getPeerListenGainForNickname(nickname: string): number {
  const key = peerListenGainKey(nickname);
  const raw = peerListenGainByNickname[key];
  if (!Number.isFinite(raw)) return 1;
  return clampMicInputGain(raw);
}

/** Persists local listen gain preference for a nickname. */
function setPeerListenGainForNickname(nickname: string, gain: number): void {
  const key = peerListenGainKey(nickname);
  peerListenGainByNickname = { ...peerListenGainByNickname, [key]: clampMicInputGain(gain) };
  settings.savePeerListenGains(peerListenGainByNickname);
}

/** Applies stored listen-gain preferences to currently known peer runtimes. */
function applyConfiguredPeerListenGains(): void {
  for (const [peerId, peerState] of state.world.peers.entries()) {
    peerManager.setPeerListenGain(peerId, getPeerListenGainForNickname(peerState.nickname));
  }
}

/** Applies current layer toggles to peer voice, media streams, and item emitters. */
async function applyAudioLayerState(layers: Readonly<AudioLayerState>, isCurrent: () => boolean): Promise<void> {
  if (!layers.world) worldAudio.cleanup();
  ambianceRuntime.update(state.world.ambiances.values(), currentListener(), layers.world && state.session.running);
  audio.setVoiceLayerEnabled(layers.voice);
  if (layers.voice) {
    await peerManager.resumeRemoteAudio();
  } else {
    peerManager.suspendRemoteAudio();
  }
  elevatorAudio.setLayerEnabled(layers.world);
  if (isCurrent()) await itemBehaviorRegistry.applyAudioLayers(layers);
}

function refreshAudioSubscriptions(force = false): Promise<void> {
  const elevators = state.session.running ? elevatorAudio.sync(currentListener()) : Promise.resolve();
  return Promise.all([itemBehaviorRegistry.refreshAudio(force), elevators]).then(() => {});
}

/** Toggles a single audio layer and applies the change immediately. */
function toggleAudioLayer(layer: keyof AudioLayerState): void {
  const enabled = audioLayerPreferences.toggle(layer);
  if (layer === 'world' && !enabled) { worldAudio.cleanup(); audio.cleanupLocalWorldSamples(); }
  if (layer !== 'navigation') {
    refreshSourceOutputLayers();
    void audioLayerPreferences.apply().catch(error => console.error('Could not apply audio layers.', error));
  }
  updateStatus(`${layer} layer ${enabled ? 'on' : 'off'}.`);
  audio.sfxUiBlip();
}

/** Routes signaling transport status messages through chat buffer + status output. */
function handleSignalingStatus(message: string): void {
  if (message === 'Connected.') {
    return;
  }
  if (message === 'Disconnected.' && state.session.running && !reconnectInFlight) {
    reportConnectionStatus('Disconnected from server. Reconnecting...');
    void reconnectAfterSocketClose();
    return;
  }
  if (message === 'Disconnected.') {
    reportConnectionStatus('Disconnected from server.');
    return;
  }
  pushChatMessage(message);
}

/** Performs cache-busted navigation so the browser loads the newest client bundle. */
function reloadClientForVersion(versionToken: string): void {
  const nextUrl = new URL(window.location.href);
  nextUrl.searchParams.set('v', versionToken);
  nextUrl.searchParams.set('t', String(Date.now()));
  window.location.replace(nextUrl.toString());
}

/** Schedule a cache-busted reload when this build is older than the grid accepts; true stops joining. */
function refreshClientIfVersionDiffers(info: ReleaseInfo): boolean {
  if (reloadScheduledForVersionMismatch) return true;
  const version = clientUpdateTarget(APP_VERSION, info, window.location.search);
  if (!version) return false;
  reloadScheduledForVersionMismatch = true;
  if (version === 'failed') {
    pushChatMessage(`This web app is version ${APP_VERSION}, and the grid needs ${info.minClientVersion} or newer. `
      + 'Reload the page, or clear the browser cache if this message returns.');
    return true;
  }
  pushChatMessage(`The grid needs web app version ${info.minClientVersion} or newer. Loading ${version}...`);
  window.setTimeout(() => reloadClientForVersion(version), 50);
  return true;
}

/** Returns true when this page load came from the version-mismatch reload flow. */
function isVersionReloadedSession(): boolean {
  const params = new URLSearchParams(window.location.search);
  return Boolean(APP_VERSION) && params.get('v') === APP_VERSION && params.has('t');
}

/** Appends a chat/system line to the bounded status history buffer. */
function recordChatMessage(message: string): void {
  messageBuffer.push(message);
  if (messageBuffer.length > 300) {
    messageBuffer.shift();
  }
  messageCursor = messageBuffer.length - 1;
}

/** Records a chat or system line and adds it to the chat log, where it is read in turn. */
function pushChatMessage(message: string): void {
  recordChatMessage(message);
  if (!state.session.running) return;
  const normalized = String(message).replace(/\s*\n+\s*/g, ' ').replace(/\s{2,}/g, ' ').trim();
  if (normalized) chatLog.append(normalized);
}

/** The persistent connection status is already a live region. */
function reportConnectionStatus(message: string, motd?: string): void {
  recordChatMessage(message);
  if (motd) recordChatMessage(motd);
  setConnectionStatus(motd ? `${message}\n${motd}` : message);
}

/** Classifies a system chat line into a corresponding notification sound, when applicable. */
function classifySystemMessageSound(message: string): keyof typeof SYSTEM_SOUND_URLS | null {
  const normalized = message.trim().toLowerCase();
  if (!normalized) return null;
  if (normalized.startsWith('welcome. logged in as ') || normalized.endsWith(' has logged in.')) {
    return 'logon';
  }
  if (normalized.endsWith(' has logged out.')) {
    return 'logout';
  }
  if (normalized.includes(' is now known as ') || normalized.startsWith('you are now known as ')) {
    return 'notify';
  }
  if (normalized.startsWith('server rebooting in ')) {
    return 'notify';
  }
  return null;
}

/** Resolves incoming sound references to playable URLs, including proxy routing when needed. */
function resolveIncomingSoundUrl(url: string): string {
  const raw = soundCatalog.url(String(url || '').trim());
  if (!raw) return '';
  const lowered = raw.toLowerCase();
  if (lowered === 'none' || lowered === 'off') return '';
  if (/^https?:/i.test(raw)) {
    return shouldProxyExternalMediaUrl(raw) ? getProxyUrlForMedia(raw) : raw;
  }
  if (/^(data:|blob:)/i.test(raw)) return raw;
  if (raw.startsWith('/sounds/')) {
    return withBase(raw.slice(1));
  }
  if (raw.startsWith('sounds/')) {
    return withBase(raw);
  }
  if (raw.startsWith('/auth/session/sounds/')) return withBase(raw.slice(1));
  return raw;
}

/** Navigates buffered chat lines and speaks the selected entry. */
function navigateChatBuffer(target: 'prev' | 'next' | 'first' | 'last'): void {
  if (messageBuffer.length === 0) {
    updateStatus('No chat messages.');
    audio.sfxUiCancel();
    return;
  }

  if (target === 'first') {
    messageCursor = 0;
  } else if (target === 'last') {
    messageCursor = messageBuffer.length - 1;
  } else if (target === 'prev') {
    messageCursor = Math.max(0, messageCursor - 1);
  } else if (target === 'next') {
    messageCursor = Math.min(messageBuffer.length - 1, messageCursor + 1);
  }

  updateStatus(messageBuffer[messageCursor]);
  if (target === 'prev' || target === 'next') {
    const atStart = messageCursor === 0;
    const atEnd = messageCursor === messageBuffer.length - 1;
    if (atStart || atEnd) {
      audio.sfxUiBlip();
    }
  }
}

/** Updates compact input/output device summary labels in the pre-connect UI. */
function updateDeviceSummary(): void {
  mediaSession.updateDeviceSummary();
}

/** Names an item by its title and stack quantity; Inspect (Shift+O) reads its type. */
function itemLabel(item: WorldItem): string {
  return itemTitle(item);
}

/** Enters help-view mode and announces the first help line. */
function openHelpViewer(lines: string[], returnMode: GameMode = 'normal'): void {
  if (lines.length === 0) {
    updateStatus('Help unavailable.');
    audio.sfxUiCancel();
    return;
  }
  helpViewerLines = lines;
  helpViewerReturnMode = returnMode;
  ui.mode = 'helpView';
  helpViewerIndex = 0;
  updateStatus(helpViewerLines[helpViewerIndex]);
  audio.sfxUiBlip();
}

/** Returns held items and items occupying the current square for action selection. */
function getCurrentInteractionItems(): WorldItem[] {
  return itemActionRequests.order().map(id => state.world.items.get(id)).filter((item): item is WorldItem => Boolean(item));
}

/** Opens the shared item-selection flow for the provided context and items. */
function beginItemSelection(
  context: 'pickupDrop' | 'delete' | 'edit' | 'use' | 'secondaryUse' | 'inspect' | 'manage',
  items: WorldItem[],
): void {
  itemInteractionController.beginItemSelection(context, items);
}

/** Opens item-management options for one selected item. */
function beginItemManagement(item: WorldItem): void {
  itemInteractionController.beginItemManagement(item);
}

/** Opens item property browsing/editing mode for one item. */
function beginItemProperties(item: WorldItem, showAll = false): void {
  itemInteractionController.beginItemProperties(item, showAll);
}

/** Sends an item-use request for the selected item. */
function useItem(item: WorldItem): void {
  signaling.send({ type: 'item_use', itemId: item.id });
}

/** Sends an item secondary-use request for the selected item. */
function secondaryUseItem(item: WorldItem): void {
  signaling.send({ type: 'item_secondary_use', itemId: item.id });
}

/** Returns the active text-input max length for the current UI mode, if applicable. */
function textInputMaxLengthForMode(mode: typeof ui.mode): number | null {
  if (mode === 'coordinateAxisEdit') return coordinateEditor.getTextEntry()?.maxLength ?? null;
  const itemTextEntry = itemBehaviorRegistry.getTextEntry();
  if (itemTextEntry && mode === ui.mode) return itemTextEntry.maxLength;
  if (mode === 'doorSettingsEdit' && !doorControls.isSecretSettingsEdit()) return doorControls.getSettingsTextEntry()?.maxLength ?? null;
  if (mode === 'nickname' || mode === 'chat') return commandCompose.getTextEntry()?.maxLength ?? null;
  if (mode === 'itemPropertyEdit') {
    return itemPropertyEditor.getTextEntry()?.maxLength ?? null;
  }
  if (mode === 'micGainEdit') return microphoneGain.getTextEntry()?.maxLength ?? null;
  if (mode === 'effectSelect') return effectEditor.getTextEntry()?.maxLength ?? null;
  if (mode === 'soundLibrary') return soundLibrary.getTextEntry()?.maxLength ?? null;
  if (mode === 'adminRoleNameEdit') return adminController.getRoleNameTextEntry()?.maxLength ?? null;
  if (mode === 'adminGridSettingsEdit') return gridSettingsController.getTextEntry()?.maxLength ?? null;
  if (mode === 'checkpointLabel') return worldBuilderController.getEditingCheckpointMaxLength();
  const draftEditor = worldBuilderController.draftTextEditor(mode);
  if (draftEditor) return draftEditor.getEditingMaxLength();
  if (mode === 'worldBuilderPlatformEdit') return worldBuilderController.getEditingPlatformMaxLength();
  if (mode === 'worldBuilderPropertyEdit') return worldBuilderController.getEditingWallMaxLength();
  if (mode === 'worldBuilderAmbianceEdit') return worldBuilderController.getEditingAmbianceMaxLength();
  if (mode === 'worldBuilderRegionEdit') return worldBuilderController.getEditingRegionMaxLength();
  return null;
}

/** Applies pasted text into whichever mode currently owns the shared text edit buffer. */
function pasteIntoActiveTextInput(raw: string): boolean {
  const maxLength = textInputMaxLengthForMode(ui.mode);
  if (maxLength === null) {
    return false;
  }
  const result = applyPastedText(raw, ui.nicknameInput, ui.cursorPos, maxLength, ui.replaceTextOnNextType);
  if (!result.handled) return false;
  if (ui.mode === 'chat' && result.newString !== ui.nicknameInput) commandCompose.resetDelivery();
  ui.setDraft(result.newString, result.newCursorPos);
  ui.replaceTextOnNextType = result.replaceTextOnNextType;
  return true;
}

/** Whether the current mode uses the shared single-line text editing pipeline. */
function isTextEditingMode(mode: typeof ui.mode): boolean {
  return (
    (mode === 'doorSettingsEdit' && !doorControls.isSecretSettingsEdit()) ||
    mode === 'nickname' ||
    mode === 'chat' ||
    (mode === ui.mode && itemBehaviorRegistry.getTextEntry() !== null) ||
    mode === 'coordinateAxisEdit' ||
    mode === 'itemPropertyEdit' ||
    mode === 'micGainEdit' ||
    (mode === 'effectSelect' && effectEditor.getTextEntry() !== null) ||
    (mode === 'soundLibrary' && soundLibrary.getTextEntry() !== null) ||
    mode === 'adminRoleNameEdit' ||
    mode === 'adminGridSettingsEdit' ||
    mode === 'checkpointLabel' ||
    mode === 'worldBuilderPropertyEdit' ||
    mode === 'worldBuilderAmbianceEdit' ||
    worldBuilderController.draftTextEditor(mode) !== undefined ||
    mode === 'worldBuilderPlatformEdit' ||
    mode === 'worldBuilderRegionEdit'
  );
}

/** Applies keyboard edits to the shared text buffer and emits cursor/deletion speech hints. */
function applyTextInputEdit(code: string, key: string, maxLength: number, ctrlKey = false, allowReplaceOnNextType = false): void {
  if (ctrlKey && code === 'KeyA') {
    ui.replaceTextOnNextType = true;
    ui.cursorPos = ui.nicknameInput.length;
    updateStatus(`${ui.nicknameInput} selected`);
    return;
  }
  if (ctrlKey && code === 'ArrowLeft') {
    ui.cursorPos = moveCursorWordLeft(ui.nicknameInput, ui.cursorPos);
    const spoken = describeCursorWordOrCharacter(ui.nicknameInput, ui.cursorPos);
    if (spoken) updateStatus(spoken);
    return;
  }
  if (ctrlKey && code === 'ArrowRight') {
    ui.cursorPos = moveCursorWordRight(ui.nicknameInput, ui.cursorPos);
    const spoken = describeCursorWordOrCharacter(ui.nicknameInput, ui.cursorPos);
    if (spoken) updateStatus(spoken);
    return;
  }

  const beforeText = ui.nicknameInput;
  const beforeCursor = ui.cursorPos;
  const mappedKey = mapTextInputKey(code, key);

  const replaceDecision = shouldReplaceCurrentText(code, key, ui.replaceTextOnNextType);
  ui.replaceTextOnNextType = replaceDecision.replaceTextOnNextType;
  if (allowReplaceOnNextType && replaceDecision.shouldReplace) {
    ui.setDraft(key);
    return;
  }

  const result = applyTextInput(mappedKey, ui.nicknameInput, ui.cursorPos, maxLength);
  if (ui.mode === 'chat' && result.newString !== ui.nicknameInput) commandCompose.resetDelivery();
  ui.setDraft(result.newString, result.newCursorPos);
  if (code === 'Backspace') {
    const spoken = describeBackspaceDeletedCharacter(beforeText, beforeCursor);
    if (spoken) updateStatus(spoken);
  }
  if (code === 'Delete') {
    const spoken = describeDeleteDeletedCharacter(beforeText, beforeCursor);
    if (spoken) updateStatus(spoken);
  }
  if (code === 'ArrowLeft' || code === 'ArrowRight' || code === 'Home' || code === 'End') {
    const spoken = describeCursorCharacter(ui.nicknameInput, ui.cursorPos);
    if (spoken) updateStatus(spoken);
  }
}

/** Stops active teleport loop audio, if one is running. */
function stopTeleportLoopAudio(): void {
  if (!activeTeleportLoopStop) return;
  activeTeleportLoopStop();
  activeTeleportLoopStop = null;
}

/** Open the sources the grid prepared for the active teleport. */
function teleportAudioPreparation(): AudioPreparation | null {
  return teleportTransition.isActive() ? { ids: worldAcousticStore.preparedIds } : null;
}

/** Use the moving listener for presentation while the server owns the player's square. */
function currentListener(): SpatialAudioPosition {
  return activeTeleport
    ? { ...travelPosition(activeTeleport, performance.now()), acousticZoneId: state.player.acousticZoneId }
    : state.player.snapshot;
}


/** Main animation/update loop for movement, spatial audio, and rendering. */
function gameLoop(): void {
  mobileControls?.sync();
  if (!state.session.running) {
    travelatorPresentation.cleanup();
    peerTravelatorAudio.cleanup();
    return;
  }

  const canRideTravelator = !activeTeleport && !teleportTransition.isActive() && !state.player.elevatorId;
  if (!canRideTravelator) travelatorPresentation.cleanup();
  if (canRideTravelator) travelatorPresentation.observe(audioLayerPreferences.isEnabled('world'));
  handleMovement();
  const listenerPosition = currentListener();
  void itemBehaviorRegistry.refreshAudio(false, listenerPosition);
  peerTravelatorAudio.update(state.world.peers.values(), listenerPosition, audioLayerPreferences.isEnabled('world'));
  peerManager.updateVoiceAcoustics();
  audio.setListenerFacing(state.player.facingDeg);
  ambianceRuntime.update(state.world.ambiances.values(), listenerPosition, audioLayerPreferences.isEnabled('world'), teleportAudioPreparation());
  audio.updateSpatialAudio(peerManager.getPeers(), listenerPosition);
  audio.updateSpatialSamples(listenerPosition);
  renderer.draw(state, activeTeleport ? { ...state.player.snapshot, ...listenerPosition } : state.player.snapshot);
  requestAnimationFrame(gameLoop);
}

const movementInput = createMovementController({
  state,
  blocked: () => !state.session.running || ui.mode !== 'normal' || deviceSettings.isOpen()
    || Boolean(activeTeleport || teleportTransition.isActive() || state.player.elevatorId),
  hasMovementFocus: () => document.activeElement === dom.canvas,
  policy: () => movementPolicy,
  fallbackInterval: () => movementTickMs,
  relativeToFacing: () => audio.getSpatialMode() === 'hrtf',
  canClimb: direction => state.session.commandAccess?.[climbCommand[direction]] === true,
  send: intent => { signaling.send(intent); },
  now: () => Date.now(),
});

/** Send device movement intents and leave their resolution to the grid. */
function handleMovement(): void {
  movementInput.update();
}

/** Checks microphone permission state when Permissions API support is available. */
async function checkMicPermission(): Promise<boolean> {
  return mediaSession.checkMicPermission();
}

/** Starts local microphone capture and rebuilds the outbound track pipeline. */
async function setupLocalMedia(audioDeviceId = ''): Promise<void> {
  await microphoneCapture.selectInputDevice(audioDeviceId);
}

/** Runs a short RMS sample to estimate and apply a usable microphone input gain. */
async function calibrateMicInputGain(): Promise<void> {
  await mediaSession.calibrateMicInputGain(clampMicInputGain, persistMicInputGain);
  if (!state.session.serverCapabilities.includes('livekit_voice') && !audio.isLoopbackEnabled()) stopLocalMedia();
}

/** Stops local capture tracks and clears outbound stream references. */
function stopLocalMedia(): void {
  microphoneCapture.stop();
}

/** Maps browser media/capture errors to user-facing remediation text. */
function describeMediaError(error: unknown): string {
  return mediaSession.describeMediaError(error);
}

/** Stops heartbeat timer and clears in-memory heartbeat state. */
function stopHeartbeat(): void {
  if (heartbeatTimerId !== null) {
    window.clearInterval(heartbeatTimerId);
    heartbeatTimerId = null;
  }
  heartbeatAwaitingPong = false;
  heartbeatMissedPongs = 0;
}

/** Sends one heartbeat ping packet using reserved negative ids. */
function sendHeartbeatPing(): void {
  signaling.send({ type: 'ping', clientSentAt: heartbeatNextPingId });
  heartbeatNextPingId -= 1;
  heartbeatAwaitingPong = true;
}

/** Starts heartbeat timer for stale-connection detection. */
function startHeartbeat(): void {
  stopHeartbeat();
  heartbeatAwaitingPong = false;
  sendHeartbeatPing();
  heartbeatTimerId = window.setInterval(() => {
    if (!state.session.running) return;
    const heartbeat = nextHeartbeatState(heartbeatMissedPongs, !heartbeatAwaitingPong);
    heartbeatMissedPongs = heartbeat.missedPongs;
    if (heartbeat.stale) {
      void reconnectAfterHeartbeatTimeout();
      return;
    }
    sendHeartbeatPing();
  }, HEARTBEAT_INTERVAL_MS);
}

/** Performs one reconnect attempt when heartbeat timeout indicates stale signaling. */
async function reconnectAfterHeartbeatTimeout(): Promise<void> {
  await reconnectWithRetry('heartbeat');
}

/** Performs immediate reconnect when websocket closes unexpectedly. */
async function reconnectAfterSocketClose(): Promise<void> {
  await reconnectWithRetry('socketClose');
}

/** Reconnects after disconnect with delay and bounded retry attempts. */
async function reconnectWithRetry(reason: 'heartbeat' | 'socketClose'): Promise<void> {
  if (reconnectInFlight || !state.session.running) return;
  doorControls.close();
  // Tear down the interrupted session before starting a cancellable retry sequence.
  disconnect();
  const controller = new AbortController();
  reconnectAbort = controller;
  reconnectInFlight = true;
  dom.disconnectButton.classList.remove('hidden');
  if (reason === 'heartbeat') {
    pushChatMessage('Connection stale. Reconnecting...');
  }
  try {
    const connected = await runReconnectAttempts({
      signal: controller.signal,
      connect: () => connectAttempt(controller),
      onRetry: (attempt, delayMs) => {
        const seconds = Math.round(delayMs / 1000);
        pushChatMessage(`Reconnect attempt ${attempt} failed. Retrying in ${seconds} seconds...`);
      },
    });
    if (!connected && !controller.signal.aborted) {
      pushChatMessage(`Reconnect failed after ${RECONNECT_MAX_ATTEMPTS} attempts. Press Connect to retry.`);
      audio.sfxUiCancel();
    }
  } finally {
    if (reconnectAbort === controller) {
      reconnectAbort = null;
      reconnectInFlight = false;
      if (!state.session.running) dom.disconnectButton.classList.add('hidden');
    }
  }
}

/** Sends current auth request over signaling websocket after socket open. */
function sendAuthRequest(): void {
  authController.sendAuthRequest();
}

/** Handles server auth-required prompts prior to world welcome. */
function handleAuthRequired(message: Extract<IncomingMessage, { type: 'auth_required' }>): void {
  applyGridName(message.gridName);
  if (refreshClientIfVersionDiffers(message)) return;
  authController.handleAuthRequired(message);
}

/** Applies auth result state and terminates failed auth attempts quickly. */
async function handleAuthResult(message: Extract<IncomingMessage, { type: 'auth_result' }>): Promise<void> {
  if (message.nickname) {
    const resolved = message.nickname;
    if (resolved) {
      state.player.setNickname(resolved);
    }
  }
  await authController.handleAuthResult(message);
}

/** Handles server-pushed role/permission refresh events for the current session. */
function handleAuthPermissions(message: Extract<IncomingMessage, { type: 'auth_permissions' }>): void {
  const hadVoiceSend = authController.getVoiceSendAllowed();
  authController.handleAuthPermissions(message);
  worldBuilderController.reconcileAccess();
  soundLibrary.reconcileAccess();
  if (itemPropertyEditor.ownsCurrentScreen()) itemInteractionController.reconcileAccess();
  microphoneCapture.onVoicePermissionChange(hadVoiceSend, authController.getVoiceSendAllowed());
  if (hadVoiceSend && !authController.getVoiceSendAllowed()) {
    microphoneGain.reset(false);
    audio.setLoopbackEnabled(false);
  }
  if (ui.mode === 'commandPalette' && commandPaletteReturnMode === 'listUsers') refreshCommandPalette();
}

/** Handles server role-list response for admin menu flows. */
function handleAdminRolesList(message: Extract<IncomingMessage, { type: 'admin_roles_list' }>): void {
  adminController.handleAdminRolesList(message);
}

/** Handles server user-list response for admin menu flows. */
function handleAdminUsersList(message: Extract<IncomingMessage, { type: 'admin_users_list' }>): void {
  adminController.handleAdminUsersList(message);
}

/** Handles server transfer-target list response for item-management transfer flow. */
function handleItemTransferTargets(message: Extract<IncomingMessage, { type: 'item_transfer_targets' }>): void {
  itemInteractionController.handleItemTransferTargets(message);
}

/** Handles server hand-target list response for item-management handoff flow. */
function handleItemHandTargets(message: Extract<IncomingMessage, { type: 'item_hand_targets' }>): void {
  itemInteractionController.handleItemHandTargets(message);
}

/** Handles structured admin action result packets. */
function handleAdminActionResult(message: Extract<IncomingMessage, { type: 'admin_action_result' }>): void {
  adminController.handleAdminActionResult(message);
  audio.sfxUiConfirm();
}

/** Builds dependencies shared by connect/disconnect flow helpers. */
function getConnectionFlowDeps(explicitCredentials = false): ConnectFlowDeps {
  return {
    state,
    dom,
    updateStatus: (message) => {
      if (!state.session.running) {
        setConnectionStatus(message);
        return;
      }
      if (reconnectInFlight && message === 'Disconnected.') {
        return;
      }
      if (message === 'Disconnected.' || message.startsWith('Connect failed.')) {
        reportConnectionStatus(message);
      } else {
        pushChatMessage(message);
      }
    },
    updateConnectAvailability,
    mediaIsConnecting: () => mediaSession.isConnecting(),
    mediaSetConnecting: (value) => mediaSession.setConnecting(value),
    mediaStopLocalMedia: () => stopLocalMedia(),
    signalingConnect: (handler, onDisconnected) => signaling.connect(handler as (message: IncomingMessage) => Promise<void>, onDisconnected, explicitCredentials),
    signalingSendAuth: () => sendAuthRequest(),
    signalingDisconnect: () => signaling.disconnect(),
    onMessage: (message, onWelcome) => onSignalingMessage(message as IncomingMessage, onWelcome),
    peerManagerCleanupAll: () => {
      peerManager.cleanupAll();
      voiceMutes.clearSession();
    },
    cleanupWorldAudio: () => {
      itemBehaviorRegistry.resetWorld();
      worldAudio.cleanup();
      travelatorPresentation.cleanup();
      peerTravelatorAudio.cleanup();
      teleportTransition.reset();
      stopTeleportLoopAudio();
      activeTeleportLoopToken += 1;
      activeTeleport = null;
      ambianceRuntime.cleanup();
    },
  };
}

/** Performs end-to-end connect flow: validation, media setup, then signaling connection. */
async function connect(): Promise<void> {
  if (state.session.running) return;
  void audio.ensureContext().catch(() => undefined);
  doorControls.close();
  cancelReconnect();
  connectionAbort?.abort();
  await connectAttempt(new AbortController(), true);
}

/** Waits for one complete signaling/authentication attempt. */
async function connectAttempt(controller: AbortController, deliberate = false): Promise<boolean> {
  connectionAbort = controller;
  const explicitCredentials = authController.beginConnection(deliberate);
  setConnectionStatus('Connecting...');
  return runConnectFlow(getConnectionFlowDeps(explicitCredentials), controller.signal);
}

/** Cancels automatic retries, including any pending connection attempt. */
function cancelReconnect(): void {
  reconnectAbort?.abort();
  reconnectAbort = null;
  reconnectInFlight = false;
}

/** Tears down active session state, media, peers, and UI back to pre-connect mode. */
function disconnect(terminalReason?: string): void {
  // Read before the reset below, so only leaving a live session plays the cue.
  const wasConnected = state.session.running;
  audio.cleanupLocalWorldAudio();
  worldAudio.cleanup();
  worldAcousticStore.clear();
  voiceEnvironmentIds.clear();
  soundLibrary.close();
  soundCatalog.clear();
  state.session.reset();
  mainCommandMenu.cancel();
  commandText.cancel();
  commandCompose.reset();
  mainCommandRows = [];
  itemActionRequests.reset();
  effectEditor.reset();
  worldReadouts.reset();
  userListNavigation.reset();
  itemListNavigation.reset();
  landmarkList.reset();
  addItemNavigation.reset();
  commandPaletteNavigation.reset();
  coordinateEditor.reset();
  itemPropertyEditor.reset();
  worldBuilderController.resetDraftEditors();
  worldBuilderController.resetPlatformEditor();
  cancelReconnect();
  connectionAbort?.abort();
  connectionAbort = null;
  stopHeartbeat();
  runDisconnectFlow(getConnectionFlowDeps(), terminalReason);
  if (wasConnected) void audio.playSample(SYSTEM_SOUND_URLS.logout, 1);
  pendingEscapeDisconnect = false;
  microphoneGain.reset(false);
  stopTeleportLoopAudio();
  activeTeleport = null;
  itemInteractionController.reset();
  worldBuilderController.resetCheckpoints();
}

/** Connects the authenticated browser to its LiveKit voice room. */
async function connectLiveKit(url: string, token: string): Promise<void> {
  try {
    if (!await peerManager.connectToRoom(url, token)) return;
    for (const peer of state.world.peers.values()) peerManager.ensurePeer(peer.id, peer);
  } catch (error) {
    console.error('LiveKit connection failed:', error);
  }
}

bindSessionMenuAccess(state.session, ui, reason => { updateStatus(reason); audio.sfxUiCancel(); });

const onAppMessage = createOnMessageHandler({
  handleSoundLibraryResult: soundLibrary.result,
  setSoundLibrary: soundCatalog.replace,
  handleMovementLanding: () => {
    travelatorPresentation.observe(audioLayerPreferences.isEnabled('world'));
    void refreshAudioSubscriptions(true);
  },
  handleWorldReadout: message => {
    // Each readout ignores results it did not ask for.
    worldBuilderController.handleReadoutResult(message);
    worldReadouts.handle(message);
  },
  handleLocationArrival: message => {
    const { text, directions } = presentArrival(message, audioLayerPreferences.isEnabled('navigation'));
    audio.sfxTileDiscoveryPing(message.hasItem, directions);
    if (message.hasUser) audio.sfxTileUserPing();
    if (text) updateStatus(text);
  },
  handleLocalPosition: (position) => {
    if (!activeTeleport || (position.x === activeTeleport.origin.x && position.y === activeTeleport.origin.y && position.z === activeTeleport.origin.z)) return;
    activeTeleport = null;
    stopTeleportLoopAudio();
    activeTeleportLoopToken += 1;
  },
  handleChatSubmitResult: commandCompose.handleChatResult,
  getWorldGridSize: () => worldGridSize,
  setWorldGridSize: (size) => {
    worldGridSize = size;
  },
  setStructurePresets: (presets: StructurePreset[]) => worldBuilderController.setPresets(presets),
  setAmbianceTypes: (types) => {
    ambianceRuntime.setTypes(types.map((type) => ({ ...type, url: resolveIncomingSoundUrl(type.url) })));
    worldBuilderController.setAmbianceTypes(types);
  },
  preloadFootsteps: (urls) => {
    void audio.preloadSamples(urls.map(resolveIncomingSoundUrl).filter(Boolean));
  },
  setMovementTickMs: (value) => {
    movementTickMs = Math.max(1, value);
  },
  setMovementPolicy: value => { movementPolicy = value; },
  handleWorldSoundInterest: message => worldAudio.interestResult(message.playbackId, message.accepted),
  setWorldAcoustics: message => worldAcousticStore.apply(message),
  setVoiceAcoustics: message => {
    voiceEnvironmentIds.clear();
    for (const source of message.sources) voiceEnvironmentIds.set(voiceAudioId(source.id), source);
    peerManager.setVoiceAcoustics(message.sources, message.allowedListenerIds);
  },
  setConnecting: (value) => {
    mediaSession.setConnecting(value);
    updateConnectAvailability();
  },
  rendererSetGridSize: (size) => renderer.setGridSize(size),
  applyServerItemUiDefinitions: (defs) => applyServerItemUiDefinitions(defs as Parameters<typeof applyServerItemUiDefinitions>[0]),
  state,
  dom,
  peerManager,
  refreshAudioSubscriptions,
  applyAudioLayerState: audioLayerPreferences.apply,
  gameLoop,
  environmentProfiles,
  playLocalWorldSound: (url, source) => { void audio.playLocalWorldSample(url, source.gain ?? 1, source, source.localFeedback); },
  playWorldSound: (url, source) => worldAudio.playSample(url, source),
  playWorldSoundSequence: (urls, source) => {
    void worldAudio.playSequence(urls, source);
  },
  handleItemActionResultStatus: (message) => itemPropertyEditor.handleActionResult(message) || itemBehaviorRegistry.onActionResultStatus(message),
  handleItemBehaviorIncomingMessage: async (message) => {
    const handled = await itemBehaviorRegistry.onIncomingMessage(message);
    if (message.type === 'item_session_closed') {
      const routes = closeItemSessionUi({ mode: ui.mode, commandPaletteReturnMode, helpViewerReturnMode }, itemBehaviorRegistry.sessionModes(message.kind), handled);
      ui.mode = routes.mode;
      commandPaletteReturnMode = routes.commandPaletteReturnMode;
      helpViewerReturnMode = routes.helpViewerReturnMode;
    } else if (handled && ui.mode === 'commandPalette' && itemBehaviorRegistry.shouldRefreshModeCommands(commandPaletteReturnMode, message)) {
      refreshCommandPalette();
    }
    return handled;
  },
  handleItemBehaviorPeerLeft: (senderId) => itemBehaviorRegistry.onPeerLeft(senderId),
  getAudioLayers: audioLayerPreferences.getSnapshot,
  pushChatMessage,
  classifySystemMessageSound,
  ACTION_SOUND_URL,
  CHAT_SOUND_URL,
  PRIVATE_SOUND_URL,
  SYSTEM_SOUND_URLS,
  playSample: (url, gain = 1) => {
    void audio.playSample(url, gain);
  },
  updateStatus,
  audioUiBlip: () => audio.sfxUiBlip(),
  audioUiConfirm: () => audio.sfxUiConfirm(),
  audioUiCancel: () => audio.sfxUiCancel(),
  getItemById: (itemId) => state.world.items.get(itemId),
  playLocateToneAt: (x, y, z) => audio.sfxLocate({ x: x - state.player.x, y: y - state.player.y, z: z - state.player.z }),
  resolveIncomingSoundUrl,
  handleAuthRequired,
  handleAuthResult,
  handleSessionReplaced: (message) => authController.handleSessionReplaced(message),
  handleAuthPermissions,
  handleAdminRolesList,
  handleAdminUsersList,
  handleAdminActionResult,
  handleGridSettingsResult: message => gridSettingsController.result(message),
  handleItemTransferTargets,
  handleItemHandTargets,
  handleItemActions: itemActionRequests.handle,
  handleCommandMenu: mainCommandMenu.result,
  handleCommandText: commandText.result,
  handleDoorResult: doorControls.result,
  handleCheckpointResult: (message) => worldBuilderController.handleCheckpointResult(message),
  handlePeerTeleport: () => {},
  handleWorldRestored: () => {
    audio.cleanupLocalWorldAudio();
    worldAudio.cleanup();
    worldAcousticStore.clear();
    voiceEnvironmentIds.clear();
    soundLibrary.close();
    commandText.cancel();
    commandCompose.reset();
    microphoneGain.reset();
    mainCommandMenu.cancel();
    worldReadouts.reset();
    travelatorPresentation.cleanup();
    peerTravelatorAudio.cleanup();
    coordinateEditor.reset();
    itemPropertyEditor.reset();
    worldBuilderController.resetDraftEditors();
    worldBuilderController.resetPlatformEditor();
    worldBuilderController.resetCheckpoints(true);
    doorControls.close();
    teleportTransition.reset();
    stopTeleportLoopAudio();
    activeTeleportLoopToken += 1;
    activeTeleport = null;
    ambianceRuntime.cleanup();
    itemBehaviorRegistry.resetWorld();
    itemInteractionController.reset();
    ui.resetNavigation();
    movementInput.reset();
    state.player.occupyElevator(null);
    elevatorControls.reset();
    elevatorAudio.cleanupAll();
  },
  handleBuilderAuthoringResult: (message) => {
    if (!doorControls.handleAuthoringResult(message)) worldBuilderController.handleAuthoringResult(message);
  },
  handleStructureActionResult: (message) => worldBuilderController.handleActionResult(message),
  handleTravelatorAuthoringResult: (message) => worldBuilderController.travelators.handleAuthoringResult(message),
  handleTravelatorActionResult: (message) => worldBuilderController.travelators.handleActionResult(message),
  handleInclineAuthoringResult: (message) => worldBuilderController.inclines.handleAuthoringResult(message),
  handleInclineActionResult: (message) => worldBuilderController.inclines.handleActionResult(message),
  handleElevatorAuthoringResult: (message) => worldBuilderController.elevators.handleAuthoringResult(message),
  handleElevatorActionResult: (message) => worldBuilderController.elevators.handleActionResult(message),
  handleElevatorMessage,
  handleRegionActionResult: (message) => worldBuilderController.handleRegionActionResult(message),
  handlePlatformActionResult: (message) => worldBuilderController.handlePlatformActionResult(message),
  handleAmbianceActionResult: (message) => worldBuilderController.handleAmbianceActionResult(message),
  handleTeleportTransition: (message) => teleportTransition.handle(message),
  connectToLiveKit: (url, token) => {
    void connectLiveKit(url, token);
  },
});

/** Handles signaling packets with heartbeat/restart metadata before app-level dispatch. */
async function onSignalingMessage(message: IncomingMessage, onWelcome?: () => void): Promise<void> {
  if (message.type === 'effect_editor_result') { effectEditor.receive(message); return; }
  if (message.type === 'grid_branding') {
    applyGridName(message.gridName);
    return;
  }
  if (message.type === 'pong') {
    heartbeatMissedPongs = 0;
    heartbeatAwaitingPong = false;
    if (message.clientSentAt < 0) return;
  }
  let restartAnnouncement: string | null = null;
  let connectedAnnouncement: string | null = null;
  let playSelfLoginSound = false;
  if (message.type === 'welcome') {
    if (!acceptWelcome(message, refreshClientIfVersionDiffers, () => signaling.send({ type: 'welcome_ready' }))) return;
    adminController.resetPendingLists();
    gridSettingsController.reset();
    effectEditor.reset();
    coordinateEditor.reset();
    itemPropertyEditor.reset();
    commandCompose.setChatPolicy(message.worldConfig?.chatDeliveryPolicy ?? null);
    applyGridName(message.serverInfo?.gridName);
    const uiAdminActions =
      (message.uiDefinitions as { adminMenu?: { actions?: Array<{ id: string; label: string }> } } | undefined)?.adminMenu?.actions ??
      message.auth?.adminMenuActions;
    authController.applyWelcomeAuth(message.auth, uiAdminActions);
    voiceMutes.setScope(signalingUrl, authController.getAuthUserId());
    const incomingInstanceId = String(message.serverInfo?.instanceId ?? '').trim() || null;
    const incomingServerVersion = String(message.serverInfo?.serverVersion ?? '').trim() || 'unknown';
    // Name the web app's build too when it isn't the grid's release.
    const versions = APP_VERSION && APP_VERSION !== incomingServerVersion
      ? `Server version ${incomingServerVersion}, web app ${APP_VERSION}.` : `Version ${incomingServerVersion}.`;
    connectedAnnouncement = `${reconnectInFlight ? 'Reconnected' : 'Connected'} to server. ${versions}`;
    playSelfLoginSound = !reconnectInFlight;
    if (activeServerInstanceId && incomingInstanceId && activeServerInstanceId !== incomingInstanceId) {
      restartAnnouncement = 'Server restarted.';
    }
    activeServerInstanceId = incomingInstanceId;
    startHeartbeat();
  }
  if (message.type === 'world_restored') adminController.resetPendingLists();
  await onAppMessage(message);
  itemPropertyEditor.reconcile();
  if (message.type === 'welcome') {
    onWelcome?.();
    await microphoneCapture.onWelcome();
    if (playSelfLoginSound) {
      void audio.playSample(SYSTEM_SOUND_URLS.logon, 1);
    }
  }
  itemBehaviorRegistry.onUseResultMessage(message);
  itemBehaviorRegistry.onWorldUpdate();
  worldBuilderController.reconcileDraftEditors();
  worldBuilderController.reconcilePlatforms();
  if (message.type === 'structure_upsert' || message.type === 'structure_remove') {
    worldBuilderController.reconcileWalls();
    doorControls.reconcileWorld();
  }
  if (message.type === 'ambiance_upsert' || message.type === 'ambiance_remove') worldBuilderController.reconcileAmbiances();
  if (message.type === 'region_upsert' || message.type === 'region_remove') worldBuilderController.reconcileRegions();
  worldBuilderController.noteWorldChange(message.type, message.type === 'elevator_upsert' ? message.elevator : undefined);
  applyConfiguredPeerListenGains();
  if (restartAnnouncement) {
    audio.sfxUiConfirm();
  }
  if (connectedAnnouncement) {
    const motd = playSelfLoginSound && message.type === 'welcome' ? message.serverInfo?.motd : '';
    reportConnectionStatus([restartAnnouncement, connectedAnnouncement].filter(Boolean).join(' '), motd);
  }
}

/** Toggles local microphone track mute state. */
function toggleMute(): void {
  const muted = mediaSession.toggleMuted();
  updateStatus(muted ? 'Muted.' : 'Unmuted.');
}

function getUsableInteractionItems(secondary = false): WorldItem[] {
  const defaultUseId = itemActionRequests.defaultUse();
  if (defaultUseId) {
    const item = state.world.items.get(defaultUseId);
    return item ? [item] : [];
  }
  return getCurrentInteractionItems().filter(item => itemActionRequests.get(item.id).some(action =>
    action.id === (secondary ? 'secondary_use' : 'use')));
}

function toggleOutputModeCommand(): void {
  const outputMode = audio.toggleOutputMode();
  settings.saveOutputMode(outputMode);
  updateStatus(outputMode === 'mono' ? 'Mono output.' : 'Stereo output.');
  audio.sfxUiBlip();
}

function turnCommand(direction: 'left' | 'right'): void {
  signaling.send({ type: 'turn', direction });
}

function toggleHrtfCommand(): void {
  const mode = audio.getSpatialMode() === 'hrtf' ? 'standard' : 'hrtf';
  audio.setSpatialMode(mode);
  settings.saveSpatialMode(mode);
  updateStatus(mode === 'hrtf' ? (audio.getOutputMode() === 'mono' ? 'HRTF on. Mono output is active.' : 'HRTF on.') : 'HRTF off.');
  audio.sfxUiBlip();
}

function toggleLoopbackCommand(): void {
  if (!audio.isLoopbackEnabled() && !mediaSession.getOutboundStream()) {
    const mode = ui.mode;
    void microphoneCapture.ensureForLocalUse().then((ready) => {
      if (!ready || ui.mode !== mode || !state.session.running) {
        if (!state.session.serverCapabilities.includes('livekit_voice')) stopLocalMedia();
        return;
      }
      const enabled = audio.toggleLoopback();
      updateStatus(enabled ? 'Loopback on.' : 'Loopback off.');
      audio.sfxUiBlip();
    });
    return;
  }
  const enabled = audio.toggleLoopback();
  updateStatus(enabled ? 'Loopback on.' : 'Loopback off.');
  audio.sfxUiBlip();
  if (!enabled && !state.session.serverCapabilities.includes('livekit_voice')) stopLocalMedia();
}

function adjustMasterVolumeCommand(step: number): void {
  const next = audio.adjustMasterVolume(step);
  persistMasterVolume(next);
  updateStatus(`Master volume ${next}`);
  audio.sfxEffectLevel(next === 50);
}

function openEffectSelectCommand(): void {
  effectEditor.open('voice', '', () => { ui.mode = 'normal'; updateStatus('Grid.'); });
}

function adjustEffectValueCommand(step: number): void {
  effectEditor.adjustVoice(audio.getActiveVoiceEffectIndex(), step > 0 ? 'next' : 'previous');
}

function speakFacingCommand(): void {
  const label = state.session.facingLabels?.[state.player.facingDeg];
  if (!label) return;
  updateStatus(`Facing ${label}.`);
  audio.sfxUiBlip();
}

function speakCoordinatesCommand(): void {
  worldReadouts.request('location', result => {
    updateStatus(result.text);
    audio.sfxUiBlip(result.hasStructures ? 880 : undefined);
  });
}

function openMicGainEditCommand(): void {
  void microphoneGain.open();
}

function calibrateMicrophoneCommand(): void {
  const mode = ui.mode;
  void microphoneCapture.ensureForLocalUse().then(async (ready) => {
    if (!ready || !state.session.running || ui.mode !== mode) {
      if (!state.session.serverCapabilities.includes('livekit_voice')) stopLocalMedia();
      return;
    }
    await calibrateMicInputGain();
  });
}

function openAdminMenuCommand(): void {
  adminController.openAdminMenu();
}

function openWorldBuilderCommand(): void {
  worldBuilderController.open();
}

function useElevator(elevatorId: string, secondary: boolean): void {
  signaling.sendRegistered({ type: 'elevator_use', elevatorId, secondary });
}

function chooseDoorOrItem(secondary: boolean): boolean {
  const doors = state.session.doorActions.filter(door => !secondary || door.secondaryLabel);
  const elevators = state.session.elevatorActions;
  // A rider's Use acts on their car, like a door with nothing else to choose.
  const riding = elevators.find(elevator => elevator.elevatorId === state.player.elevatorId);
  if (riding) { useElevator(riding.elevatorId, secondary); return true; }
  if (!doors.length && !elevators.length) return false;
  const items = getUsableInteractionItems(secondary);
  if (doors.length === 1 && !elevators.length && items.length === 0) {
    doorControls.use(doors[0], secondary);
    return true;
  }
  if (elevators.length === 1 && !doors.length && items.length === 0) {
    useElevator(elevators[0].elevatorId, secondary);
    return true;
  }
  const options = [
    ...elevators.map(elevator => ({ id: 'elevator/' + elevator.elevatorId, label: secondary ? elevator.secondaryLabel : elevator.label })),
    ...doors.map(door => ({ id: 'door/' + door.doorId, label: secondary ? door.secondaryLabel! : door.label })),
    ...items.map(item => ({id:'item/' + item.id, label:itemLabel(item)})),
  ];
  optionSelector.open({title:secondary ? 'Secondary action' : 'Use', options,
    onCancel:() => { ui.mode = 'normal'; },
    onSelect(id) {
      ui.mode = 'normal';
      const elevator = elevators.find(candidate => 'elevator/' + candidate.elevatorId === id);
      if (elevator) { useElevator(elevator.elevatorId, secondary); return; }
      const target = doors.find(d => 'door/' + d.doorId === id);
      if (target) { doorControls.use(target, secondary); return; }
      const item = items.find(candidate => 'item/' + candidate.id === id);
      if (item) {
        if (secondary) secondaryUseItem(item);
        else useItem(item);
      }
    }});
  return true;
}

function useItemCommand(): void {
  itemActionRequests.request(undefined, true, () => {
    if (chooseDoorOrItem(false)) return;
    const usable = getUsableInteractionItems();
    if (usable.length === 0) {
      // An item here that offers no use differs from an empty square.
      updateStatus(getCurrentInteractionItems().length > 0 ? 'You cannot use this item.' : 'No usable items here.');
      audio.sfxUiCancel();
      return;
    }
    if (usable.length === 1) {
      useItem(usable[0]);
      return;
    }
    beginItemSelection('use', usable);
  });
}

function secondaryUseItemCommand(): void {
  itemActionRequests.request(undefined, true, () => {
    if (chooseDoorOrItem(true)) return;
    const usable = getUsableInteractionItems(true);
    if (usable.length === 0) {
      updateStatus('No secondary action available.');
      audio.sfxUiCancel();
      return;
    }
    if (usable.length === 1) {
      secondaryUseItem(usable[0]);
      return;
    }
    beginItemSelection('secondaryUse', usable);
  });
}

function speakUsersCommand(): void {
  worldReadouts.request('people', result => { updateStatus(result.text); audio.sfxUiBlip(); });
}

/** Base item types, then the grid's presets built from them. */
function addItemRows(): Array<{ id: string; label: string; tooltip?: string; itemType: string; preset?: string }> {
  return [
    ...getItemTypeSequence().map(type => ({ id: type, label: itemTypeLabel(type), tooltip: getItemTypeTooltip(type), itemType: type })),
    ...getItemPresets().map(preset => ({
      id: `preset:${preset.id}`, label: `${preset.label}, preset`, itemType: preset.type, preset: preset.id,
      tooltip: `${preset.tooltip} Built from ${itemTypeLabel(preset.type)}.`,
    })),
  ];
}

function addItemCommand(): void {
  const rows = addItemRows();
  if (rows.length === 0) {
    updateStatus('No item types available.');
    audio.sfxUiCancel();
    return;
  }
  addItemNavigation.reconcile(rows);
  ui.mode = 'addItem';
  announceMenuEntry('Add item', rows[addItemNavigation.index].label);
}

function listItemsCommand(kind: 'items' | 'held' = 'items'): void {
  worldReadouts.request(kind, result => {
    if (!result.entries.length) {
      updateStatus(kind === 'held' ? 'You are holding nothing.' : 'No items to list.');
      audio.sfxUiCancel();
      return;
    }
    itemListKind = kind;
    itemListNavigation.open(result.entries);
    ui.mode = 'listItems';
    const count = `${result.entries.length} ${result.entries.length === 1 ? 'item' : 'items'}`;
    announceMenuEntry(kind === 'held' ? `Holding ${count}` : count, itemListLabel(result.entries[0]));
  });
}

/** A list row's name: a held item reads its current title and stack size. */
function itemListLabel(row: { id: string; description: string }): string {
  const item = itemListKind === 'held' ? state.world.items.get(row.id) : undefined;
  if (!item) return row.description;
  return (item.quantity ?? 1) > 1 ? `${item.title}, ${item.quantity}` : item.title;
}

/** Sends pickup or drop intent for the selected item using its current server state. */
function pickupDropItem(item: WorldItem): void {
  const action = itemActionRequests.get(item.id).find(row => row.id === 'pickup' || row.id === 'drop')?.id;
  if (action === 'drop') {
    signaling.send({ type: 'item_drop', itemId: item.id });
  } else if (action === 'pickup') {
    signaling.send({ type: 'item_pickup', itemId: item.id });
  }
}

/** Ask the grid for candidates before showing a keyboard item selector. */
function selectActionItems(context: 'pickupDrop' | 'manage' | 'edit', ids: string[], empty: string, perform: (item: WorldItem) => void, includeHeld = true): void {
  itemActionRequests.request(undefined, true, (projection) => {
    const items = itemActionRequests.order()
      .filter(id => projection[id]?.some(action => ids.includes(action.id)))
      .map(id => state.world.items.get(id)).filter((item): item is WorldItem => Boolean(item))
      .filter(item => includeHeld || item.carrierId !== state.player.id);
    if (!items.length) { updateStatus(empty); audio.sfxUiCancel(); return; }
    if (items.length === 1) perform(items[0]);
    else beginItemSelection(context, items);
  });
}

function pickupDropItemCommand(): void {
  selectActionItems('pickupDrop', ['pickup', 'drop'], 'No items to pick up or drop.', pickupDropItem);
}

function openItemManagementCommand(): void {
  // Held items are managed from the inventory list, H.
  selectActionItems('manage', ['delete', 'transfer', 'hand', 'duplicate'], 'No items.', beginItemManagement, false);
}

function editItemCommand(): void {
  selectActionItems('edit', ['edit'], 'No editable item here.', beginItemProperties);
}

function inspectItemCommand(): void {
  itemActionRequests.request(undefined, true, () => {
    const items = getCurrentInteractionItems();
    if (items.length === 0) {
      updateStatus('No item to inspect.');
      audio.sfxUiCancel();
      return;
    }
    if (items.length === 1) {
      beginItemProperties(items[0], true);
      return;
    }
    beginItemSelection('inspect', items);
  });
}

function pingServerCommand(): void {
  signaling.send({ type: 'ping', clientSentAt: Date.now() });
}

function selectedUser(): PeerState | undefined {
  const id = selectedReadoutId('users');
  return id ? state.world.peers.get(id) : undefined;
}

function readoutRows(kind: 'users' | 'items') {
  if (kind === 'items' && itemListKind === 'held') {
    // Dropped, handed or used up items leave the inventory list while it is open.
    return worldReadouts.rows('held').filter(row => {
      const item = state.world.items.get(row.id);
      return item !== undefined && item.carrierId === state.player.id;
    });
  }
  const entities = kind === 'users' ? state.world.peers : state.world.items;
  return worldReadouts.rows(kind).filter(row => entities.has(row.id));
}

function selectedReadoutId(kind: 'users' | 'items'): string | undefined {
  const navigation = kind === 'users' ? userListNavigation : itemListNavigation;
  const rows = readoutRows(kind);
  if (navigation.selectedId && rows.some(row => row.id === navigation.selectedId)) return navigation.selectedId;
  navigation.reconcile(rows);
  return navigation.selectedId;
}

function userListLabel(peer: PeerState): string {
  return voiceMutes.isMuted(peer) ? `${peer.nickname}, voice muted for you` : peer.nickname;
}

function describeUserListRow(peer: PeerState): string {
  const volume = formatSteppedNumber(getPeerListenGainForNickname(peer.nickname), MIC_INPUT_GAIN_STEP);
  const entry = worldReadouts.get('users', peer.id);
  const presence = entry?.presence ? `, ${entry.presence}` : '';
  return `${userListLabel(peer)}${presence}, volume ${volume}, ${entry?.direction ?? ''}, ${entry?.location ?? ''}${entry?.carrying ?? ''}`;
}

function listUsersCommand(): void {
  worldReadouts.request('users', result => {
    if (!result.entries.length) { updateStatus('No users to list.'); audio.sfxUiCancel(); return; }
    userListNavigation.open(result.entries);
    ui.mode = 'listUsers';
    const first = selectedUser();
    if (first) announceMenuEntry(`${result.entries.length} ${result.entries.length === 1 ? 'user' : 'users'}`, describeUserListRow(first));
  });
}

function openHelpCommand(): void {
  openHelpViewer(mainHelpViewerLines);
}

function openPrivateChat(peer: PeerState): void {
  requestTextCommand('openPrivateChat', peer.id);
}

function requestTextCommand(id: TextCommand, targetId?: string): void {
  if (!state.session.serverCapabilities.includes('command_text_request')) {
    updateStatus('This grid needs an update to support text commands.');
    audio.sfxUiCancel();
    return;
  }
  commandText.open(id, targetId);
}

function escapeCommand(): void {
  if (pendingEscapeDisconnect) {
    pendingEscapeDisconnect = false;
    disconnect();
    return;
  }
  pendingEscapeDisconnect = true;
  updateStatus('Press Escape again to disconnect.');
  audio.sfxUiCancel();
}

const mainModeCommandHandlers: Record<MainModeCommand, () => void> & Partial<Record<MainPaletteCommand, () => void>> = {
  chooseElevatorFloor: () => elevatorControls.open(),
  climbUp: () => movementInput.requestClimb('up'),
  climbDown: () => movementInput.requestClimb('down'),
  editNickname: () => requestTextCommand('editNickname'),
  toggleMute,
  toggleOutputMode: toggleOutputModeCommand,
  toggleHrtf: toggleHrtfCommand,
  turnLeft: () => turnCommand('left'),
  turnRight: () => turnCommand('right'),
  toggleLoopback: toggleLoopbackCommand,
  toggleVoiceLayer: () => toggleAudioLayer('voice'),
  toggleItemLayer: () => toggleAudioLayer('item'),
  toggleMediaLayer: () => toggleAudioLayer('media'),
  toggleWorldLayer: () => toggleAudioLayer('world'),
  toggleNavigationLayer: () => toggleAudioLayer('navigation'),
  masterVolumeUp: () => adjustMasterVolumeCommand(5),
  masterVolumeDown: () => adjustMasterVolumeCommand(-5),
  openEffectSelect: openEffectSelectCommand,
  effectValueUp: () => adjustEffectValueCommand(5),
  effectValueDown: () => adjustEffectValueCommand(-5),
  speakCoordinates: speakCoordinatesCommand,
  speakFacing: speakFacingCommand,
  openMicGainEdit: openMicGainEditCommand,
  calibrateMicrophone: calibrateMicrophoneCommand,
  useItem: useItemCommand,
  secondaryUseItem: secondaryUseItemCommand,
  speakUsers: speakUsersCommand,
  openNamedActions: openNamedActionsCommand,
  addItem: addItemCommand,
  locateNearestItem: () => signaling.send({ type: 'locate', kind: 'item' }),
  listItems: () => listItemsCommand(),
  locateNearestLandmark: () => landmarkList.locate(),
  listLandmarks: () => landmarkList.open(),
  pickupDropItem: pickupDropItemCommand,
  listInventory: () => listItemsCommand('held'),
  openItemManagement: openItemManagementCommand,
  editItem: editItemCommand,
  inspectItem: inspectItemCommand,
  pingServer: pingServerCommand,
  locateNearestUser: () => signaling.send({ type: 'locate', kind: 'user' }),
  listUsers: listUsersCommand,
  openHelp: openHelpCommand,
  openChat: () => requestTextCommand('openChat'),
  openPrivateChat: () => requestTextCommand('openPrivateChat'),
  openAdminMenu: openAdminMenuCommand,
  openWorldBuilder: openWorldBuilderCommand,
  chatPrev: () => navigateChatBuffer('prev'),
  chatNext: () => navigateChatBuffer('next'),
  chatFirst: () => navigateChatBuffer('first'),
  chatLast: () => navigateChatBuffer('last'),
  escape: escapeCommand,
};

function itemContextActions(itemId: string | undefined) {
  if (!itemId) return [];
  const item = state.world.items.get(itemId);
  if (!item) return [];
  const offered = itemActionRequests.get(itemId);
  const actions = getItemActions(offered, (action) => {
    const revision = offered.find(entry => entry.id === action)?.expectedRevision;
    if (runNamedAction(itemId, action, revision)) return;
    const packet = playlistAction(action, itemId, revision);
    if (packet) {
      signaling.send(packet);
      return;
    }
    itemActionRequests.request(itemId, false, () => {
      if (!itemActionRequests.get(itemId).some((entry) => entry.id === action)) {
        updateStatus('This item action is no longer available.'); audio.sfxUiCancel(); return;
      }
      const item = state.world.items.get(itemId);
      if (!item) return;
      if (action === 'inspect') beginItemProperties(item, true);
      else if (action === 'edit') beginItemProperties(item);
      else if (action === 'rules') openItemRules(item.id);
      else if (action === 'variables') openItemVariables(item.id);
      else if (action === 'pickup' || action === 'drop') pickupDropItem(item);
      else if (action === 'use') useItem(item);
      else if (action === 'secondary_use') secondaryUseItem(item);
      else if (['delete', 'transfer', 'hand', 'duplicate'].includes(action)) {
        itemInteractionController.runManagementAction(itemId, action as 'delete' | 'transfer' | 'hand' | 'duplicate');
      }
    });
  });
  actions.push(...itemBehaviorRegistry.getLocalItemActions(item));
  return actions;
}

/** Send a rule's named action with the rule revision it was offered at; the grid rechecks both. */
function runNamedAction(itemId: string, action: string, expectedRevision: number | null | undefined): boolean {
  if (!action.startsWith('rule:')) return false;
  signaling.send({ type: 'item_named_action', itemId, ruleId: action.slice('rule:'.length), expectedRevision: expectedRevision ?? 0 });
  return true;
}

function presentItemActions(commands: ReturnType<typeof itemContextActions>, itemId: string | undefined, fixed = false): void {
  commandPaletteCommands.splice(0, commandPaletteCommands.length, ...commands);
  commandPaletteNavigation.open(commands);
  commandPaletteItemId = itemId;
  commandPaletteFixed = fixed ? commands : undefined;
  commandPaletteReturnMode = ui.mode === 'optionSelect' ? 'normal' : ui.mode;
  ui.mode = 'commandPalette';
  announceMenuEntry('Item actions', formatCommandMenuLabel(commands[0]));
}

function openItemContext(itemId: string | undefined, fromList = false): void {
  if (!itemId) return;
  commandText.cancel();
  mainCommandMenu.cancel();
  itemActionRequests.request(itemId, false, () => {
    if (fromList && selectedReadoutId('items') !== itemId) return;
    const commands = itemContextActions(itemId);
    if (!commands.length) { updateStatus('No item actions available.'); audio.sfxUiCancel(); return; }
    presentItemActions(commands, itemId);
  }, undefined, 'Loading item actions.');
}

/** U: the named actions of items here and items you hold, naming the item when several offer them. */
function openNamedActionsCommand(): void {
  commandText.cancel();
  mainCommandMenu.cancel();
  itemActionRequests.request(undefined, true, () => {
    const targets = itemActionRequests.order().flatMap(itemId =>
      itemActionRequests.get(itemId).filter(action => action.id.startsWith('rule:')).map(action => ({ itemId, action })));
    if (!targets.length) { updateStatus('No item actions here.'); audio.sfxUiCancel(); return; }
    const several = new Set(targets.map(target => target.itemId)).size > 1;
    const commands = targets.map(({ itemId, action }) => ({
      ...action, id: `${itemId}/${action.id}`, shortcut: '', section: 'Item actions',
      label: several ? `${action.label}, ${state.world.items.get(itemId)?.title ?? 'item'}` : action.label,
      run: () => { runNamedAction(itemId, action.id, action.expectedRevision); },
    }));
    // U's rows are named actions across items, not one item's context menu, so keep them as offered.
    presentItemActions(commands, several ? undefined : targets[0].itemId, true);
  }, undefined, 'Loading item actions.');
}

function getAvailableCommandPaletteEntriesForMode(mode: GameMode, peerId = selectedReadoutId('users')): Array<CommandDescriptor & { run: () => void | Promise<void> }> {
  if (mode === 'effectSelect') return effectEditor.getContextCommands();
  if (mode === 'soundLibrary') return soundLibrary.getContextCommands();
  if (mode === 'listItems') return itemContextActions(selectedReadoutId('items'));
  if (mode === 'listLandmarks') return landmarkList.contextActions();
  if (mode === 'listUsers' && peerId) {
    return getUserActions(peerId, {
      get actions() { return state.session.userActions ?? []; },
      teleport: (peer) => travelToListTarget('user', peer.id),
      getPeer: (id) => state.world.peers.get(id),
      isMuted: (peer) => voiceMutes.isMuted(peer),
      toggleMute: (peer) => {
        voiceMutes.toggleMute(peer);
        peerManager.refreshVoiceMutes();
      },
      announce: updateStatus,
      sendPrivateMessage: openPrivateChat,
    });
  }
  if (mode === 'normal') {
    return mainCommandRows.filter(row => state.session.commandAccess?.[row.id] === true).map((descriptor) => ({
      ...descriptor,
      run: () => executeGridCommand(descriptor.id),
    }));
  }
  if (itemBehaviorRegistry.canOpenModeCommandPalette(mode)) {
    return itemBehaviorRegistry.getModeCommands(mode).map((descriptor) => ({
      ...descriptor,
      run: descriptor.run ?? (() => {
        itemBehaviorRegistry.runModeCommand(mode, descriptor.id);
      }),
    }));
  }
  return [];
}

/** Variables the active text field offers, inserted at its cursor from the command menu. */
function activeTextInserts(): Array<CommandDescriptor & { run: () => void }> {
  const entry = getMobileTextEntry();
  if (!entry?.inserts?.length) return [];
  return insertCommands(entry.inserts, insert => {
    insertAtCursor(ui, insert, entry.maxLength, { status: updateStatus, cancel: () => audio.sfxUiCancel(), setReplaceTextOnNextType });
  });
}

function canOpenCommandPaletteInMode(mode: GameMode): boolean {
  if (mode === ui.mode && activeTextInserts().length > 0) return true;
  return mode === 'normal' || mode === 'listUsers' || mode === 'listItems' || mode === 'listLandmarks' || (mode === 'effectSelect' && effectEditor.getTextEntry() === null) || (mode === 'soundLibrary' && soundLibrary.getTextEntry() === null) || mode === 'commandPalette' || itemBehaviorRegistry.canOpenModeCommandPalette(mode);
}

function refreshCommandPalette(): void {
  const selected = commandPaletteNavigation.selectedId;
  const next = currentCommandPaletteEntries();
  commandPaletteCommands.splice(0, commandPaletteCommands.length, ...next);
  commandPaletteNavigation.reconcile(next);
  const row = next[commandPaletteNavigation.index];
  if (row && row.id !== selected) updateStatus(formatCommandMenuLabel(row));
}

function currentCommandPaletteEntries() {
  if (commandPaletteFixed) return commandPaletteFixed;
  return commandPaletteItemId
    ? itemContextActions(commandPaletteItemId)
    : getAvailableCommandPaletteEntriesForMode(commandPaletteReturnMode, commandPalettePeerId);
}

function openCommandPalette(): void {
  commandText.cancel();
  if (ui.mode === 'listItems') { openItemContext(selectedReadoutId('items'), true); return; }
  const sourceMode = ui.mode;
  if (sourceMode === 'commandPalette') {
    return;
  }
  mainCommandMenu.cancel();
  commandPaletteItemId = undefined;
  commandPaletteFixed = undefined;
  const inserts = activeTextInserts();
  commandPaletteFixed = inserts.length > 0 ? inserts : undefined;
  if (commandPaletteFixed) {
    commandPaletteCommands.splice(0, commandPaletteCommands.length, ...inserts);
    commandPaletteNavigation.open(inserts);
    commandPaletteReturnMode = sourceMode;
    ui.mode = 'commandPalette';
    announceMenuEntry('Variables', formatCommandMenuLabel(inserts[0]));
    return;
  }
  if (sourceMode === 'normal') {
    commandPaletteCommands.length = 0;
    commandPaletteNavigation.reset();
    commandPaletteReturnMode = 'normal';
    ui.mode = 'commandPalette';
    if (!requestNormalCommands(presentNormalCommands)) {
      ui.mode = 'normal';
      updateStatus('Connect to a grid first.');
    }
    return;
  }
  itemBehaviorRegistry.onModeCommandsOpen(sourceMode);
  commandPalettePeerId = sourceMode === 'listUsers' ? selectedReadoutId('users') : undefined;
  const commands = getAvailableCommandPaletteEntriesForMode(sourceMode, commandPalettePeerId);
  if (commands.length === 0) {
    updateStatus('No commands available in this mode.');
    audio.sfxUiCancel();
    return;
  }
  commandPaletteCommands.splice(0, commandPaletteCommands.length, ...commands);
  commandPaletteNavigation.open(commands);
  commandPaletteReturnMode = sourceMode;
  ui.mode = 'commandPalette';
  announceMenuEntry(sourceMode === 'listUsers' ? 'User actions' : 'Commands', formatCommandMenuLabel(commandPaletteCommands[0]));
}

function executeCommandPaletteSelection(): void {
  const selected = currentCommandPaletteEntries().find(row => row.id === commandPaletteNavigation.selectedId);
  if (!selected) {
    refreshCommandPalette();
    updateStatus('This command is no longer available.');
    audio.sfxUiCancel();
    return;
  }
  const sourceAction = commandPaletteReturnMode === 'effectSelect' || commandPaletteReturnMode === 'soundLibrary'
    ? commandPaletteCommands[commandPaletteNavigation.index] : selected;
  ui.mode = commandPaletteReturnMode;
  void sourceAction?.run();
}

/** Handles command-mode keybindings while in main gameplay mode. */
function executeGridCommand(command: MainPaletteCommand): void {
  commandText.cancel();
  runGridCommand(state.session.commandAccess, command,
    mainModeCommandHandlers[command] ?? (() => itemBehaviorRegistry.runModeCommand('normal', command)),
    reason => { updateStatus(reason); audio.sfxUiCancel(); },
  );
}

function handleNormalModeInput(code: string, shiftKey: boolean): void {
  if (code !== 'Escape' && pendingEscapeDisconnect) {
    pendingEscapeDisconnect = false;
  }
  const command = resolveMainModeCommand(code, shiftKey);
  if (!command) return;
  executeGridCommand(command);
}

/** Handles linear help viewer navigation and exit keys. */
function handleHelpViewModeInput(code: string): void {
  if (helpViewerLines.length === 0) {
    ui.mode = 'normal';
    updateStatus('Help unavailable.');
    audio.sfxUiCancel();
    return;
  }

  if (code === 'ArrowDown') {
    helpViewerIndex = Math.min(helpViewerLines.length - 1, helpViewerIndex + 1);
    updateStatus(helpViewerLines[helpViewerIndex]);
    audio.sfxUiBlip();
    return;
  }
  if (code === 'ArrowUp') {
    helpViewerIndex = Math.max(0, helpViewerIndex - 1);
    updateStatus(helpViewerLines[helpViewerIndex]);
    audio.sfxUiBlip();
    return;
  }
  if (code === 'Home') {
    helpViewerIndex = 0;
    updateStatus(helpViewerLines[helpViewerIndex]);
    audio.sfxUiBlip();
    return;
  }
  if (code === 'End') {
    helpViewerIndex = helpViewerLines.length - 1;
    updateStatus(helpViewerLines[helpViewerIndex]);
    audio.sfxUiBlip();
    return;
  }
  if (code === 'Escape') {
    ui.mode = helpViewerReturnMode;
    updateStatus('Closed help.');
    audio.sfxUiCancel();
  }
}

/** Handles command palette list navigation, tooltips, and execution. */
function handleCommandPaletteModeInput(code: string, key: string): void {
  if (mainCommandMenu.pending) {
    if (code === 'Escape') {
      mainCommandMenu.cancel();
      ui.mode = commandPaletteReturnMode;
      updateStatus('Closed commands.');
      audio.sfxUiCancel();
    }
    return;
  }
  if (commandPaletteCommands.length === 0) {
    ui.mode = commandPaletteReturnMode;
    updateStatus('No commands available.');
    audio.sfxUiCancel();
    return;
  }
  const control = commandPaletteNavigation.handle(code, key, commandPaletteCommands, {
    label: formatCommandMenuLabel,
    tooltip: (entry) => entry.tooltip,
    updateStatus,
    blip: () => audio.sfxUiBlip(),
    helpBlip: () => audio.sfxUiBlip(),
  });
  if (control.type === 'select') {
    executeCommandPaletteSelection();
    return;
  }
  if (control.type === 'cancel') {
    ui.mode = commandPaletteReturnMode;
    updateStatus('Closed commands.');
    audio.sfxUiCancel();
  }
}

function travelToListTarget(targetKind: 'user' | 'item', targetId: string | undefined): void {
  if (!targetId) return;
  ui.mode = 'normal';
  signaling.send({ type: 'teleport_to', targetKind, targetId });
}

/** Handles list navigation for nearby/known users and teleport-on-select. */
function handleListModeInput(code: string, key: string): void {
  const rows = readoutRows('users');
  userListNavigation.reconcile(rows);
  if (!rows.length) {
    ui.mode = 'normal';
    return;
  }

  if (code === 'ArrowLeft' || code === 'ArrowRight') {
    const entry = selectedUser();
    if (!entry) return;
    const current = getPeerListenGainForNickname(entry.nickname);
    const adjustment = adjustPropertyValue(code, current, MIC_GAIN_METADATA)!;
    const next = Number(adjustment.value);
    setPeerListenGainForNickname(entry.nickname, next);
    peerManager.setPeerListenGain(entry.id, next);
    announcePropertyValue(updateStatus, adjustment.displayValue);
    if (adjustment.hitBoundary) audio.sfxUiCancel();
    else audio.sfxUiBlip();
    return;
  }

  const describe = (row: typeof rows[number]) => {
    const peer = state.world.peers.get(row.id);
    return peer ? describeUserListRow(peer) : row.description;
  };
  const control = userListNavigation.handle(code, key, rows, {
    label: describe, searchLabel: row => state.world.peers.get(row.id)?.nickname ?? row.label, tooltip: describe,
    updateStatus, blip: reason => { if (reason === 'initial') audio.sfxUiBlip(); },
  });

  if (control.type === 'select') {
    travelToListTarget('user', userListNavigation.selectedId);
    return;
  }

  if (control.type === 'cancel') {
    ui.mode = 'normal';
    updateStatus('Exit list mode.');
    audio.sfxUiCancel();
  }
}

/** Handles item list navigation and teleport-on-select. */
function handleListItemsModeInput(code: string, key: string): void {
  const rows = readoutRows('items');
  if (!rows.length) {
    ui.mode = 'normal';
    return;
  }

  const control = itemListNavigation.handle(code, key, rows, {
    label: itemListLabel,
    searchLabel: row => {
      const item = state.world.items.get(row.id);
      return item ? itemLabel(item) : row.label;
    },
    tooltip: itemListLabel,
    updateStatus, blip: reason => { if (reason === 'initial') audio.sfxUiBlip(); },
  });
  if (control.type === 'select') {
    // A held item has nowhere to travel to; Enter opens its actions instead.
    if (itemListKind === 'held') openItemContext(itemListNavigation.selectedId, true);
    else travelToListTarget('item', itemListNavigation.selectedId);
    return;
  }
  if (control.type === 'cancel') {
    ui.mode = 'normal';
    updateStatus(itemListKind === 'held' ? 'Exit inventory.' : 'Exit item list mode.');
    audio.sfxUiCancel();
  }
}

/** Handles add-item type selection and item-type tooltip readout. */
function handleAddItemModeInput(code: string, key: string): void {
  const rows = addItemRows();
  if (rows.length === 0) {
    ui.mode = 'normal';
    updateStatus('No item types available.');
    audio.sfxUiCancel();
    return;
  }
  const control = addItemNavigation.handle(code, key, rows, {
    label: row => `${row.label}.`,
    searchLabel: row => row.label,
    tooltip: row => row.tooltip,
    updateStatus,
    blip: () => audio.sfxUiBlip(),
    helpBlip: () => audio.sfxUiBlip(),
  });
  if (control.type === 'select') {
    const { itemType, preset } = rows[addItemNavigation.index];
    signaling.send({ type: 'item_add', itemType, ...(preset ? { preset } : {}) });
    ui.mode = 'normal';
    return;
  }
  if (control.type === 'cancel') {
    ui.mode = 'normal';
    updateStatus('Cancelled.');
    audio.sfxUiCancel();
  }
}


/** Handles generic selected-item list flow used by pickup/delete/edit/use/inspect contexts. */
function handleSelectItemModeInput(code: string, key: string): void {
  itemInteractionController.handleSelectItemModeInput(code, key);
}

/** Handles item-management action menu (`z`) for the selected square item. */
function handleItemManageOptionsModeInput(code: string, key: string): void {
  itemInteractionController.handleItemManageOptionsModeInput(code, key);
}

/** Handles target-user selection for item transfer action. */
function handleItemManageTransferUserModeInput(code: string, key: string): void {
  itemInteractionController.handleItemManageTransferUserModeInput(code, key);
}

/** Handles top-level Shift+Z admin menu action selection. */
function handleAdminMenuModeInput(code: string, key: string): void {
  adminController.handleAdminMenuModeInput(code, key);
}

/** Handles role list selection flow, including add-role entry. */
function handleAdminRoleListModeInput(code: string, key: string): void {
  adminController.handleAdminRoleListModeInput(code, key);
}

/** Handles role permission toggle and delete flow. */
function handleAdminRolePermissionListModeInput(code: string, key: string): void {
  adminController.handleAdminRolePermissionListModeInput(code, key);
}

/** Handles replacement-role selection while deleting a role. */
function handleAdminRoleDeleteReplacementModeInput(code: string, key: string): void {
  adminController.handleAdminRoleDeleteReplacementModeInput(code, key);
}

/** Handles user list selection for change-role/ban/unban flows. */
function handleAdminUserListModeInput(code: string, key: string): void {
  adminController.handleAdminUserListModeInput(code, key);
}

/** Handles role selection for a previously selected user target. */
function handleAdminUserRoleSelectModeInput(code: string, key: string): void {
  adminController.handleAdminUserRoleSelectModeInput(code, key);
}

/** Handles yes/no confirmation for delete-account admin flow. */
function handleAdminUserDeleteConfirmModeInput(code: string, key: string): void {
  adminController.handleAdminUserDeleteConfirmModeInput(code, key);
}

/** Handles text edit for new-role creation from admin role list. */
function handleAdminRoleNameEditModeInput(code: string, key: string, ctrlKey: boolean): void {
  adminController.handleAdminRoleNameEditModeInput(code, key, ctrlKey);
}

const itemPropertyEditor = createItemPropertyEditor({
  selection: itemInteractionController.selection,
  formatItemPropertyEcho: (previous, item, field, value) => itemBehaviorRegistry.formatPropertyEcho(previous, item, field, value),

  openCoordinates: request => coordinateEditor.open(request),
  closeCoordinates: request => coordinateEditor.close(request),
  isCoordinatesActive: request => coordinateEditor.isActive(request),
  openEffects: (id, back) => effectEditor.open('item', id, back),
  state,
  signalingSend: (message) => signaling.send(message as OutgoingMessage),
  getItemPropertyValue,
  itemPropertyLabel,
  isItemPropertyEditable,
  getItemPropertyOptionValues,
  openOptionSelector: (request) => optionSelector.open(request),
  openSoundPicker: (request) => {
    if (!state.session.serverCapabilities.includes('sound_library')) return false;
    soundLibrary.open(request);
    return true;
  },
  closeSoundPicker: (request) => soundLibrary.close(request),
  describeItemPropertyHelp,
  closeOptionSelector: (request) => optionSelector.close(request),
  isOptionSelectorActive: (request) => optionSelector.isActive(request),
  getItemPropertyMetadata,
  isSoundPickerActive: request => soundLibrary.isActive(request),
  applyTextInputEdit,
  setReplaceTextOnNextType,
  onPreviewPropertyChange: (item, key, value) => {
    itemBehaviorRegistry.onPropertyPreviewChange(item, key, value);
  },
  updateStatus,
  sfxUiBlip: () => audio.sfxUiBlip(),
  sfxUiCancel: () => audio.sfxUiCancel(),
});

state.world.subscribe(change => {
  if (change.kind === 'replace') { itemInteractionController.reset(); itemPropertyEditor.reset(); return; }
  if (change.collection !== 'items') return;
  if (change.kind === 'remove') worldAudio.cleanupItem(change.id);
  if (change.kind === 'upsert' && change.current) {
    itemInteractionController.recomputeActiveItemPropertyKeys(change.id);
    itemPropertyEditor.handleItemChange(change.previous, change.current);
  }
  itemPropertyEditor.reconcile();
});

function handleModeInput(input: ModeInput): void {
  if (ui.mode === 'doorKeypad') {
    doorControls.handleKeypadInput(input.code, input.key);
    return;
  }
  if (ui.mode === 'doorSettings' || ui.mode === 'doorSettingsEdit') {
    doorControls.handleSettingsInput(ui.mode, input.code, input.key, input.ctrlKey);
    return;
  }
  if (itemBehaviorRegistry.handleModeInput(ui.mode, input)) {
    return;
  }
  dispatchModeInput({
    mode: ui.mode,
    input,
    handlers: {
      nickname: commandCompose.handle,
      chat: commandCompose.handle,
      micGainEdit: microphoneGain.handle,
      commandPalette: ({ code: currentCode, key: currentKey }) => handleCommandPaletteModeInput(currentCode, currentKey),
      effectSelect: ({ code, key, shiftKey, ctrlKey, altKey }) => effectEditor.key(code, key, shiftKey, ctrlKey, altKey),
      soundLibrary: ({ code, key, shiftKey, ctrlKey }) => soundLibrary.key(code, key, shiftKey, ctrlKey, ui.keysPressed[code] === true),
      helpView: ({ code: currentCode }) => handleHelpViewModeInput(currentCode),
      listUsers: ({ code: currentCode, key: currentKey }) => handleListModeInput(currentCode, currentKey),
      listItems: ({ code: currentCode, key: currentKey }) => handleListItemsModeInput(currentCode, currentKey),
      listLandmarks: ({ code: currentCode, key: currentKey }) => landmarkList.handleInput(currentCode, currentKey),
      addItem: ({ code: currentCode, key: currentKey }) => handleAddItemModeInput(currentCode, currentKey),
      selectItem: ({ code: currentCode, key: currentKey }) => handleSelectItemModeInput(currentCode, currentKey),
      itemManageOptions: ({ code: currentCode, key: currentKey }) => handleItemManageOptionsModeInput(currentCode, currentKey),
      itemManageTransferUser: ({ code: currentCode, key: currentKey }) =>
        handleItemManageTransferUserModeInput(currentCode, currentKey),
      confirmYesNo: ({ code: currentCode, key: currentKey }) => confirmationController.handleInput(currentCode, currentKey),
      coordinateEditor: ({ code, key, ctrlKey }) => coordinateEditor.handleInput(code, key, ctrlKey),
      coordinateAxisEdit: ({ code, key, ctrlKey }) => coordinateEditor.handleInput(code, key, ctrlKey),
      optionSelect: ({ code: currentCode, key: currentKey }) => optionSelector.handleInput(currentCode, currentKey),
      adminMenu: ({ code: currentCode, key: currentKey }) => handleAdminMenuModeInput(currentCode, currentKey),
      adminGridSettings: ({ code, key, ctrlKey }) => gridSettingsController.handleInput(code, key, ctrlKey),
      adminGridSettingsEdit: ({ code, key, ctrlKey }) => gridSettingsController.handleInput(code, key, ctrlKey),
      adminRoleList: ({ code: currentCode, key: currentKey }) => handleAdminRoleListModeInput(currentCode, currentKey),
      adminRolePermissionList: ({ code: currentCode, key: currentKey }) =>
        handleAdminRolePermissionListModeInput(currentCode, currentKey),
      adminRoleDeleteReplacement: ({ code: currentCode, key: currentKey }) =>
        handleAdminRoleDeleteReplacementModeInput(currentCode, currentKey),
      adminUserList: ({ code: currentCode, key: currentKey }) => handleAdminUserListModeInput(currentCode, currentKey),
      adminUserRoleSelect: ({ code: currentCode, key: currentKey }) => handleAdminUserRoleSelectModeInput(currentCode, currentKey),
      adminUserDeleteConfirm: ({ code: currentCode, key: currentKey }) => handleAdminUserDeleteConfirmModeInput(currentCode, currentKey),
      adminRoleNameEdit: ({ code: currentCode, key: currentKey, ctrlKey: currentCtrlKey }) =>
        handleAdminRoleNameEditModeInput(currentCode, currentKey, currentCtrlKey),
      checkpointMenu: ({ code, key }) => worldBuilderController.handleCheckpointInput(code, key),
      checkpointLabel: ({ code, key, ctrlKey }) => worldBuilderController.handleCheckpointInput(code, key, ctrlKey),
      checkpointList: ({ code, key }) => worldBuilderController.handleCheckpointInput(code, key),
      checkpointPreview: ({ code, key }) => worldBuilderController.handleCheckpointInput(code, key),
      worldBuilder: ({ code: currentCode, key: currentKey }) => worldBuilderController.handleRoot(currentCode, currentKey),
      worldBuilderPreset: ({ code: currentCode, key: currentKey }) => worldBuilderController.handlePreset(currentCode, currentKey),
      worldBuilderDirection: ({ code: currentCode, key: currentKey }) => worldBuilderController.handleDirection(currentCode, currentKey),
      worldBuilderWallList: ({ code: currentCode, key: currentKey }) => worldBuilderController.handleWallList(currentCode, currentKey),
      worldBuilderIssues: ({ code, key }) => worldBuilderController.handleIssues(code, key),
      worldBuilderWallActions: ({ code: currentCode, key: currentKey }) => worldBuilderController.handleWallActions(currentCode, currentKey),
      worldBuilderPropertyList: ({ code: currentCode, key: currentKey }) => worldBuilderController.handlePropertyList(currentCode, currentKey),
      worldBuilderRegionList: ({ code, key }) => worldBuilderController.handleRegionList(code, key),
      worldBuilderTravelatorList: ({ code, key }) => worldBuilderController.travelators.handleList(code, key),
      worldBuilderTravelatorActions: ({ code, key }) => worldBuilderController.travelators.handleActions(code, key),
      worldBuilderTravelatorEdit: ({ code, key, ctrlKey }) => worldBuilderController.travelators.handleEdit(code, key, ctrlKey),
      worldBuilderInclineList: ({ code, key }) => worldBuilderController.inclines.handleList(code, key),
      worldBuilderInclineActions: ({ code, key }) => worldBuilderController.inclines.handleActions(code, key),
      worldBuilderInclineEdit: ({ code, key, ctrlKey }) => worldBuilderController.inclines.handleEdit(code, key, ctrlKey),
      worldBuilderElevatorList: ({ code, key }) => worldBuilderController.elevators.handleList(code, key),
      worldBuilderElevatorActions: ({ code, key }) => worldBuilderController.elevators.handleActions(code, key),
      worldBuilderElevatorEdit: ({ code, key, ctrlKey }) => worldBuilderController.elevators.handleEdit(code, key, ctrlKey),
      worldBuilderPlatformList: ({ code, key }) => worldBuilderController.handlePlatformList(code, key),
      worldBuilderPlatformActions: ({ code, key }) => worldBuilderController.handlePlatformActions(code, key),
      worldBuilderPlatformEdit: ({ code, key, ctrlKey }) => worldBuilderController.handlePlatformEdit(code, key, ctrlKey),
      worldBuilderRegionActions: ({ code, key }) => worldBuilderController.handleRegionActions(code, key),
      worldBuilderRegionEdit: ({ code, key, ctrlKey }) => worldBuilderController.handleRegionEdit(code, key, ctrlKey),
      worldBuilderAmbianceList: ({ code, key }) => worldBuilderController.handleAmbianceList(code, key),
      worldBuilderAmbianceActions: ({ code, key }) => worldBuilderController.handleAmbianceActions(code, key),
      worldBuilderAmbianceEdit: ({ code, key, ctrlKey }) => worldBuilderController.handleAmbianceEdit(code, key, ctrlKey),
      worldBuilderPropertyEdit: ({ code: currentCode, key: currentKey, ctrlKey: currentCtrlKey }) =>
        worldBuilderController.handlePropertyEdit(currentCode, currentKey, currentCtrlKey),
      itemProperties: ({ code: currentCode, key: currentKey }) =>
        itemPropertyEditor.handleItemPropertiesModeInput(currentCode, currentKey),
      itemPropertyEdit: ({ code: currentCode, key: currentKey, ctrlKey: currentCtrlKey }) =>
        itemPropertyEditor.handleItemPropertyEditModeInput(currentCode, currentKey, currentCtrlKey),
    },
    onNormalMode: handleNormalModeInput,
  });
}

const deviceSettings = createDeviceSettingsDialog({
  dialog: dom.settingsModal,
  firstControl: dom.audioInputSelect,
  fallbackFocus: () => state.session.running ? dom.canvas : dom.settingsButton,
  ownsCapture: () => !mediaSession.getOutboundStream() && (!state.session.running || state.session.commandAccess?.toggleMute !== true),
  canCapture: () => !state.session.running || authController.getVoiceSendAllowed(),
  ensureCapture: () => microphoneCapture.ensureForLocalUse(),
  canReleaseCapture: () => !audio.isLoopbackEnabled() && state.session.commandAccess?.toggleMute !== true,
  releaseCapture: stopLocalMedia,
  populateDevices: () => mediaSession.populateAudioDevices(),
});

function getMobileTextEntry(): MobileTextEntry | null {
  if (ui.mode === 'coordinateAxisEdit') return coordinateEditor.getTextEntry();
  const itemTextEntry = itemBehaviorRegistry.getTextEntry();
  if (itemTextEntry) return itemTextEntry;
  if (ui.mode === 'doorKeypad') return doorControls.getKeypadTextEntry();
  if (ui.mode === 'doorSettingsEdit') return doorControls.getSettingsTextEntry();
  if (ui.mode === 'adminGridSettingsEdit') return gridSettingsController.getTextEntry();
  if (ui.mode === 'effectSelect') return effectEditor.getTextEntry();
  if (ui.mode === 'soundLibrary') return soundLibrary.getTextEntry();
  const maxLength = textInputMaxLengthForMode(ui.mode);
  if (maxLength === null) return null;
  if (ui.mode === 'chat' || ui.mode === 'nickname') return commandCompose.getTextEntry();
  if (ui.mode === 'micGainEdit') return microphoneGain.getTextEntry();
  if (ui.mode === 'itemPropertyEdit') {
    return itemPropertyEditor.getTextEntry();
  }
  if (ui.mode === 'checkpointLabel') {
    return worldBuilderController.getCheckpointTextEntry();
  }
  if (ui.mode === 'worldBuilderRegionEdit') {
    return worldBuilderController.getRegionTextEntry();
  }
  const draftEditor = worldBuilderController.draftTextEditor(ui.mode);
  if (draftEditor) return draftEditor.getTextEntry();
  if (ui.mode === 'worldBuilderPlatformEdit') {
    return worldBuilderController.getPlatformTextEntry();
  }
  if (ui.mode === 'worldBuilderAmbianceEdit') {
    return worldBuilderController.getAmbianceTextEntry();
  }
  if (ui.mode === 'worldBuilderPropertyEdit') {
    return worldBuilderController.getWallTextEntry();
  }
  return adminController.getRoleNameTextEntry();
}

function pressMobileDirection(code: 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight'): void {
  if (!state.session.running || ui.mode !== 'normal' || activeTeleport || teleportTransition.isActive()) return;
  ui.setKeyPressed(code, true);
}

function releaseMobileDirection(code: 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight'): void {
  ui.setKeyPressed(code, false);
}

function getMobileCommands(): MobileCommand[] {
  return getAvailableCommandPaletteEntriesForMode(ui.mode).map((command) => ({
    id: command.id,
    label: command.label,
    section: command.section,
    tooltip: command.tooltip,
    run: command.run,
  }));
}

function requestMobileCommands(apply: (commands: MobileCommand[]) => void): void {
  if (ui.mode === 'normal') {
    if (!requestNormalCommands(() => apply(getMobileCommands()))) apply([]);
    return;
  }
  if (ui.mode === 'listItems') {
    const itemId = selectedReadoutId('items');
    if (!itemId) { apply([]); return; }
    itemActionRequests.request(itemId, false, () => {
      if (!state.session.running || ui.mode !== 'listItems' || selectedReadoutId('items') !== itemId) return;
      apply(getMobileCommands());
    });
    return;
  }
  apply(getMobileCommands());
}

setupKeyboardInputHandlers({
  ui,
  isRunning: () => state.session.running,
  dom: {
    settingsModal: dom.settingsModal,
    settingsButton: dom.settingsButton,
    mobileCommandDialog: dom.mobileCommandDialog,
    canvas: dom.canvas,
  },
  isTextEditingMode,
  closeSettings: deviceSettings.close,
  hasBlockedArrowTeleport: (code, shiftKey) => Boolean((activeTeleport || teleportTransition.isActive())
    && (code.startsWith('Arrow') || (ui.mode === 'normal' && (CLIMBING_KEYS.has(code) || (!shiftKey && WALKING_LETTERS.has(code)))))),
  handleModeInput,
  canOpenCommandPaletteInMode,
  openCommandPalette,
  onPointerContextMenu: openPointerItemMenu,
  getModeKeyUpTarget: (activeMode) => itemBehaviorRegistry.getModeKeyUpTarget(activeMode, commandPaletteReturnMode),
  onModeKeyUp: (mode, { code, shiftKey }) => {
    itemBehaviorRegistry.handleModeKeyUp(mode, {
      code,
      shiftKey,
    });
  },
  onReleaseAllKeys: () => { movementInput.clear(); itemBehaviorRegistry.releaseHeldKeys(); },
  onClimbKeyDown: direction => executeGridCommand(climbCommand[direction]),
  pasteIntoActiveTextInput,
  updateStatus,
  setReplaceTextOnNextType,
});
mobileControls = setupMobileControls({
  dom: {
    container: dom.mobileControls,
    body: dom.mobileControlsBody,
    toggle: dom.mobileControlsToggle,
    enabled: dom.mobileControlsEnabled,
    up: dom.mobileUp,
    down: dom.mobileDown,
    left: dom.mobileLeft,
    right: dom.mobileRight,
    use: dom.mobileUse,
    back: dom.mobileBack,
    chat: dom.mobileChat,
    commands: dom.mobileCommands,
    mute: dom.mobileMute,
    commandDialog: dom.mobileCommandDialog,
    selectedUserRow: dom.mobileSelectedUserRow,
    commandTitle: dom.mobileCommandTitle,
    commandList: dom.mobileCommandList,
    commandClose: dom.mobileCommandClose,
    textForm: dom.mobileTextEntry,
    textLabel: dom.mobileTextEntryLabel,
    textInput: dom.mobileTextInput,
    textSubmit: dom.mobileTextSubmit,
    textCancel: dom.mobileTextCancel,
  },
  getRunning: () => state.session.running,
  getMode: () => ui.mode,
  getMuted: () => mediaSession.getMuted(),
  getCommands: getMobileCommands,
  getCommandContext: () => {
    const selected = ui.mode === 'listItems' ? selectedReadoutId('items')
      : ui.mode === 'listUsers' ? selectedReadoutId('users') : '';
    return JSON.stringify([state.player.id, ui.mode, selected, deviceSettings.isOpen()]);
  },
  isCommandAvailable: id => !deviceSettings.isOpen() && getMobileCommands().some(row => row.id === id),
  requestCommands: requestMobileCommands,
  canRequestCommands: (mode) => mode === 'normal' || mode === 'listItems',
  getSelectedUserLabel: () => {
    const peer = ui.mode === 'listUsers' ? selectedUser() : undefined;
    return peer ? userListLabel(peer) : null;
  },
  dispatchInput: handleModeInput,
  pressDirection: pressMobileDirection,
  releaseDirection: releaseMobileDirection,
  openChat: () => executeGridCommand('openChat'),
  focusGrid,
  toggleMute: () => executeGridCommand('toggleMute'),
  getTextEntry: getMobileTextEntry,
  canFocusTextEntry: () => !deviceSettings.isOpen(),
  setTextEntry: (value, cursor) => {
    if (ui.mode === 'doorKeypad') {
      doorControls.setKeypadText(value);
      return;
    }
    if (ui.mode === 'doorSettingsEdit') {
      doorControls.setSettingsText(value, cursor);
      return;
    }
    if (ui.mode === 'chat' && value !== ui.nicknameInput) commandCompose.resetDelivery();
    ui.setDraft(value, cursor);
    ui.replaceTextOnNextType = false;
  },
  loadEnabled: () => settings.loadMobileControlsEnabled(),
  saveEnabled: (value) => settings.saveMobileControlsEnabled(value),
  loadExpanded: () => settings.loadMobileControlsExpanded(),
  saveExpanded: (value) => settings.saveMobileControlsExpanded(value),
});
setupDomUiHandlers({
  dom,
  updateConnectAvailability,
  connect,
  disconnect,
  openSettings: () => { commandText.cancel(); deviceSettings.open(); },
  closeSettings: deviceSettings.close,
  updateStatus,
  getGridName: () => activeGridName,
  sfxUiBlip: () => audio.sfxUiBlip(),
  setupLocalMedia,
  setPreferredInput: (id, name) => {
    mediaSession.setPreferredInput(id, name);
  },
  setPreferredOutput: (id, name) => {
    mediaSession.setPreferredOutput(id, name);
  },
  updateDeviceSummary,
  setOutputDevice: (id) => peerManager.setOutputDevice(id),
});
authController.setupUiHandlers({
  connect,
});
authController.initializeUi();
updateDeviceSummary();
if (isVersionReloadedSession()) setConnectionStatus('Client updated, please reconnect.');
void loadGridBranding(withBase('auth/session/branding'), dom.connectionStatus, applyGridName, () => !receivedGridBranding);

// Pointer item actions use the same command palette and confirmation controls as keyboard actions.
function openPointerItemMenu(event: MouseEvent): void {
  if (state.session.running && ((ui.mode === 'effectSelect' && effectEditor.getTextEntry() === null)
    || (ui.mode === 'soundLibrary' && soundLibrary.getTextEntry() === null)
    || itemBehaviorRegistry.canOpenModeCommandPalette(ui.mode)
    || activeTextInserts().length > 0)) {
    event.preventDefault();
    dom.canvas.focus();
    openCommandPalette();
    return;
  }
  if (!state.session.running || !['normal', 'listItems'].includes(ui.mode)) return;
  const cell = renderer.cellAtPointer(event.clientX, event.clientY);
  if (!cell) return;
  event.preventDefault();
  dom.canvas.focus();
  itemActionRequests.request(undefined, false, () => {
    const items = getCurrentInteractionItems();
    if (!items.length) return;
    if (items.length === 1) { openItemContext(items[0].id); return; }
    optionSelector.open({ title: 'Item actions', options: items.map((item) => ({ id: item.id, label: itemLabel(item) })),
      onSelect: openItemContext, onCancel: () => { ui.mode = 'normal'; },
    });
  }, [cell[0], cell[1], state.player.z]);
}
