import { afterEach, describe, expect, it, vi } from 'vitest';
import type { GameMode } from '../state/interfaceState';
import { createAdminController } from './adminController';
import { adminRolesListSchema } from '../network/protocol';

function createDeps() {
  return {
    state: {
      mode: 'normal' as GameMode,
      nicknameInput: '',
      cursorPos: 0,
    },
    signalingSend: vi.fn(),
    announceMenuEntry: vi.fn(),
    updateStatus: vi.fn(),
    sfxUiBlip: vi.fn(),
    sfxUiCancel: vi.fn(),
    applyTextInputEdit: vi.fn(),
    setReplaceTextOnNextType: vi.fn(),
  };
}

const interaction = (id: string, data: Record<string, string> = {}, pendingMessage?: string) => ({
  kind: 'interaction' as const, action: { id, data }, pendingMessage,
});
const adapter = (name: string) => ({ kind: 'client' as const, adapter: name });
const permission = (id: string, enabled: boolean, tooltip = '') => ({
  id, label: id, tooltip, enabled, executor: interaction('offered-toggle', { key: id, shown: String(enabled) }),
});
const replacement = (id: number, label: string) => ({
  id: String(id), label, tooltip: '', executor: interaction('offered-replacement', { choice: String(id) }),
});
const roleDelete = (label = 'Delete role', tooltip = 'Delete this role.') => ({
  id: 'delete', label, tooltip, executor: adapter('admin.role-replacements'),
});
const rootOffer = (id: string, label: string, pendingMessage?: string) =>
  ({ id, label, tooltip: '', executor: interaction(`open:${id}`, {}, pendingMessage) });

it('echoes an unfamiliar server-authored administration action without a client action ID', () => {
  const deps = createDeps(), controller = createAdminController(deps);
  const action = { id: 'opaque.list', data: { scope: 'chosen-by-grid' } };
  const descriptor = { id: 'unfamiliar-row', label: 'Open a list', tooltip: 'Show the current choices.',
    executor: { kind: 'interaction' as const, action } };
  controller.setServerAdminMenuActions([descriptor]);
  controller.openAdminMenu();
  controller.handleAdminMenuModeInput('Enter', 'Enter');
  expect(deps.signalingSend).toHaveBeenCalledWith(expect.objectContaining({ type: 'admin_interaction', action }));
});

function receiveRoles(controller: ReturnType<typeof createAdminController>, deps: ReturnType<typeof createDeps>, roles: Parameters<typeof controller.handleAdminRolesList>[0]): void {
  controller.setServerAdminMenuActions([rootOffer('manage_roles', 'Manage roles')]);
  controller.openAdminMenu();
  controller.handleAdminMenuModeInput('Enter', 'Enter');
  const request = deps.signalingSend.mock.calls.at(-1)?.[0] as { requestId?: string };
  controller.handleAdminRolesList({ ...roles, requestId: request.requestId });
}

function roleCatalog() {
  return adminRolesListSchema.parse({ type: 'admin_roles_list', permissionKeys: ['build', 'chat'],
    roles: [1, 2].map(id => ({ id, name: id === 1 ? 'builder' : 'target', isSystem: false, userCount: 0,
      permissions: ['build'], editorActions: [permission('build', true), permission('chat', false), roleDelete()],
      replacementActions: id === 1 ? [replacement(2, 'target')] : [] })),
    roleActions: { add: { id: 'add', label: 'Add role', tooltip: 'Create a role.', fieldLabel: 'Role name', minLength: 1, maxLength: 12,
      executor: interaction('offered-create') },
      replacement: { label: 'Replacement role', tooltip: 'Reassign users.' } } });
}

it('keeps the selected role and permission through in-place reordered projections', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  const role = catalog.roles[0];
  receiveRoles(controller, deps, catalog); catalog.roles.reverse(); controller.handleAdminRoleListModeInput('Enter', 'Enter');
  controller.handleAdminRolePermissionListModeInput('ArrowDown', 'ArrowDown'); role.editorActions.reverse();
  controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: permission('chat', false).executor.action });
});

