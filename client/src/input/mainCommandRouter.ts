/**
 * Declarative command ids for the primary gameplay input mode.
 */
export type MainModeCommand =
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
  | 'addItem'
  | 'locateNearestItem'
  | 'listItems'
  | 'pickupDropItem'
  | 'speakHeldItems'
  | 'openItemManagement'
  | 'editItem'
  | 'inspectItem'
  | 'pingServer'
  | 'locateNearestUser'
  | 'listUsers'
  | 'openHelp'
  | 'openChat'
  | 'openPrivateChat'
  | 'openAdminMenu'
  | 'openWorldBuilder'
  | 'chatPrev'
  | 'chatNext'
  | 'chatFirst'
  | 'chatLast'
  | 'escape';

export type KeyBindings = Readonly<Record<string, string>>;

/** Resolve a normalized key against the bindings from this grid's welcome. */
export function resolveMainModeCommand(bindings: KeyBindings, code: string, shiftKey: boolean): string | null {
  const chord = (shiftKey ? 'Shift+' : '') + code;
  return Object.hasOwn(bindings, chord) ? bindings[chord] : null;
}
