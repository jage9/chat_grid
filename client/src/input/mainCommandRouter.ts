/**
 * Declarative command ids for the primary gameplay input mode.
 */
export type MainModeCommand =
  | 'climbUp'
  | 'climbDown'
  | 'editNickname'
  | 'toggleMute'
  | 'toggleOutputMode'
  | 'toggleHrtf'
  | 'turnLeft'
  | 'turnRight'
  | 'toggleLoopback'
  | 'toggleVoiceLayer'
  | 'toggleItemLayer'
  | 'toggleMediaLayer'
  | 'toggleWorldLayer'
  | 'toggleNavigationLayer'
  | 'masterVolumeUp'
  | 'masterVolumeDown'
  | 'openEffectSelect'
  | 'effectValueUp'
  | 'effectValueDown'
  | 'speakCoordinates'
  | 'speakFacing'
  | 'openMicGainEdit'
  | 'calibrateMicrophone'
  | 'useItem'
  | 'secondaryUseItem'
  | 'speakUsers'
  | 'openNamedActions'
  | 'addItem'
  | 'locateNearestItem'
  | 'listItems'
  | 'pickupDropItem'
  | 'listInventory'
  | 'openItemManagement'
  | 'editItem'
  | 'inspectItem'
  | 'pingServer'
  | 'locateNearestUser'
  | 'listUsers'
  | 'locateNearestLandmark'
  | 'listLandmarks'
  | 'openHelp'
  | 'openChat'
  | 'openPrivateChat'
  | 'openAdminMenu'
  | 'openWorldBuilder'
  | 'chatPrev'
  | 'chatNext'
  | 'chatFirst'
  | 'chatLast'
  | 'bufferPrevious'
  | 'bufferNext'
  | 'bufferFirst'
  | 'bufferLast'
  | 'escape';

export const climbCommand = { up: 'climbUp', down: 'climbDown' } as const;

/**
 * Maps raw key events to a semantic command for main mode handling.
 */
export function resolveMainModeCommand(code: string, shiftKey: boolean): MainModeCommand | null {
  if (code === 'KeyN') return shiftKey ? null : 'editNickname';
  if (code === 'KeyM') return shiftKey ? 'toggleOutputMode' : 'toggleMute';
  if (code === 'Digit1') return shiftKey ? 'toggleLoopback' : 'toggleVoiceLayer';
  if (code === 'Digit2') return shiftKey ? null : 'toggleItemLayer';
  if (code === 'Digit3') return shiftKey ? null : 'toggleMediaLayer';
  if (code === 'Digit4') return shiftKey ? 'toggleHrtf' : 'toggleWorldLayer';
  if (code === 'Digit5') return shiftKey ? null : 'toggleNavigationLayer';
  if (code === 'KeyQ') return shiftKey ? null : 'turnLeft';
  if (code === 'KeyE') return shiftKey ? 'openEffectSelect' : 'turnRight';
  if (code === 'Equal') return shiftKey ? 'effectValueUp' : 'masterVolumeUp';
  if (code === 'Minus') return shiftKey ? 'effectValueDown' : 'masterVolumeDown';
  if (code === 'NumpadAdd') return 'masterVolumeUp';
  if (code === 'NumpadSubtract') return 'masterVolumeDown';
  if (code === 'KeyF') return shiftKey ? null : 'speakFacing';
  if (code === 'KeyC') return shiftKey ? null : 'speakCoordinates';
  if (code === 'KeyV') return shiftKey ? 'calibrateMicrophone' : 'openMicGainEdit';
  if (code === 'Enter') return shiftKey ? 'secondaryUseItem' : 'useItem';
  if (code === 'KeyU') return shiftKey ? 'speakUsers' : 'openNamedActions';
  if (code === 'KeyA') return shiftKey ? 'addItem' : null;
  if (code === 'KeyI') return shiftKey ? 'listItems' : 'locateNearestItem';
  if (code === 'KeyD') return shiftKey ? 'pickupDropItem' : null;
  if (code === 'KeyH') return shiftKey ? null : 'listInventory';
  if (code === 'KeyO') return shiftKey ? 'inspectItem' : 'editItem';
  if (code === 'KeyP') return shiftKey ? null : 'pingServer';
  if (code === 'KeyL') return shiftKey ? 'listUsers' : 'locateNearestUser';
  if (code === 'KeyR') return shiftKey ? 'listLandmarks' : 'locateNearestLandmark';
  if (code === 'Slash') return shiftKey ? 'openHelp' : 'openChat';
  if (code === 'Quote') return shiftKey ? null : 'openPrivateChat';
  if (code === 'KeyZ') return shiftKey ? 'openAdminMenu' : 'openItemManagement';
  if (code === 'KeyW') return shiftKey ? 'openWorldBuilder' : null;
  if (code === 'Comma') return shiftKey ? 'chatFirst' : 'chatPrev';
  if (code === 'Period') return shiftKey ? 'chatLast' : 'chatNext';
  if (code === 'BracketLeft') return shiftKey ? 'bufferFirst' : 'bufferPrevious';
  if (code === 'BracketRight') return shiftKey ? 'bufferLast' : 'bufferNext';
  if (code === 'Escape') return shiftKey ? null : 'escape';
  return null;
}

/** Commands explicitly available in every grid mode without active text entry. */
const GLOBAL_COMMANDS: ReadonlySet<MainModeCommand> = new Set([
  'chatPrev', 'chatNext', 'chatFirst', 'chatLast',
  'bufferPrevious', 'bufferNext', 'bufferFirst', 'bufferLast',
  'masterVolumeUp', 'masterVolumeDown',
]);

export function resolveGlobalCommand(code: string, shiftKey: boolean): MainModeCommand | null {
  const command = resolveMainModeCommand(code, shiftKey);
  return command !== null && GLOBAL_COMMANDS.has(command) ? command : null;
}
