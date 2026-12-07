// @vitest-environment jsdom
import { expect, it, vi } from 'vitest';
import { createEffectEditor } from './effectEditor';
import { setupKeyboardInputHandlers } from './keyboardController';
import { incomingMessageSchema, type OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/gameState';

it.each([
  ['Applications', 'ContextMenu', false],
  ['Shift+F10', 'F10', true],
  ['Shift+K', 'KeyK', true],
  ['right-click', '', false],
] as const)('opens the selected effect commands through %s and preserves selection', (_name, code, shiftKey) => {
  document.body.innerHTML = '<canvas tabindex="0"></canvas><div></div><button></button><dialog></dialog>';
  const canvas = document.querySelector('canvas')!;
  const state = { session: { running: true }, mode: 'effectSelect' as GameMode, keysPressed: {}, nicknameInput: '', cursorPos: 0 };
  const send = vi.fn<(packet: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  const preview = vi.fn(), status = vi.fn();
  const editor = createEffectEditor({ enter: () => { state.mode = 'effectSelect'; }, active: () => state.mode === 'effectSelect',
    send, preview, status, blip: vi.fn(), cancel: vi.fn(), voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), stopPreview: vi.fn() });
  editor.open('item', 'speaker', vi.fn());
  const actions = [
    { id: 'preview', label: 'Preview', tooltip: 'Private preview.' },
    { id: 'controls', label: 'Open controls', tooltip: 'Edit effect.', page: 'chain', action: 'open:1' },
    { id: 'bypass', label: 'Bypass', tooltip: 'Disable this stage.', page: '1', action: 'bypass' },
  ];
  const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
    page: 'chain', revision: '7', chain: [], ok: true, title: 'Effects', message: '',
    rows: [
      { id: 'open:0', label: '1. Delay', tooltip: 'Edit delay.' },
      { id: 'open:1', label: '2. Echo', tooltip: 'Edit echo.', contextActions: actions },
    ] });
  if (packet.type !== 'effect_editor_result') throw new Error('Wrong packet');
  editor.receive(packet);
  editor.key('ArrowDown', '', false);
  let commands: ReturnType<typeof editor.getContextCommands> = [];
  const openCommandPalette = vi.fn(() => { commands = editor.getContextCommands(); state.mode = 'commandPalette'; });
  const listeners = vi.spyOn(document, 'addEventListener'), windowListeners = vi.spyOn(window, 'addEventListener');
  setupKeyboardInputHandlers({
    dom: { canvas, settingsModal: document.querySelector('div')!, settingsButton: document.querySelector('button')!, mobileCommandDialog: document.querySelector('dialog')! },
    state, canOpenCommandPaletteInMode: mode => mode === 'effectSelect' || mode === 'commandPalette', openCommandPalette,
    onPointerContextMenu: event => { event.preventDefault(); openCommandPalette(); },
    handleModeInput: input => editor.key(input.code, input.key, input.shiftKey, input.ctrlKey),
    isTextEditingMode: () => false, closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
    getModeKeyUpTarget: () => null, onModeKeyUp: vi.fn(), onReleaseAllKeys: vi.fn(), pasteIntoActiveTextInput: () => false,
    updateStatus: status, setReplaceTextOnNextType: vi.fn(),
  });
  canvas.focus();
  try {
    const event = code
      ? new KeyboardEvent('keydown', { code, shiftKey, bubbles: true, cancelable: true })
      : new MouseEvent('contextmenu', { button: 2, bubbles: true, cancelable: true });
    expect(canvas.dispatchEvent(event)).toBe(false);
    expect(openCommandPalette).toHaveBeenCalledOnce();
    expect(commands.map(command => command.id)).toEqual(['preview', 'controls', 'bypass']);
    state.mode = 'effectSelect';
    expect(editor.getContextCommands().map(command => command.id)).toEqual(['preview', 'controls', 'bypass']);
    commands[0].run();
    expect(preview).toHaveBeenCalledWith('item', 'speaker', []);
    expect(send).toHaveBeenCalledOnce();
    commands[2].run();
    expect(send.mock.lastCall![0]).toMatchObject({ targetId: 'speaker', revision: '7', page: '1', action: 'bypass' });
    expect(editor.getContextCommands()).toEqual([]);
  } finally {
    for (const [type, listener, options] of listeners.mock.calls) document.removeEventListener(type, listener, options);
    for (const [type, listener, options] of windowListeners.mock.calls) window.removeEventListener(type, listener, options);
    vi.restoreAllMocks();
  }
});