it('uses projected role-name limits, retains a denied draft, and announces accepted creation once', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  receiveRoles(controller, deps, catalog); catalog.roles.forEach(() => controller.handleAdminRoleListModeInput('ArrowDown', 'ArrowDown'));
  controller.handleAdminRoleListModeInput('Enter', 'Enter');
  expect(controller.getRoleNameTextEntry()).toMatchObject({ label: 'Role name', maxLength: 12 });
  catalog.roleActions.add!.minLength = 3; deps.state.nicknameInput = 'ab'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  expect(deps.updateStatus).toHaveBeenLastCalledWith('Role name must contain 3 to 12 characters.');
  expect(deps.signalingSend.mock.lastCall![0].type).toBe('admin_interaction');
  deps.state.nicknameInput = 'stage'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: { id: 'offered-create', data: {} }, value: 'stage' });
  const requestId = deps.signalingSend.mock.lastCall![0].requestId;
  controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId, ok: false, message: 'Role exists.' });
  expect(deps.state.mode).toBe('adminRoleNameEdit'); expect(controller.getRoleNameTextEntry()?.value).toBe('stage');
  deps.state.nicknameInput = 'other'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  const retryId = deps.signalingSend.mock.lastCall![0].requestId; expect(retryId).not.toBe(requestId);
  deps.updateStatus.mockClear(); controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId: retryId, ok: true, message: 'Created role other.' });
  expect(deps.updateStatus.mock.calls).toEqual([['Created role other.']]);
  expect(deps.signalingSend.mock.lastCall![0].type).toBe('admin_roles_list');
});

it('speaks role creation progress only while the grid is slow to answer', () => {
  vi.useFakeTimers();
  try {
    const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
    receiveRoles(controller, deps, catalog); catalog.roles.forEach(() => controller.handleAdminRoleListModeInput('ArrowDown', 'ArrowDown'));
    const create = (name: string) => {
      controller.handleAdminRoleListModeInput('Enter', 'Enter'); deps.state.nicknameInput = name;
      controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
      return deps.signalingSend.mock.lastCall![0].requestId as string;
    };
    const fast = create('fast');
    vi.advanceTimersByTime(100);
    controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId: fast, ok: false, message: 'Role exists.' });
    controller.handleAdminRoleNameEditModeInput('Escape', 'Escape', false);
    vi.advanceTimersByTime(1000);
    expect(deps.updateStatus).not.toHaveBeenCalledWith('Creating role fast...');
    create('slow');
    vi.advanceTimersByTime(499);
    expect(deps.updateStatus).not.toHaveBeenCalledWith('Creating role slow...');
    vi.advanceTimersByTime(1);
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Creating role slow...');
  } finally { vi.useRealTimers(); }
});

it('retires role-name editing and its late mutation when the root grant is revoked', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  receiveRoles(controller, deps, catalog); catalog.roles.forEach(() => controller.handleAdminRoleListModeInput('ArrowDown', 'ArrowDown'));
  controller.handleAdminRoleListModeInput('Enter', 'Enter'); deps.state.nicknameInput = 'stage'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  const requestId = deps.signalingSend.mock.lastCall![0].requestId; controller.setServerAdminMenuActions([]);
  const sent = deps.signalingSend.mock.calls.length; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  deps.updateStatus.mockClear(); controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId, ok: true, message: 'Late role.' });
  expect(controller.getRoleNameTextEntry()).toBeNull(); expect(deps.state.mode).toBe('normal');
  expect(deps.signalingSend).toHaveBeenCalledTimes(sent); expect(deps.updateStatus).not.toHaveBeenCalled();
});

