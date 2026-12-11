import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import type { MobileTextEntry } from './mobileController';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import { formatPropertyRow } from './propertyControls';
import { createPendingAnnouncement } from './pendingAnnouncement';

export type AdminMenuAction = {
  id: string;
  label: string;
  tooltip?: string;
};

export type AdminRoleSummary = Extract<IncomingMessage, { type: 'admin_roles_list' }>['roles'][number];

type AdminRoleActions = Extract<IncomingMessage, { type: 'admin_roles_list' }>['roleActions'];

export type AdminUserSummary = Extract<IncomingMessage, { type: 'admin_users_list' }>['users'][number];

type AdminMutation = Extract<OutgoingMessage, { type: 'admin_role_create' | 'admin_role_delete' | 'admin_role_update_permissions' | 'admin_user_set_role' | 'admin_user_ban' | 'admin_user_unban' | 'admin_user_delete' }>;

type AdminPendingUserAction = 'set_role' | 'ban' | 'unban' | 'delete_account' | null;
type PendingAdminList = { id: string; type: 'users'; action: AdminPendingUserAction; mode: GameMode } | { id: string; type: 'roles'; forUser: boolean; mode: GameMode } | null;

type AdminControllerDeps = {
  state: {
    mode: GameMode;
    nicknameInput: string;
    cursorPos: number;
  };
  signalingSend: (message: OutgoingMessage) => void;
  announceMenuEntry: (title: string, firstOption: string) => void;
  updateStatus: (message: string) => void;
  sfxUiBlip: () => void;
  sfxUiCancel: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, allowReplaceOnNextType?: boolean) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
  openGridSettings?: () => void;
};

/**
 * Creates the admin menu/runtime controller so `main.ts` can treat admin flows as one subsystem.
 */
