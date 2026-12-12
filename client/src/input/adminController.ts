import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import type { MobileTextEntry } from './mobileController';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import { formatPropertyRow } from './propertyControls';
import { createPendingAnnouncement } from './pendingAnnouncement';
import type { ContextActionDescriptor, ContextActionExecutor } from '../network/domains/common';
import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';

type AdminMenuAction = ContextActionDescriptor;

export type AdminRoleSummary = Extract<IncomingMessage, { type: 'admin_roles_list' }>['roles'][number];

type AdminRoleActions = Extract<IncomingMessage, { type: 'admin_roles_list' }>['roleActions'];

export type AdminUserSummary = Extract<IncomingMessage, { type: 'admin_users_list' }>['users'][number];

type AdminChoiceMenu = NonNullable<Extract<IncomingMessage, { type: 'admin_action_result' }>['menu']>;

type RoleMutation = { mode: GameMode; roleId?: number; roleName?: boolean };

type AdminPendingUserAction = 'set_role' | 'ban' | 'unban' | 'delete_account' | null;
type PendingAdminList = { id: string; mode: GameMode } & (
  { type: 'users'; action: AdminPendingUserAction } | { type: 'roles' } |
  { type: 'interaction'; action: InteractionExecutor['action']; openedFrom?: string; leftLevel?: boolean }
);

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
  setServerAdminMenuActions: (actions: AdminMenuAction[] | null | undefined) => void;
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
  // Grid-authored levels opened from the Administration menu, each with the row it was opened from.
  const levels: { menu: AdminChoiceMenu; openedFrom?: string }[] = [];
  const menuRows = () => levels.at(-1)?.menu.choices ?? adminMenuActions;
  let adminRoles: AdminRoleSummary[] = [];
  const roleNavigation = createMenuCursor();
  let adminRoleActions: AdminRoleActions | null = null;
  let replacementTooltip = '';
  const permissionNavigation = createMenuCursor();
  const replacementNavigation = createMenuCursor();
  let adminUsers: AdminUserSummary[] = [];
  const userNavigation = createMenuCursor();
  let adminPendingUserAction: AdminPendingUserAction = null;
  let adminSelectedRoleId: number | null = null;
  let adminSelectedUserId = '';
  const mutations = new Map<string, RoleMutation>();
  let selectedRoot = '';
  let roleNameRequestId: string | null = null;
  const confirmationNavigation = createMenuCursor();
  let pendingList: PendingAdminList | null = null;
  let listRequestSequence = 0;
  const roleChoiceNavigation = createMenuCursor();
  const fieldEditor = createFieldEditorSession({ state: deps.state, status: deps.updateStatus,
    cue: ok => ok ? deps.sfxUiBlip() : deps.sfxUiCancel(), text: deps.applyTextInputEdit,
    setReplace: deps.setReplaceTextOnNextType, enter: () => { deps.state.mode = 'adminRoleNameEdit'; } });
  const feedback = { updateStatus: deps.updateStatus, blip: deps.sfxUiBlip, helpBlip: deps.sfxUiBlip };
  const selectedRole = () => adminRoles.find(role => role.id === adminSelectedRoleId);
  const roleRows = () => [
    ...adminRoles.map(role => ({ id: `role:${role.id}`, label: `${role.name}, ${role.userCount}`, role, tooltip: '' })),
    ...(adminRoleActions?.add ? [{ id: adminRoleActions.add.id, label: adminRoleActions.add.label, role: undefined, tooltip: adminRoleActions.add.tooltip }] : []),
  ];
  const permissionRows = () => selectedRole()?.editorActions ?? [];
  const roleChoices = () => adminRoles.map(role => ({ id: String(role.id), name: role.name }));
  const replacements = () => selectedRole()?.replacementActions ?? [];
  const loading = createPendingAnnouncement(deps.updateStatus);
  const saving = createPendingAnnouncement(deps.updateStatus);

  function requestRoles(mode: GameMode): void {
    const requestId = `admin-list-${++listRequestSequence}`;
    pendingList = { id: requestId, type: 'roles', mode };
    loading.start('Loading roles...', () => pendingList?.id === requestId && deps.state.mode === mode);
    deps.signalingSend({ type: 'admin_roles_list', requestId });
  }

  function requestUsers(action: AdminPendingUserAction, refresh = false): void {
    const requestId = `admin-list-${++listRequestSequence}`;
    if (!refresh) userNavigation.reset();
    pendingList = { id: requestId, type: 'users', action, mode: deps.state.mode };
    const mode = deps.state.mode;
    loading.start('Loading users...', () => pendingList?.id === requestId && deps.state.mode === mode);
    deps.signalingSend({ type: 'admin_users_list', action: action ?? undefined, requestId });
  }

  function mutate(executor: InteractionExecutor, edit: RoleMutation, value?: string, progress?: string): string {
    const requestId = 'admin-edit-' + ++listRequestSequence;
    mutations.set(requestId, edit);
    deps.signalingSend({ type: 'admin_interaction', requestId, action: executor.action, ...(value === undefined ? {} : { value }) });
    const message = executor.pendingMessage ?? progress;
    if (message) saving.start(message, () => mutations.has(requestId) && deps.state.mode === edit.mode);
    return requestId;
  }

  function submitInteraction(executor: InteractionExecutor): void {
    const mode = deps.state.mode;
    if (pendingList?.type === 'interaction' && pendingList.mode === mode && pendingList.action === executor.action) return;
    const requestId = `admin-action-${++listRequestSequence}`;
    pendingList = { id: requestId, type: 'interaction', mode, action: executor.action, openedFrom: menuNavigation.selectedId };
    loading.start(executor.pendingMessage ?? 'Working...', () => pendingList?.id === requestId && deps.state.mode === mode);
    deps.signalingSend({ type: 'admin_interaction', requestId, action: executor.action });
  }

  function runOffered(executor: ContextActionExecutor | null | undefined,
    client: (adapter: string, data: Record<string, string>) => boolean | void = () => false,
    interaction = submitInteraction): void {
    dispatchContextAction(executor, {
      client, interaction,
      unsupported: () => { deps.updateStatus('This administration action needs a newer web app.'); deps.sfxUiCancel(); },
    });
  }

  function openLevel(menu: AdminChoiceMenu, openedFrom?: string): void {
    levels.push({ menu, openedFrom });
    menuNavigation.open(menu.choices);
    deps.state.mode = 'adminMenu';
    deps.announceMenuEntry(menu.title, menu.choices[0].label);
  }

  /** Ignore late lists after Escape, but keep the result of a move already submitted. */
  function closeLevel(): void {
    const closed = levels.pop();
    loading.cancel();
    if (pendingList?.type === 'interaction') pendingList.leftLevel = true;
    menuNavigation.open(menuRows(), closed?.openedFrom);
    const row = menuRows()[menuNavigation.index];
    if (row) deps.announceMenuEntry(levels.at(-1)?.menu.title ?? 'Administration', row.label);
  }

  function resetPendingLists(): void {
    levels.length = 0;
    loading.cancel();
    saving.cancel();
    fieldEditor.reset();
    mutations.clear();
    roleNameRequestId = null;
    selectedRoot = '';
    pendingList = null;
    adminPendingUserAction = null;
  }

  function setServerAdminMenuActions(actions: AdminMenuAction[] | null | undefined): void {
    serverAdminMenuActions = (actions ?? []).filter(entry => entry.id.trim() && entry.label.trim());
    if (deps.state.mode.startsWith('admin')) {
      // At the root, follow the cursor. An open or pending list belongs to the offer that opened it.
      const atRoot = deps.state.mode === 'adminMenu' && !levels.length;
      const focused = atRoot ? menuNavigation.selectedId : undefined;
      const active = !atRoot || pendingList ? selectedRoot : undefined;
      adminMenuActions.splice(0, adminMenuActions.length, ...serverAdminMenuActions);
      if (!levels.length) menuNavigation.reconcile(adminMenuActions);
      if (!adminMenuActions.length || (active && !adminMenuActions.some(action => action.id === active))) {
        openAdminMenu();
      } else if (focused && focused !== menuNavigation.selectedId) {
        deps.announceMenuEntry('Administration', adminMenuActions[menuNavigation.index].label);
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
      deps.state.mode = 'normal';
      return;
    }
    adminMenuActions.splice(0, adminMenuActions.length, ...actions);
    menuNavigation.open(adminMenuActions);
    deps.state.mode = 'adminMenu';
    if (announce) deps.announceMenuEntry('Administration', adminMenuActions[0].label);
  }

  function handleAdminRolesList(message: Extract<IncomingMessage, { type: 'admin_roles_list' }>): void {
    if (!pendingList || pendingList.type === 'users' || message.requestId !== pendingList.id || deps.state.mode !== pendingList.mode) return;
    if (message.userId && message.userId !== adminSelectedUserId) return;
    loading.cancel();
    pendingList = null;
    adminRoles = message.roles;
    adminRoleActions = message.roleActions;
    if (message.userId) {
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
    if (!pendingList || pendingList.type === 'roles' || message.requestId !== pendingList.id || deps.state.mode !== pendingList.mode) return;
    adminPendingUserAction = message.operation ?? (pendingList.type === 'users' ? pendingList.action : null);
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
      if (deps.state.mode !== pendingList.mode) return;
      const request = pendingList.type === 'interaction' ? pendingList : undefined;
      loading.cancel();
      pendingList = null;
      if (request?.leftLevel && (message.menu || !message.ok)) return;
      if (message.ok && message.menu) {
        openLevel(message.menu, request?.openedFrom);
        return;
      }
      deps.updateStatus(message.message);
      if (!message.ok) deps.sfxUiCancel();
      else if (levels.length) {
        // The applied choice is done; the levels that offered it are out of date.
        menuNavigation.open(adminMenuActions, selectedRoot);
        levels.length = 0;
      } else if (adminPendingUserAction) requestUsers(adminPendingUserAction, true);
      return;
    }
    const edit = message.requestId && mutations.get(message.requestId);
    if (!edit || !message.requestId) return;
    mutations.delete(message.requestId);
    if (edit.mode !== deps.state.mode) return;
    if (message.action === 'role_update_permissions' && message.permissionValue) {
      const accepted = message.permissionValue;
      const { roleId } = edit;
      const role = adminRoles.find(entry => entry.id === roleId && entry.name === accepted.role);
      if (role) {
        role.permissions = role.permissions.filter(key => key !== accepted.permission);
        if (accepted.enabled) role.permissions.push(accepted.permission);
        const position = role.editorActions.findIndex(row => row.id === accepted.permission);
        if (position >= 0 && accepted.editorAction) role.editorActions[position] = accepted.editorAction;
        permissionNavigation.reconcile(permissionRows());
        if (deps.state.mode === 'adminRolePermissionList' && role.id === adminSelectedRoleId
          && permissionNavigation.selectedId === accepted.permission) {
          if (!message.ok) { deps.updateStatus(message.message); deps.sfxUiCancel(); }
          else fieldEditor.confirm(accepted.enabled);
        }
      }
      return;
    }
    if (edit.roleName) {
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
      requestRoles(deps.state.mode);
    } else if (adminPendingUserAction) {
      requestUsers(adminPendingUserAction, true);
    }
  }

  function handleAdminMenuModeInput(code: string, key: string): void {
    const rows = menuRows();
    if (rows.length === 0) {
      deps.state.mode = 'normal';
      return;
    }
    const control = menuNavigation.handle(code, key, rows, {
      label: (entry) => entry.label,
      tooltip: (entry) => entry.tooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      // A destination can already have taken effect while its reply is in flight.
      if (pendingList?.mode === 'adminMenu') {
        if (pendingList.type !== 'interaction' || !pendingList.leftLevel) return;
        pendingList = null;
      }
      const selected = rows[menuNavigation.index];
      if (!selected) return;
      if (!levels.length) {
        selectedRoot = selected.id;
        roleNavigation.reset();
        userNavigation.reset();
      }
      runOffered(selected.executor, (adapter, data) => {
        if (adapter === 'admin.denial' && data.message) {
          deps.updateStatus(data.message);
          deps.sfxUiCancel();
          return;
        }
        if (adapter !== 'admin.grid-settings' || !deps.openGridSettings) return false;
        deps.openGridSettings();
      });
      return;
    }
    if (control.type === 'cancel' && levels.length) {
      closeLevel();
      deps.sfxUiCancel();
      return;
    }
    if (control.type === 'cancel') {
      resetPendingLists();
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
        const field = roleActions.add;
        if (!field) return;
        fieldEditor.open({ id: 'name', label: field.fieldLabel, value: '', metadata: () => adminRoleActions?.add ?? undefined,
          active: () => Boolean(adminRoleActions?.add) && serverAdminMenuActions.some(row => row.id === selectedRoot),
          submit: value => {
            let sent = false;
            runOffered(field.executor, undefined, executor => {
              roleNameRequestId = mutate(executor, { mode: 'adminRoleList', roleName: true }, String(value), `Creating role ${value}...`);
              sent = true;
            });
            return sent;
          },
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
      label: entry => entry.enabled == null ? entry.label : formatPropertyRow(entry.label, entry.enabled ? 'on' : 'off'),
      tooltip: entry => entry.tooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const selected = entries[permissionNavigation.index];
      if (!selected) return;
      runOffered(selected.executor, (adapter, data) => {
        if (adapter === 'admin.denial' && data.message) {
          deps.updateStatus(data.message);
          deps.sfxUiCancel();
          return;
        }
        if (adapter !== 'admin.role-replacements') return false;
        const candidates = replacements();
        if (!candidates.length) return false;
        replacementNavigation.open(candidates);
        replacementTooltip = data.tooltip ?? selected.tooltip;
        deps.state.mode = 'adminRoleDeleteReplacement';
        deps.updateStatus(`${data.title ?? selected.label}: ${candidates[0].label}.`);
        deps.sfxUiBlip();
      }, executor => { mutate(executor, { mode: deps.state.mode, roleId: role.id }); });
      return;
    }
    if (control.type === 'cancel') {
      deps.state.mode = 'adminRoleList';
      deps.updateStatus('Roles.');
      deps.sfxUiCancel();
    }
  }

  function handleAdminRoleDeleteReplacementModeInput(code: string, key: string): void {
    const selected = adminRoles.find(role => role.id === adminSelectedRoleId);
    const candidates = replacements();
    if (candidates.length === 0) {
      deps.state.mode = 'adminRolePermissionList';
      return;
    }
    const control = replacementNavigation.handle(code, key, candidates, {
      label: row => row.label,
      tooltip: row => row.tooltip || replacementTooltip,
      ...feedback,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const replacement = candidates[replacementNavigation.index];
      if (!selected || !replacement) return;
      runOffered(replacement.executor, undefined, executor => {
        deps.state.mode = 'adminRoleList';
        mutate(executor, { mode: 'adminRoleList' }, undefined, `Deleting ${selected.name}...`);
      });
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
      if (!selected.executor) return;
      runOffered(selected.executor, adapter => {
        const confirmation = selected.deleteConfirmation;
        if (adapter !== 'admin.account-confirm' || !confirmation?.choices.length) return false;
        confirmationNavigation.open(confirmation.choices);
        deps.state.mode = 'adminUserDeleteConfirm';
        deps.announceMenuEntry(confirmation.title, confirmation.choices[0].label);
      });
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
      runOffered(selectedRole?.executor);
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
    if (user?.id !== adminSelectedUserId || !choices?.length) {
      deps.state.mode = 'adminUserList';
      return;
    }
    const control = confirmationNavigation.handle(code, key, choices, {
      label: row => row.label, tooltip: row => row.tooltip, updateStatus: deps.updateStatus, blip: deps.sfxUiBlip,
    });
    if (control.type === 'cancel' || control.type === 'select') {
      deps.state.mode = 'adminUserList';
      const cancel = () => {
        deps.updateStatus(user.label);
        deps.sfxUiCancel();
      };
      if (control.type === 'cancel') cancel();
      else runOffered(choices[confirmationNavigation.index]?.executor, adapter => {
        if (adapter !== 'admin.cancel') return false;
        cancel();
      });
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