it.each([false, true])('keeps the delete target stable on user reorder or removal (removed=%s)', removed => {
  const deps = createDeps(), controller = createAdminController(deps);
  controller.setServerAdminMenuActions([rootOffer('delete_account', 'Delete account')]); controller.openAdminMenu(); controller.handleAdminMenuModeInput('Enter', 'Enter');
  const users = ['first', 'second'].map(id => ({ id, username: id, role: 'builder', status: 'active' as const,
    label: id, lastSeenAt: 0, online: false, executor: adapter('admin.account-confirm'),
    deleteConfirmation: { title: 'Delete?', choices: [
      { id: 'no', label: 'No', tooltip: '', executor: adapter('admin.cancel') },
      { id: 'yes', label: 'Yes', tooltip: '', executor: interaction('delete', { id }) },
    ] } }));
  controller.handleAdminUsersList({ type: 'admin_users_list', operation: 'delete_account', requestId: deps.signalingSend.mock.lastCall![0].requestId, users });
  controller.handleAdminUserListModeInput('Enter', 'Enter');
  if (removed) users.shift(); else users.reverse();
  controller.handleAdminUserDeleteConfirmModeInput('ArrowDown', 'ArrowDown'); controller.handleAdminUserDeleteConfirmModeInput('Enter', 'Enter');
  if (removed) expect(deps.signalingSend.mock.calls.some(([packet]) => packet.action?.id === 'delete')).toBe(false);
  else expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: { id: 'delete', data: { id: 'first' } } });
});

it('retains the current admin root offer through a reordered grant update', () => {
  const deps = createDeps(), controller = createAdminController(deps);
  const actions = [rootOffer('list_users', 'Users'), rootOffer('manage_roles', 'Roles')];
  controller.setServerAdminMenuActions(actions); controller.openAdminMenu(); controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
  controller.setServerAdminMenuActions([...actions].reverse()); controller.handleAdminMenuModeInput('Enter', 'Enter');
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: actions[1].executor.action });
});

it.each([true, false])('keeps the current permission after reordering and gives one result (accepted=%s)', ok => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  receiveRoles(controller, deps, catalog); controller.handleAdminRoleListModeInput('Enter', 'Enter');
  controller.handleAdminRolePermissionListModeInput('Enter', 'Enter'); const requestId = deps.signalingSend.mock.lastCall![0].requestId;
  catalog.roles[0].editorActions.reverse(); deps.updateStatus.mockClear(); deps.sfxUiBlip.mockClear(); deps.sfxUiCancel.mockClear();
  controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_update_permissions', requestId, ok,
    message: ok ? '' : 'Permission changed. Review and retry.', permissionValue: {
      role: 'builder', permission: 'build', enabled: false, editorAction: permission('build', false),
    } });
  expect(deps.updateStatus.mock.calls).toEqual([[ok ? 'off' : 'Permission changed. Review and retry.']]);
  expect(deps.sfxUiBlip).toHaveBeenCalledTimes(ok ? 1 : 0); expect(deps.sfxUiCancel).toHaveBeenCalledTimes(ok ? 0 : 1);
  controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: permission('build', false).executor.action });
});

it('never restores an older role draft over a later field session', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  receiveRoles(controller, deps, catalog); catalog.roles.forEach(() => controller.handleAdminRoleListModeInput('ArrowDown', 'ArrowDown'));
  controller.handleAdminRoleListModeInput('Enter', 'Enter'); deps.state.nicknameInput = 'first'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  const old = deps.signalingSend.mock.lastCall![0].requestId;
  controller.handleAdminRoleListModeInput('Enter', 'Enter'); deps.state.nicknameInput = 'second'; controller.handleAdminRoleNameEditModeInput('Enter', 'Enter', false);
  const current = deps.signalingSend.mock.lastCall![0].requestId; deps.updateStatus.mockClear();
  controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId: old, ok: false, message: 'Old rejection.' });
  expect(deps.updateStatus).not.toHaveBeenCalled();
  controller.handleAdminActionResult({ type: 'admin_action_result', action: 'role_create', requestId: current, ok: false, message: 'Current rejection.' });
  expect(controller.getRoleNameTextEntry()?.value).toBe('second'); expect(deps.updateStatus).toHaveBeenLastCalledWith('Current rejection.');
});

