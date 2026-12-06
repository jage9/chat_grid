import type { OutgoingMessage } from '../protocol';

/** Requests produced by the normal command, editor and interaction surfaces. */
export const browserRequests = [
  { type: 'auth_login', username: 'player', password: 'password' },
  { type: 'auth_resume', sessionToken: 'session' },
  { type: 'auth_reconnect', reconnectToken: 'reconnect' },
  { type: 'welcome_ready' },
  { type: 'move', dx: 1, dy: 0, relativeToFacing: true },
  { type: 'command_menu', requestId: 'menu', supportedIds: ['openChat'], localFacts: {} },
  { type: 'command_text_request', requestId: 'text', commandId: 'openChat' },
  { type: 'platform_update', platformId: 'hall', field: 'environmentPriority', operation: 'next', expectedRevision: 'revision', requestId: 'property' },
  { type: 'effect_editor', target: 'platform', targetId: 'hall', page: 'add', action: 'add:reverb', revision: 'revision', requestId: 'effects' },
  { type: 'item_use', itemId: 'item' },
  { type: 'item_interaction', itemId: 'item', sessionId: 'session', requestId: 'interaction', action: { id: 'save', data: {} }, value: 'Text' },
  { type: 'item_session_exit', itemId: 'item', sessionId: 'session' },
] satisfies OutgoingMessage[];
