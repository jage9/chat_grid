export type SelectionContext = 'pickupDrop' | 'delete' | 'edit' | 'use' | 'secondaryUse' | 'inspect' | 'manage' | null;

export type GameMode =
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
  | 'effectSelect'
  | 'soundLibrary'
  | 'listUsers'
  | 'listItems'
  | 'addItem'
  | 'selectItem'
  | 'itemProperties'
  | 'itemPropertyEdit'
  | 'optionSelect'
  | 'itemManageOptions'
  | 'itemManageTransferUser'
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
  | 'worldBuilderTravelatorList'
  | 'worldBuilderTravelatorActions'
  | 'worldBuilderTravelatorEdit'
  | 'worldBuilderInclineList'
  | 'worldBuilderInclineActions'
  | 'worldBuilderInclineEdit'
  | 'worldBuilderPlatformList'
  | 'worldBuilderPlatformActions'
  | 'worldBuilderPlatformEdit'
  | 'worldBuilderAmbianceList'
  | 'worldBuilderAmbianceActions'
  | 'worldBuilderAmbianceEdit'
  | 'pianoUse';

/** Device-owned focus, held keys, selection and unsaved text. */
export type InterfaceState = {
  mode: GameMode;
  keysPressed: Record<string, boolean>;
  nicknameInput: string;
  cursorPos: number;
  cursorVisible: boolean;
  sortedPeerIds: string[];
  listIndex: number;
  sortedItemIds: string[];
  itemListIndex: number;
  selectedItemIds: string[];
  selectionContext: SelectionContext;
  selectedItemIndex: number;
  selectedItemId: string | null;
  itemPropertyKeys: string[];
  itemPropertyIndex: number;
  editingPropertyKey: string | null;
  addItemTypeIndex: number;
};

export function createInterfaceState(): InterfaceState {
  return {
    mode: 'normal', keysPressed: {}, nicknameInput: '', cursorPos: 0, cursorVisible: true,
    sortedPeerIds: [], listIndex: 0, sortedItemIds: [], itemListIndex: 0, selectedItemIds: [],
    selectionContext: null, selectedItemIndex: 0, selectedItemId: null, itemPropertyKeys: [],
    itemPropertyIndex: 0, editingPropertyKey: null, addItemTypeIndex: 0,
  };
}