it('preserves the role assignment choice by stable role ID through a reordered role list', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  controller.setServerAdminMenuActions([rootOffer('change_user_role', 'Assign role')]); controller.openAdminMenu(); controller.handleAdminMenuModeInput('Enter', 'Enter');
  controller.handleAdminUsersList({ type: 'admin_users_list', operation: 'set_role', requestId: deps.signalingSend.mock.lastCall![0].requestId,
    users: [{ id: 'person', username: 'Person', role: 'builder', status: 'active', label: 'Person', lastSeenAt: 0, online: false,
      executor: interaction('roles-for-target', { id: 'person' }) }] });
  for (const role of catalog.roles) role.executor = interaction('assign', { target: 'person', role: String(role.id) });
  controller.handleAdminUserListModeInput('Enter', 'Enter'); controller.handleAdminRolesList({ ...catalog, userId: 'person', requestId: deps.signalingSend.mock.lastCall![0].requestId });
  controller.handleAdminUserRoleSelectModeInput('ArrowDown', 'ArrowDown'); catalog.roles.reverse(); controller.handleAdminUserRoleSelectModeInput('Enter', 'Enter');
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: { id: 'assign', data: { target: 'person', role: '2' } } });
});

it('preserves the delete replacement role through an in-place candidate reorder', () => {
  const deps = createDeps(), controller = createAdminController(deps), catalog = roleCatalog();
  catalog.roles[0].replacementActions.push(replacement(3, 'third'));
  receiveRoles(controller, deps, catalog); controller.handleAdminRoleListModeInput('Enter', 'Enter');
  for (const _ of catalog.roles[0].editorActions.slice(1)) controller.handleAdminRolePermissionListModeInput('ArrowDown', 'ArrowDown');
  controller.handleAdminRolePermissionListModeInput('Enter', 'Enter'); catalog.roles[0].replacementActions.reverse();
  controller.handleAdminRoleDeleteReplacementModeInput('Enter', 'Enter');
  expect(deps.signalingSend.mock.lastCall![0]).toMatchObject({ type: 'admin_interaction', action: replacement(2, 'target').executor.action });
});

