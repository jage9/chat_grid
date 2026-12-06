import { MessageDomains } from './messageDomains';
import type { MessageHandlerDeps } from './messageHandlers';
import type { CommandAccess } from './protocol';
import type { SessionState } from '../state/sessionState';

type SessionDependencies = Pick<MessageHandlerDeps,
  'handleAuthRequired' | 'handleAuthResult' | 'handleSessionReplaced' | 'handleAuthPermissions'
  | 'handleAdminRolesList' | 'handleAdminUsersList' | 'handleAdminActionResult' | 'handleGridSettingsResult'> & {
    state: Pick<SessionState, 'userActions' | 'builderCatalog' | 'checkpointUi'>;
  };

/** Session handlers own auth projections; transport and world mutations stay outside. */
export function registerSessionDomain(domains: MessageDomains, deps: SessionDependencies,
  applyCommandAccess: (access: CommandAccess | undefined) => void): void {
  domains.register('auth_required', message => deps.handleAuthRequired(message));
  domains.register('auth_result', message => deps.handleAuthResult(message));
  domains.register('session_replaced', message => deps.handleSessionReplaced(message));
  domains.register('auth_permissions', message => {
    applyCommandAccess(message.commandAccess);
    if (message.userActions) deps.state.userActions = message.userActions;
    if (message.builderMenu) deps.state.builderCatalog.root = message.builderMenu;
    if (message.checkpointUi) deps.state.checkpointUi = message.checkpointUi;
    deps.handleAuthPermissions(message);
  });
  domains.register('admin_roles_list', message => deps.handleAdminRolesList(message));
  domains.register('admin_users_list', message => deps.handleAdminUsersList(message));
  domains.register('admin_action_result', message => deps.handleAdminActionResult(message));
  domains.register('grid_settings_result', message => deps.handleGridSettingsResult?.(message));
}