export function createAdminController(deps: AdminControllerDeps): {
  setServerAdminMenuActions: (actions: Array<{ id: string; label: string; tooltip?: string }> | null | undefined) => void;
  getAvailableAdminActions: () => AdminMenuAction[];
  openAdminMenu: (announce?: boolean) => void;
  handleAdminRolesList: (message: Extract<IncomingMessage, { type: 'admin_roles_list' }>) => void;
  handleAdminUsersList: (message: Extract<IncomingMessage, { type: 'admin_users_list' }>) => void;
  handleAdminActionResult: (message: Extract<IncomingMessage, { type: 'admin_action_result' }>) => void;
  handleAdminMenuModeInput: (code: string, key: string) => void;
  handleAdminRoleListModeInput: (code: string, key: string) => void;
  handleAdminRolePermissionListModeInput: (code: string, key: string) => void;
  handleAdminRoleDeleteReplacementModeInput: (code: string, key: string) => void;
  handleAdminUserListModeInput: (code: string, key: string) => void;
  handleAdminUserRoleSelectModeInput: (code: string, key: string) => void;
  handleAdminUserDeleteConfirmModeInput: (code: string, key: string) => void;
  handleAdminRoleNameEditModeInput: (code: string, key: string, ctrlKey: boolean) => void;
  getRoleNameTextEntry: () => MobileTextEntry | null;
  resetPendingLists: () => void;
} {
  const adminMenuActions: AdminMenuAction[] = [];
  let serverAdminMenuActions: AdminMenuAction[] = [];
  const menuNavigation = createMenuCursor();
  let adminRoles: AdminRoleSummary[] = [];
  const roleNavigation = createMenuCursor();
  let adminRoleActions: AdminRoleActions | null = null;
  let adminPermissionKeys: string[] = [];
  let adminPermissionTooltips: Record<string, string> = {};
  const permissionNavigation = createMenuCursor();
  const replacementNavigation = createMenuCursor();
  let adminUsers: AdminUserSummary[] = [];
  const userNavigation = createMenuCursor();
  let adminPendingUserAction: AdminPendingUserAction = null;
  let adminSelectedRoleId: number | null = null;
  let adminSelectedUserId = '';
  const mutations = new Map<string, { packet: AdminMutation; mode: GameMode }>();
  let selectedRoot = '';
  let roleNameRequestId: string | null = null;
  const confirmationNavigation = createMenuCursor();
  let pendingList: PendingAdminList = null;
  let listRequestSequence = 0;
  const roleChoiceNavigation = createMenuCursor();
  const fieldEditor = createFieldEditorSession({ state: deps.state, status: deps.updateStatus,
    cue: ok => ok ? deps.sfxUiBlip() : deps.sfxUiCancel(), text: deps.applyTextInputEdit,
    setReplace: deps.setReplaceTextOnNextType, enter: () => { deps.state.mode = 'adminRoleNameEdit'; } });
  const feedback = { updateStatus: deps.updateStatus, blip: deps.sfxUiBlip, helpBlip: deps.sfxUiBlip };
  const selectedRole = () => adminRoles.find(role => role.id === adminSelectedRoleId);
  const roleRows = () => [
    ...adminRoles.map(role => ({ id: `role:${role.id}`, label: `${role.name}, ${role.userCount}`, role, tooltip: '' })),
    ...(adminRoleActions ? [{ id: 'add', label: adminRoleActions.add.label, role: undefined, tooltip: adminRoleActions.add.tooltip }] : []),
  ];
  const permissionRows = () => [...adminPermissionKeys, '__delete_role__'].map(id => ({ id }));
  const roleChoices = () => adminRoles.map(role => ({ id: String(role.id), name: role.name }));
  const replacements = () => (selectedRole()?.replacementRoles ?? []).map(name => ({ id: String(adminRoles.find(role => role.name === name)?.id ?? name), name }));
  const loading = createPendingAnnouncement(deps.updateStatus);
  const saving = createPendingAnnouncement(deps.updateStatus);

  function requestRoles(forUser: boolean, mode: GameMode): void {
    if (!forUser && mode === 'adminMenu') roleNavigation.reset();
    const requestId = `admin-list-${++listRequestSequence}`;
    pendingList = { id: requestId, type: 'roles', forUser, mode };
    loading.start('Loading roles...', () => pendingList?.id === requestId && deps.state.mode === mode);
    deps.signalingSend({ type: 'admin_roles_list', requestId, ...(forUser && { userId: adminSelectedUserId }) });
  }

  function requestUsers(action: AdminPendingUserAction, refresh = false): void {
    const requestId = `admin-list-${++listRequestSequence}`;
    if (!refresh) userNavigation.reset();
    pendingList = { id: requestId, type: 'users', action, mode: deps.state.mode };
    const mode = deps.state.mode;
    loading.start('Loading users...', () => pendingList?.id === requestId && deps.state.mode === mode);
    deps.signalingSend({ type: 'admin_users_list', action: action ?? undefined, requestId });
  }

  function mutate(packet: AdminMutation, mode: GameMode = deps.state.mode, progress?: string): string {
    const requestId = 'admin-edit-' + ++listRequestSequence;
    mutations.set(requestId, { packet, mode });
    deps.signalingSend({ ...packet, requestId });
    if (progress) saving.start(progress, () => mutations.has(requestId) && deps.state.mode === mode);
    return requestId;
  }

  function resetPendingLists(): void {
    loading.cancel();
    saving.cancel();
    fieldEditor.reset();
    mutations.clear();
    roleNameRequestId = null;
    selectedRoot = '';
    pendingList = null;
    adminPendingUserAction = null;
  }

  function setServerAdminMenuActions(actions: Array<{ id: string; label: string; tooltip?: string }> | null | undefined): void {
    serverAdminMenuActions = (actions || [])
      .map((entry) => ({
        id: String(entry.id || '').trim(),
        label: String(entry.label || '').trim(),
        tooltip: typeof entry.tooltip === 'string' && entry.tooltip.trim().length > 0 ? entry.tooltip.trim() : undefined,
      }))
      .filter((entry) => entry.id.length > 0 && entry.label.length > 0);
    if (deps.state.mode.startsWith('admin')) {
      adminMenuActions.splice(0, adminMenuActions.length, ...serverAdminMenuActions);
      menuNavigation.reconcile(adminMenuActions);
      if (!adminMenuActions.length || (selectedRoot && !adminMenuActions.some(action => action.id === selectedRoot))) {
        resetPendingLists();
        deps.state.mode = adminMenuActions.length ? 'adminMenu' : 'normal';
      }
    }
  }

  function getAvailableAdminActions(): AdminMenuAction[] {
    return [...serverAdminMenuActions];
  }

  function openAdminMenu(announce = true): void {
    resetPendingLists();
    const actions = getAvailableAdminActions();
    if (actions.length === 0) {
      if (announce) { deps.updateStatus('No user or admin actions available.'); deps.sfxUiCancel(); }
      else deps.state.mode = 'normal';
      return;
    }
    adminMenuActions.splice(0, adminMenuActions.length, ...actions);
    menuNavigation.open(adminMenuActions);
    deps.state.mode = 'adminMenu';
    if (announce) deps.announceMenuEntry('Administration', adminMenuActions[0].label);
  }

  function handleAdminRolesList(message: Extract<IncomingMessage, { type: 'admin_roles_list' }>): void {
    if (!pendingList || pendingList.type !== 'roles' || message.requestId !== pendingList.id || deps.state.mode !== pendingList.mode) return;
    const forUser = pendingList.forUser;
    loading.cancel();
    pendingList = null;
    adminRoles = message.roles;
    adminRoleActions = message.roleActions;
    adminPermissionKeys = message.permissionKeys;
    adminPermissionTooltips = { ...(message.permissionTooltips ?? {}) };
    if (forUser && adminPendingUserAction === 'set_role' && adminSelectedUserId) {
      deps.state.mode = 'adminUserRoleSelect';
      const selectedUser = adminUsers.find((entry) => entry.id === adminSelectedUserId);
      roleChoiceNavigation.open(roleChoices(), String(adminRoles.find(role => role.name === selectedUser?.role)?.id ?? ''));
      const first = adminRoles[0];
      if (first && adminRoles[roleChoiceNavigation.index]) {
        deps.announceMenuEntry('Roles', adminRoles[roleChoiceNavigation.index].name);
      } else {
        deps.updateStatus('No roles available.');
        deps.sfxUiCancel();
        deps.state.mode = 'normal';
        adminPendingUserAction = null;
        adminSelectedUserId = '';
      }
      return;
    }
    deps.state.mode = 'adminRoleList';
    roleNavigation.reconcile(roleRows());
    const selected = roleRows()[roleNavigation.index];
    if (selected) {
      deps.announceMenuEntry('Roles', selected.label);
    } else {
      deps.updateStatus('No roles found.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminUsersList(message: Extract<IncomingMessage, { type: 'admin_users_list' }>): void {
    if (!pendingList || pendingList.type !== 'users' || message.requestId !== pendingList.id || deps.state.mode !== pendingList.mode) return;
    adminPendingUserAction = pendingList.action;
    userNavigation.reconcile(message.users);
    loading.cancel();
    pendingList = null;
    adminUsers = message.users;
    if (adminUsers.length === 0) {
      deps.updateStatus('No users available.');
      deps.sfxUiCancel();
      deps.state.mode = 'normal';
      adminPendingUserAction = null;
      return;
    }
    deps.state.mode = 'adminUserList';
    deps.announceMenuEntry('Users', adminUsers[userNavigation.index].label);
  }

  function handleAdminActionResult(message: Extract<IncomingMessage, { type: 'admin_action_result' }>): void {
    if (message.requestId && pendingList?.id === message.requestId) {
      if (!pendingList || pendingList.id !== message.requestId || deps.state.mode !== pendingList.mode) return;
      loading.cancel();
      pendingList = null;
      adminPendingUserAction = null;
      deps.updateStatus(message.message);
      deps.sfxUiCancel();
      return;
    }
    const edit = message.requestId && mutations.get(message.requestId);
    if (!edit || !message.requestId) return;
    mutations.delete(message.requestId);
    if (edit.mode !== deps.state.mode) return;
    if (message.action === 'role_update_permissions' && message.permissionValue) {
      const accepted = message.permissionValue;
      if (edit.packet.type !== 'admin_role_update_permissions') return;
      const { roleId } = edit.packet;
      const role = adminRoles.find(entry => entry.id === roleId && entry.name === accepted.role);
      if (role && accepted) {
        role.permissions = role.permissions.filter(key => key !== accepted.permission);
        if (accepted.enabled) role.permissions.push(accepted.permission);
        permissionNavigation.reconcile(permissionRows());
        if (deps.state.mode === 'adminRolePermissionList' && role.id === adminSelectedRoleId
          && permissionNavigation.selectedId === accepted.permission) {
          if (!message.ok) { deps.updateStatus(message.message); deps.sfxUiCancel(); }
          else fieldEditor.confirm(accepted.enabled);
        }
      }
      return;
    }
    if (edit.packet.type === 'admin_role_create') {
      if (message.requestId !== roleNameRequestId) return;
      roleNameRequestId = null;
      if (!message.ok && fieldEditor.reject(message.message)) return;
      fieldEditor.accepted();
    }
    deps.updateStatus(message.message);
    if (!message.ok) {
      deps.sfxUiCancel();
      return;
    }
    if (message.action === 'role_create' || message.action === 'role_delete') {
      requestRoles(false, deps.state.mode);
    } else if (adminPendingUserAction) {
      requestUsers(adminPendingUserAction, true);
    }
  }

  function handleAdminMenuModeInput(code: string, key: string): void {
    if (adminMenuActions.length === 0) {
      deps.state.mode = 'normal';
      return;
    }
    const control = menuNavigation.handle(code, key, adminMenuActions, {
      label: (entry) => entry.label,
      tooltip: (entry) => entry.tooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const selected = adminMenuActions[menuNavigation.index];
      if (!selected) return;
      selectedRoot = selected.id;
      if (selected.id === 'grid_settings') {
        deps.openGridSettings?.();
        return;
      }
      if (selected.id === 'list_users') {
        requestUsers(null);
        return;
      }
      if (selected.id === 'manage_roles') {
        requestRoles(false, deps.state.mode);
        return;
      }
      if (selected.id === 'change_user_role') {
        requestUsers('set_role');
        return;
      }
      if (selected.id === 'ban_user') {
        requestUsers('ban');
        return;
      }
      if (selected.id === 'unban_user') {
        requestUsers('unban');
        return;
      }
      if (selected.id === 'delete_account') {
        requestUsers('delete_account');
        return;
      }
      deps.updateStatus('This administration action needs a newer web app.');
      deps.sfxUiCancel();
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'normal';
      deps.updateStatus('Cancelled.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminRoleListModeInput(code: string, key: string): void {
    const roleActions = adminRoleActions;
    if (!roleActions) return;
    const entries = roleRows();
    const control = roleNavigation.handle(code, key, entries, {
      label: (entry) => entry.label,
      tooltip: (entry) => entry.tooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const selected = entries[roleNavigation.index];
      if (!selected) return;
      if (!selected.role) {
        fieldEditor.open({ id: 'name', label: roleActions.add.fieldLabel, value: '', metadata: () => adminRoleActions?.add,
          active: () => selectedRoot === 'manage_roles' && serverAdminMenuActions.some(row => row.id === selectedRoot),
          submit: value => { roleNameRequestId = mutate({ type: 'admin_role_create', name: String(value) }, 'adminRoleList', `Creating role ${value}...`); return true; },
          submitted: () => { deps.state.mode = 'adminRoleList'; },
          cancel: () => { deps.state.mode = 'adminRoleList'; deps.updateStatus('Cancelled.'); } });
        deps.sfxUiBlip();
        return;
      }
      adminSelectedRoleId = selected.role.id;
      permissionNavigation.open(permissionRows());
      deps.state.mode = 'adminRolePermissionList';
      deps.updateStatus(`${selectedRole()?.name ?? 'Role'} permissions.`);
      deps.sfxUiBlip();
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'normal';
      deps.updateStatus('Cancelled.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminRolePermissionListModeInput(code: string, key: string): void {
    const role = selectedRole();
    if (!role || !adminRoleActions) {
      deps.state.mode = 'adminRoleList';
      return;
    }
    const entries = permissionRows();
    const control = permissionNavigation.handle(code, key, entries, {
      label: (entry) => entry.id === '__delete_role__'
        ? role.deleteAction.label
        : formatPropertyRow(entry.id, role.permissions.includes(entry.id) ? 'on' : 'off'),
      tooltip: (entry) => entry.id === '__delete_role__'
        ? role.deleteAction.tooltip
        : adminPermissionTooltips[entry.id],
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const value = entries[permissionNavigation.index].id;
      if (value === '__delete_role__') {
        if (role.deleteAction.unavailableMessage) {
          deps.updateStatus(role.deleteAction.unavailableMessage);
          deps.sfxUiCancel();
          return;
        }
        const replacementCandidates = role.replacementRoles;
        if (replacementCandidates.length === 0) {
          deps.updateStatus('No replacement role available.');
          deps.sfxUiCancel();
          return;
        }
        replacementNavigation.open(replacements());
        deps.state.mode = 'adminRoleDeleteReplacement';
        deps.updateStatus(`${adminRoleActions.replacement.label}: ${replacementCandidates[0]}.`);
        deps.sfxUiBlip();
        return;
      }
      if (role.permissionEditDenial) {
        deps.updateStatus(role.permissionEditDenial);
        deps.sfxUiCancel();
        return;
      }
      mutate({
        type: 'admin_role_update_permissions', roleId: role.id,
        permission: value, expectedEnabled: role.permissions.includes(value),
      });
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'adminRoleList';
      deps.updateStatus('Roles.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminRoleDeleteReplacementModeInput(code: string, key: string): void {
    const roleActions = adminRoleActions;
    if (!roleActions) return;
    const selected = adminRoles.find(role => role.id === adminSelectedRoleId);
    const candidates = replacements();
    if (candidates.length === 0) {
      deps.state.mode = 'adminRolePermissionList';
      return;
    }
    const control = replacementNavigation.handle(code, key, candidates, {
      label: row => row.name,
      tooltip: () => roleActions.replacement.tooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const replacement = adminRoles.find(role => role.name === candidates[replacementNavigation.index].name);
      if (!selected || !replacement) return;
      mutate({
        type: 'admin_role_delete',
        roleId: selected.id,
        replacementRoleId: replacement.id,
      }, 'adminRoleList', `Deleting ${selected.name}...`);
      deps.state.mode = 'adminRoleList';
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'adminRolePermissionList';
      deps.updateStatus(`${selectedRole()?.name ?? 'Role'} permissions.`);
      deps.sfxUiCancel();
    }
  }

  function handleAdminUserListModeInput(code: string, key: string): void {
    if (adminUsers.length === 0) {
      deps.state.mode = 'normal';
      adminPendingUserAction = null;
      return;
    }
    const control = userNavigation.handle(code, key, adminUsers, { label: user => `${user.label}.`, tooltip: () => undefined, ...feedback });
    if (control.type === 'move') {
      return;
    }
    if (control.type === 'select') {
      const selected = adminUsers[userNavigation.index];
      if (!selected) return;
      adminSelectedUserId = selected.id;
      if (adminPendingUserAction === 'set_role') {
        requestRoles(true, deps.state.mode);
        deps.updateStatus(`Select new role for ${selected.username}.`);
        return;
      }
      if (adminPendingUserAction === 'ban') {
        mutate({ type: 'admin_user_ban', userId: selected.id });
        adminPendingUserAction = 'ban';
        return;
      }
      if (adminPendingUserAction === 'unban') {
        mutate({ type: 'admin_user_unban', userId: selected.id });
        adminPendingUserAction = 'unban';
        return;
      }
      if (adminPendingUserAction === 'delete_account') {
        if (!selected.deleteConfirmation?.choices.length) return;
        confirmationNavigation.open(selected.deleteConfirmation.choices);
        deps.state.mode = 'adminUserDeleteConfirm';
        deps.announceMenuEntry(selected.deleteConfirmation.title, selected.deleteConfirmation.choices[0].label);
        return;
      }
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'adminMenu';
      resetPendingLists();
      deps.updateStatus('Administration.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminUserRoleSelectModeInput(code: string, key: string): void {
    if (adminRoles.length === 0) {
      deps.state.mode = 'normal';
      adminPendingUserAction = null;
      return;
    }
    const control = roleChoiceNavigation.handle(code, key, roleChoices(), { label: row => row.name, tooltip: () => undefined, ...feedback });
    if (control.type === 'move') {
      return;
    }
    if (control.type === 'select') {
      const selectedRole = adminRoles[roleChoiceNavigation.index];
      mutate({ type: 'admin_user_set_role', userId: adminSelectedUserId, roleId: selectedRole.id });
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'adminUserList';
      deps.updateStatus('Select user.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminUserDeleteConfirmModeInput(code: string, key: string): void {
    userNavigation.reconcile(adminUsers);
    const user = adminUsers[userNavigation.index];
    const choices = user?.deleteConfirmation?.choices;
    if (user?.id !== adminSelectedUserId || adminPendingUserAction !== 'delete_account' || !choices?.length) {
      deps.state.mode = 'adminUserList';
      return;
    }
    const control = confirmationNavigation.handle(code, key, choices, {
      label: row => row.label, tooltip: row => row.tooltip, updateStatus: deps.updateStatus, blip: deps.sfxUiBlip,
    });
    if (control.type === 'cancel' || control.type === 'select') {
      deps.state.mode = 'adminUserList';
      if (control.type === 'select' && choices[confirmationNavigation.index]?.id === 'yes') {
        mutate({ type: 'admin_user_delete', userId: user.id });
      } else {
        deps.updateStatus(user.label);
        deps.sfxUiCancel();
      }
    }
  }

  function handleAdminRoleNameEditModeInput(code: string, key: string, ctrlKey: boolean): void {
    fieldEditor.handle(code, key, ctrlKey);
  }

  return {
    resetPendingLists,
    getRoleNameTextEntry: () => deps.state.mode === 'adminRoleNameEdit' ? fieldEditor.getTextEntry() : null,
    setServerAdminMenuActions,
    getAvailableAdminActions,
    openAdminMenu,
    handleAdminRolesList,
    handleAdminUsersList,
    handleAdminActionResult,
    handleAdminMenuModeInput,
    handleAdminRoleListModeInput,
    handleAdminRolePermissionListModeInput,
    handleAdminRoleDeleteReplacementModeInput,
    handleAdminUserListModeInput,
    handleAdminUserRoleSelectModeInput,
    handleAdminUserDeleteConfirmModeInput,
    handleAdminRoleNameEditModeInput,
  };
}