describe('admin controller registered-user list', () => {
  afterEach(() => { vi.useRealTimers(); });

  it.each([
    ['list_users', 'List users', 'Loading users...'],
    ['manage_roles', 'Manage roles', 'Loading roles...'],
  ])('announces loading for %s only while a matching slow request is still open', (id, label, loading) => {
    vi.useFakeTimers();
    const deps = createDeps();
    const controller = createAdminController(deps);
    controller.setServerAdminMenuActions([rootOffer(id, label, loading)]);
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(deps.updateStatus).not.toHaveBeenCalled();
    vi.advanceTimersByTime(499);
    expect(deps.updateStatus).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(deps.updateStatus).toHaveBeenCalledExactlyOnceWith(loading);
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    deps.updateStatus.mockClear();
    vi.advanceTimersByTime(500);
    expect(deps.updateStatus).not.toHaveBeenCalled();
  });

  it('opens the read-only list from the server-authored Shift+Z action', () => {
    vi.useFakeTimers();
    const deps = createDeps();
    const controller = createAdminController(deps);
    controller.setServerAdminMenuActions([
      {
        ...rootOffer('list_users', 'List users', 'Loading users...'),
        tooltip: 'List registered users.',
      },
    ]);

    controller.openAdminMenu();
    expect(deps.announceMenuEntry).toHaveBeenCalledWith('Administration', 'List users');
    controller.handleAdminMenuModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('List registered users.');
    expect(deps.signalingSend).not.toHaveBeenCalled();

    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(deps.signalingSend).toHaveBeenCalledWith(expect.objectContaining({ type: 'admin_interaction', requestId: expect.any(String) }));
    const listRequest = deps.signalingSend.mock.calls.at(-1)?.[0] as { requestId?: string };

    controller.handleAdminUsersList({
      type: 'admin_users_list',
      requestId: listRequest.requestId,
      users: [
        {
          id: 'user-1',
          username: 'alpha',
          role: 'user',
          status: 'active',
          lastSeenAt: 1_800_000_000_000,
          label: 'Alpha is here',
          online: true,
        },
      ],
    });
    expect(deps.state.mode).toBe('adminUserList');
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Users', 'Alpha is here');
    vi.advanceTimersByTime(500);
    expect(deps.updateStatus).not.toHaveBeenCalledWith('Loading users...');

    controller.handleAdminUserListModeInput('Enter', 'Enter');
    expect(deps.signalingSend).toHaveBeenCalledTimes(1);
  });

  it('ignores a cancelled late list response and only accepts the matching replacement request', () => {
    const deps = createDeps();
    const controller = createAdminController(deps);
    controller.setServerAdminMenuActions([rootOffer('list_users', 'List users')]);
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    const oldRequest = deps.signalingSend.mock.calls.at(-1)?.[0] as { requestId?: string };
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    controller.handleAdminUsersList({ type: 'admin_users_list', requestId: oldRequest.requestId, users: [] });
    expect(deps.state.mode).toBe('normal');
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    const currentRequest = deps.signalingSend.mock.calls.at(-1)?.[0] as { requestId?: string };
    controller.handleAdminUsersList({ type: 'admin_users_list', requestId: oldRequest.requestId, users: [] });
    expect(deps.state.mode).toBe('adminMenu');
    controller.handleAdminUsersList({ type: 'admin_users_list', requestId: currentRequest.requestId, users: [] });
    expect(deps.state.mode).toBe('normal');
  });
});

