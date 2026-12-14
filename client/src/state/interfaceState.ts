export type GameMode =
  | `item:${string}/${string}`
  | 'coordinateEditor'
  | 'coordinateAxisEdit'
  | 'normal'
  | 'commandPalette'
  | 'helpView'
  | 'nickname'
  | 'chat'
  | 'itemInteraction'
  | 'itemInteractionText'
  | 'micGainEdit'
  | 'itemTemplateText'
  | 'effectSelect'
  | 'soundLibrary'
  | 'listUsers'
  | 'listItems'
  | 'listLandmarks'
  | 'addItem'
  | 'selectItem'
  | 'itemProperties'
  | 'itemPropertyEdit'
  | 'optionSelect'
  | 'itemManageOptions'
  | 'confirmYesNo'
  | 'adminMenu'
  | 'adminGridSettings'
  | 'adminGridSettingsEdit'
  | 'adminRoleList'
  | 'adminRolePermissionList'
  | 'adminRoleDeleteReplacement'
  | 'adminUserList'
  | 'adminUserRoleSelect'
  | 'adminUserDeleteConfirm'
  | 'adminRoleNameEdit'
  | 'worldBuilder'
  | 'checkpointMenu'
  | 'checkpointLabel'
  | 'checkpointList'
  | 'checkpointPreview'
  | 'worldBuilderPreset'
  | 'worldBuilderDirection'
  | 'worldBuilderWallList'
  | 'worldBuilderIssues'
  | 'worldBuilderWallActions'
  | 'worldBuilderPropertyList'
  | 'worldBuilderPropertyEdit'
  | 'doorSettings'
  | 'doorSettingsEdit'
  | 'doorKeypad'
  | 'worldBuilderRegionList'
  | 'worldBuilderRegionActions'
  | 'worldBuilderRegionEdit'
  | 'worldBuilderChannelList'
  | 'worldBuilderChannelActions'
  | 'worldBuilderChannelEdit'
  | 'worldBuilderTravelatorList'
  | 'worldBuilderTravelatorActions'
  | 'worldBuilderTravelatorEdit'
  | 'worldBuilderInclineList'
  | 'worldBuilderInclineActions'
  | 'worldBuilderInclineEdit'
  | 'worldBuilderElevatorList'
  | 'worldBuilderElevatorActions'
  | 'worldBuilderElevatorEdit'
  | 'worldBuilderPlatformList'
  | 'worldBuilderPlatformActions'
  | 'worldBuilderPlatformEdit'
  | 'worldBuilderAmbianceList'
  | 'worldBuilderAmbianceActions'
  | 'worldBuilderAmbianceEdit'
  | 'pianoUse';

/** Shared editing buffer. Domain controllers own field constraints and commit rules. */
export type TextDraft = { nicknameInput: string; cursorPos: number };

/** Own browser interaction state for keyboard, touch, and the grid's text overlay. */
export class InterfaceState implements TextDraft {
  mode: GameMode = 'normal';
  nicknameInput = '';
  cursorPos = 0;
  replaceTextOnNextType = false;
  private readonly heldKeys: Record<string, boolean> = {};

  get keysPressed(): Readonly<Record<string, boolean>> {
    return this.heldKeys;
  }

  setKeyPressed(code: string, pressed: boolean): void {
    this.heldKeys[code] = pressed;
  }

  releaseKeys(codes: Iterable<string> = Object.keys(this.heldKeys)): void {
    for (const code of codes) this.setKeyPressed(code, false);
  }

  resetNavigation(): void {
    this.mode = 'normal';
    for (const code of Object.keys(this.heldKeys)) delete this.heldKeys[code];
  }

  setDraft(value: string, cursor = value.length): void {
    this.nicknameInput = value;
    this.cursorPos = cursor;
  }

  isCursorVisible(now = Date.now()): boolean {
    return Math.floor(now / 500) % 2 === 0;
  }
}