describe('admin controller role mutations', () => {
  it('renders the server role catalog Add and replacement label/help', () => {
    const deps = createDeps();
    const controller = createAdminController(deps);
    const role = (id: number, name: string) => ({
      id, name, isSystem: false, userCount: 0, permissions: [],
      editorActions: [{ ...roleDelete(`Delete role ${name}`, 'Role delete help.'), executor: {
        ...adapter('admin.role-replacements'), data: { title: 'Choose successor', tooltip: 'Server replacement guidance.' },
      } }],
      replacementActions: name === 'custom' ? [replacement(2, 'target')] : [],
    });
    const catalog = adminRolesListSchema.parse({
      type: 'admin_roles_list',
      roles: [role(1, 'custom'), role(2, 'target'), role(3, 'not-offered')],
      permissionKeys: [],
      roleActions: {
        add: { id: 'add', minLength: 1, maxLength: 12, fieldLabel: 'Role name', label: 'New role from catalog', tooltip: 'Server create-role guidance.', executor: interaction('offered-create') },
        replacement: { label: 'Choose successor', tooltip: 'Server replacement guidance.' },
      },
    });
    receiveRoles(controller, deps, catalog);

    catalog.roles.forEach(() => controller.handleAdminRoleListModeInput('ArrowDown', 'ArrowDown'));
    expect(deps.updateStatus).toHaveBeenLastCalledWith('New role from catalog');
    controller.handleAdminRoleListModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Server create-role guidance.');

    receiveRoles(controller, deps, catalog);
    controller.handleAdminRoleListModeInput('Enter', 'Enter');
    controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Choose successor: target.');
    controller.handleAdminRoleDeleteReplacementModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Server replacement guidance.');
  });

  it('uses projected delete availability and help without checking role names', () => {
    const deps = createDeps();
    const controller = createAdminController(deps);
    receiveRoles(controller, deps, adminRolesListSchema.parse({
      type: 'admin_roles_list',
      roles: [{ id: 1, name: 'custom-locked', isSystem: false, userCount: 1, permissions: [], editorActions: [{
        ...roleDelete('Delete role custom-locked', 'Delete the current role and reassign affected users.'),
        executor: { ...adapter('admin.denial'), data: { message: 'This role cannot be deleted.' } },
      }] }],
      permissionKeys: [],
      roleActions: {
        add: null,
        replacement: { label: 'Replacement role', tooltip: 'Reassign affected users to this role.' },
      },
    }));
    deps.signalingSend.mockClear();
    controller.handleAdminRoleListModeInput('Enter', 'Enter');
    controller.handleAdminRolePermissionListModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Delete the current role and reassign affected users.');
    controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('This role cannot be deleted.');
    expect(deps.signalingSend).not.toHaveBeenCalled();
    expect(deps.state.mode).not.toBe('adminRoleDeleteReplacement');
  });

  it('announces the permission while navigating and only its value when toggling', () => {
    const deps = createDeps();
    const controller = createAdminController(deps);
    const catalog = roleCatalog();
    catalog.roles[0].editorActions[0] = permission('build', true, 'Create and edit world structures.');
    receiveRoles(controller, deps, catalog);
    deps.signalingSend.mockClear();
    controller.handleAdminRoleListModeInput('Enter', 'Enter');
    deps.sfxUiBlip.mockClear();
    controller.handleAdminRolePermissionListModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Create and edit world structures.');
    expect(deps.sfxUiBlip).toHaveBeenCalledOnce();
    expect(deps.signalingSend).not.toHaveBeenCalled();
    controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
    expect(deps.signalingSend).toHaveBeenLastCalledWith({
      type: 'admin_interaction', action: permission('build', true).executor.action, requestId: expect.any(String),
    });
    expect(deps.updateStatus).not.toHaveBeenLastCalledWith('off');
    const result = { type: 'admin_action_result', action: 'role_update_permissions', requestId: deps.signalingSend.mock.lastCall![0].requestId } as const;
    controller.handleAdminActionResult({ ...result, ok: true, message: '', permissionValue: {
      role: 'builder', permission: 'build', enabled: false, editorAction: permission('build', false),
    } });
    expect(deps.updateStatus).toHaveBeenLastCalledWith('off');
    controller.handleAdminRolePermissionListModeInput('ArrowDown', 'ArrowDown');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('chat: off');
    controller.handleAdminRolePermissionListModeInput('Enter', 'Enter');
    expect(deps.signalingSend).toHaveBeenLastCalledWith({
      type: 'admin_interaction', action: permission('chat', false).executor.action, requestId: expect.any(String),
    });
    deps.updateStatus.mockClear();
    controller.handleAdminActionResult({ ...result, ok: true, message: '', permissionValue: {
      role: 'builder', permission: 'build', enabled: false,
    } });
    expect(deps.updateStatus).not.toHaveBeenCalled();
    controller.handleAdminActionResult({ ...result, requestId: deps.signalingSend.mock.lastCall![0].requestId, ok: false, message: 'Not authorized.' });
    expect(deps.updateStatus).toHaveBeenCalledWith('Not authorized.');
  });

  it('ignores mutation completions from closed editors', () => {
    const deps = createDeps();
    const controller = createAdminController(deps);
    controller.handleAdminActionResult({ type: 'admin_action_result', requestId: 'abandoned',
      ok: true, action: 'role_create', message: 'Created role moderator.' });
    expect(deps.signalingSend).not.toHaveBeenCalled();
    expect(deps.updateStatus).not.toHaveBeenCalled();
  });
});

describe('grid-authored admin choice lists', () => {
  const row = (id: string, label: string, executor: ReturnType<typeof interaction> | { kind: 'client'; adapter: string; data?: Record<string, string> } = interaction(`pick:${id}`)) =>
    ({ id, label, tooltip: `${label} help.`, executor });
  const lastRequest = (deps: ReturnType<typeof createDeps>) => deps.signalingSend.mock.lastCall![0] as { requestId: string; action: unknown };
  const result = (deps: ReturnType<typeof createDeps>, fields: { ok: boolean; message: string; menu?: { title: string; choices: ReturnType<typeof row>[] } }) =>
    ({ type: 'admin_action_result' as const, action: 'item_recover' as const, requestId: lastRequest(deps).requestId, ...fields });

  function openRecovery() {
    const deps = createDeps(), controller = createAdminController(deps);
    controller.setServerAdminMenuActions([rootOffer('list_users', 'List users'), rootOffer('recover_items', 'Recover stowed items')]);
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Stowed items',
      menu: { title: 'Stowed items', choices: [row('a', 'alpha, 3 items'), row('z', 'zed, 1 item')] } }));
    return { deps, controller };
  }

  it('opens each offered level, submits the selected row and steps back one level with Escape', () => {
    const { deps, controller } = openRecovery();
    expect(deps.state.mode).toBe('adminMenu');
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Stowed items', 'alpha, 3 items');
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('zed, 1 item');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(lastRequest(deps)).toMatchObject({ type: 'admin_interaction', action: { id: 'pick:z' } });
    // Navigation before the reply must not change the row Escape will return to.
    controller.handleAdminMenuModeInput('ArrowUp', 'ArrowUp');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Items held by zed',
      menu: { title: 'Items held by zed', choices: [row('key', 'Key (widget), owned by owner')] } }));
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Items held by zed', 'Key (widget), owned by owner');

    controller.handleAdminMenuModeInput('Escape', 'Escape');
    expect(deps.state.mode).toBe('adminMenu');
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Stowed items', 'zed, 1 item');
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Administration', 'Recover stowed items');
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    expect(deps.state.mode).toBe('normal');
  });

  it('keeps the first confirmation when a second destination is selected before the reply', () => {
    const { deps, controller } = openRecovery();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Recover Key', menu: { title: 'Recover Key', choices: [
      row('place', 'Place here'), row('return', 'Return to owner'),
    ] } }));
    deps.signalingSend.mockClear();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    const placed = result(deps, { ok: true, message: 'Placed Key at 1, 2, 0, Ground floor.' });
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(placed);
    expect(deps.signalingSend).toHaveBeenCalledTimes(1);
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Placed Key at 1, 2, 0, Ground floor.');
  });

  it('speaks a denial without sending, keeps a refused level open, and returns to Administration after success', () => {
    const { deps, controller } = openRecovery();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Recover Key', menu: { title: 'Recover Key', choices: [
      row('place', 'Place here'), row('return', 'Return to owner', { kind: 'client', adapter: 'admin.denial', data: { message: 'keeper already owns this item.' } }),
    ] } }));
    const sent = deps.signalingSend.mock.calls.length;
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('keeper already owns this item.');
    expect(deps.sfxUiCancel).toHaveBeenCalled();
    expect(deps.signalingSend).toHaveBeenCalledTimes(sent);

    controller.handleAdminMenuModeInput('ArrowUp', 'ArrowUp');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: false, message: 'That item is no longer stowed.' }));
    expect(deps.updateStatus).toHaveBeenLastCalledWith('That item is no longer stowed.');
    controller.handleAdminMenuModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Place here help.');

    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Placed Key at 1, 2, 0, Ground floor.' }));
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Placed Key at 1, 2, 0, Ground floor.');
    // Back on Administration, at Recover stowed items.
    controller.handleAdminMenuModeInput('ArrowUp', 'ArrowUp');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('List users');
  });

  it('ignores a level that arrives after Escape left the level that asked for it', () => {
    const { deps, controller } = openRecovery();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    const late = result(deps, { ok: true, message: 'Items held by alpha', menu: { title: 'Items held by alpha', choices: [row('key', 'Key')] } });
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    deps.announceMenuEntry.mockClear();
    controller.handleAdminActionResult(late);
    expect(deps.announceMenuEntry).not.toHaveBeenCalled();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(lastRequest(deps)).toMatchObject({ action: { id: 'open:recover_items' } });
  });

  it('confirms a completed move even if Escape stepped back before the reply', () => {
    const { deps, controller } = openRecovery();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    controller.handleAdminActionResult(result(deps, { ok: true, message: 'Recover Key',
      menu: { title: 'Recover Key', choices: [row('place', 'Place here')] } }));
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    const placed = result(deps, { ok: true, message: 'Placed Key at 1, 2, 0, Ground floor.' });
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    deps.updateStatus.mockClear();
    controller.handleAdminActionResult(placed);
    controller.handleAdminActionResult(placed);
    expect(deps.updateStatus).toHaveBeenCalledExactlyOnceWith(placed.message);
    controller.handleAdminMenuModeInput('ArrowUp', 'ArrowUp');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('List users');
  });

  it.each(['root', 'pending', 'open'])('announces loss of the last grant at the %s recovery menu', stage => {
    const deps = createDeps(), controller = createAdminController(deps);
    controller.setServerAdminMenuActions([rootOffer('recover_items', 'Recover stowed items')]);
    controller.openAdminMenu();
    if (stage !== 'root') controller.handleAdminMenuModeInput('Enter', 'Enter');
    if (stage === 'open') controller.handleAdminActionResult(result(deps, { ok: true, message: 'Stowed items',
      menu: { title: 'Stowed items', choices: [row('a', 'alpha, 3 items')] } }));
    controller.setServerAdminMenuActions([]);
    expect(deps.state.mode).toBe('normal');
    expect(deps.updateStatus).toHaveBeenCalledExactlyOnceWith('No user or admin actions available.');
    expect(deps.sfxUiCancel).toHaveBeenCalledOnce();
  });

  it('announces the new root selection if the highlighted offer disappears before Enter', () => {
    const deps = createDeps(), controller = createAdminController(deps);
    const users = rootOffer('list_users', 'List users');
    controller.setServerAdminMenuActions([users, rootOffer('recover_items', 'Recover stowed items')]);
    controller.openAdminMenu();
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    deps.announceMenuEntry.mockClear();
    controller.setServerAdminMenuActions([users]);
    expect(deps.announceMenuEntry).toHaveBeenCalledExactlyOnceWith('Administration', 'List users');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(lastRequest(deps)).toMatchObject({ action: { id: 'open:list_users' } });
  });

  it('keeps the current root selection when a previously visited offer disappears', () => {
    const { deps, controller } = openRecovery();
    controller.handleAdminMenuModeInput('Escape', 'Escape');
    const remaining = [rootOffer('list_users', 'List users'), rootOffer('ban', 'Ban user')];
    controller.setServerAdminMenuActions([...remaining, rootOffer('recover_items', 'Recover stowed items')]);
    controller.handleAdminMenuModeInput('ArrowUp', 'ArrowUp');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Ban user');
    deps.announceMenuEntry.mockClear();
    controller.setServerAdminMenuActions(remaining);
    expect(deps.announceMenuEntry).not.toHaveBeenCalled();
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(lastRequest(deps)).toMatchObject({ action: { id: 'open:ban' } });
  });

  it('closes the open levels when the grid withdraws their Administration entry', () => {
    const { deps, controller } = openRecovery();
    controller.setServerAdminMenuActions([rootOffer('list_users', 'List users'), rootOffer('recover_items', 'Recover stowed items')]);
    controller.handleAdminMenuModeInput('ArrowDown', 'ArrowDown');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('zed, 1 item');
    controller.setServerAdminMenuActions([rootOffer('list_users', 'List users')]);
    expect(deps.state.mode).toBe('adminMenu');
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Administration', 'List users');
    controller.handleAdminMenuModeInput('Enter', 'Enter');
    expect(lastRequest(deps)).toMatchObject({ action: { id: 'open:list_users' } });
  });
});
