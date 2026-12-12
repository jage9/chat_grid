import type { ConfirmationRequest } from '../input/confirmationController';
import { formatMenuOpening, orderedMoveAction, orderedMoveShortcut, type CommandDescriptor, type ModeInput } from '../input/commandTypes';
import { createMenuCursor, type MenuCursor } from '../input/menuCursor';
import { createFieldEditorSession } from '../input/fieldEditorSession';
import { createPendingAnnouncement } from '../input/pendingAnnouncement';
import { describePropertyHelp } from '../input/propertyControls';
import type { SoundPickerRequest } from '../input/soundLibraryController';
import type { MobileTextEntry } from '../input/mobileController';
import type { IncomingMessage, OutgoingMessage, ItemInteractionView, ItemInteractionAction } from '../network/protocol';
import { type GameState } from '../state/gameState';
type Deps = {
  state: {
    ui: Pick<GameState['ui'], 'mode' | 'nicknameInput' | 'cursorPos'>;
    world: Pick<GameState['world'], 'items'>;
    player: Pick<GameState['player'], 'id' | 'x' | 'y' | 'z'>;
  };
  send: (message: OutgoingMessage) => void;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
  status: (text: string, interrupt?: boolean) => void;
  recordMessage?: (text: string) => void;
  blip: () => void;
  cancel: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, allowReplaceOnNextType?: boolean) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
  openSoundPicker?: (request: SoundPickerRequest) => boolean;
  closeSoundPicker?: (request: SoundPickerRequest) => boolean;
};
export type InteractionOpening = { onCancel?: () => void; pendingMessage?: string };
const adjustments: Record<string, string> = { ArrowLeft: 'previous', ArrowRight: 'next', PageUp: 'pageUp', PageDown: 'pageDown' };
/** Present server-authored ordinary interactions without item-specific modes or rules. */
export function createInteractionController(deps: Deps) {
  let itemId: string | null = null;
  let sessionId: string | null = null;
  let view: ItemInteractionView | null = null;
  const menus = new Map<string, MenuCursor>();
  let sequence = 0;
  let opening = false;
  let openingOptions: InteractionOpening | undefined;
  const waiting = createPendingAnnouncement(deps.status);
  let version: number | undefined;
  let pending: {
    requestId: string;
    /** Set only when typed text was submitted, so a refusal returns to the draft. */
    text?: string;
    /** A Left/Right or Page adjustment, announced through the shared property feedback. */
    adjust?: boolean;
    back?: boolean;
  } | null = null;
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.status,
    cue: ok => ok ? deps.blip() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit,
    enter: () => { deps.state.ui.mode = 'itemInteractionText'; } });
  function navigation(next = view): MenuCursor {
    if (!next) throw new Error('No interaction view is open.');
    let cursor = menus.get(next.id);
    if (!cursor) { cursor = createMenuCursor(); menus.set(next.id, cursor); cursor.open(next.rows); }
    return cursor;
  }
  function reset(notify = true): void {
    if (notify && itemId && sessionId) deps.send({ type: 'item_session_exit', itemId, sessionId });
    sessionId = null;
    fieldEditor.reset();
    itemId = null;
    view = null;
    pending = null;
    waiting.cancel();
    opening = false;
    openingOptions = undefined;
    version = undefined;
    menus.clear();
  }
  function close(notify = true): void {
    const ownedMode = deps.state.ui.mode === 'itemInteraction' || deps.state.ui.mode === 'itemInteractionText';
    reset(notify);
    if (ownedMode) {
      deps.state.ui.mode = 'normal';
      deps.state.ui.nicknameInput = '';
      deps.state.ui.cursorPos = 0;
    }
  }
  function closed(message: Extract<IncomingMessage, { type: 'item_session_closed' }>): boolean {
    if (message.kind !== 'interaction' || message.itemId !== itemId || message.sessionId !== sessionId) return false;
    close(false);
    if (message.reason) deps.status(message.reason);
    return true;
  }
  function send(action: ItemInteractionAction, value?: string, kind: 'text' | 'adjust' | 'choice' | 'back' = 'choice'): boolean {
    if (!itemId || pending)
      return false;
    const requestId = `interaction-${++sequence}`;
    pending = { requestId, ...(kind === 'text' ? { text: value } : {}), ...(kind === 'adjust' ? { adjust: true } : {}), ...(kind === 'back' ? { back: true } : {}) };
    waiting.start((opening ? openingOptions?.pendingMessage : undefined) ?? 'Working...', () => pending?.requestId === requestId);
    deps.send({ type: 'item_interaction', itemId, requestId, action, value, ...(sessionId ? { sessionId } : {}) });
    return true;
  }
  function cancelView(): void {
    const onCancel = openingOptions?.onCancel;
    close();
    onCancel?.();
  }
  function back(): void {
    if (view?.back) send(view.back, undefined, 'back');
    else cancelView();
  }
  function present(next: ItemInteractionView, { announce = true, opensView = false, polite = false } = {}): void {
    const announceStatus = polite ? (text: string) => deps.status(text, false) : deps.status;
    if (view) navigation().reconcile(view.rows);
    view = next;
    navigation(next).reconcile(next.rows, next.focus || undefined);
    if (next.kind === 'text') {
      fieldEditor.open({ id: next.id, label: next.title, value: next.value, trim: false, replace: false,
        metadata: () => view === next ? { valueType: 'text', maxLength: next.maxLength, inserts: next.inserts } : undefined,
        active: () => view === next && deps.state.ui.mode === 'itemInteractionText',
        submit: value => next.submit ? send(next.submit, String(value), 'text') : false,
        submitted: () => {}, cancel: () => { if (pending) return false; back(); } }, announceStatus);
    } else if (next.kind === 'confirm') {
      fieldEditor.delegate<void>({ active: () => view === next,
        open: (onConfirm, onCancel) => {
          const request = { prompt: next.message || next.title, onConfirm, onCancel };
          deps.confirm(request); return () => { deps.closeConfirmation(request); };
        }, select: () => {
          deps.state.ui.mode = 'itemInteraction';
          if (next.submit) send(next.submit);
        }, cancel: () => {
          deps.state.ui.mode = 'itemInteraction';
          back();
        } });
    } else {
      fieldEditor.reset(); deps.state.ui.mode = 'itemInteraction';
      if (announce) {
        const selected = next.rows[navigation().index]?.label;
        announceStatus(opensView && selected !== undefined
          ? formatMenuOpening(next.title, selected)
          : selected ?? next.message ?? next.title);
      }
    }
  }

  function result(message: Extract<IncomingMessage, {
    type: 'item_interaction_result';
  }>): void {
    if (message.requestId && (message.itemId !== itemId || message.requestId !== pending?.requestId))
      return;
    const submitted = pending;
    pending = null;
    waiting.cancel();
    if (message.close) {
      const onCancel = submitted?.back ? openingOptions?.onCancel : undefined;
      close(false);
      if (message.message) {
        if (message.recordMessage && deps.recordMessage) deps.recordMessage(message.message);
        else deps.status(message.message);
      }
      if (!message.ok) deps.cancel();
      onCancel?.();
      return;
    }
    if (!message.ok) {
      if (opening) cancelView();
      if (submitted?.text !== undefined && fieldEditor.reject(message.message)) return;
      if (view?.kind === 'confirm' && (deps.state.ui.mode === 'confirmYesNo' || deps.state.ui.mode === 'itemInteraction'))
        present(view);
      deps.status(message.message);
      deps.cancel();
      return;
    }
    fieldEditor.accepted();
    if (submitted?.text !== undefined && deps.state.ui.nicknameInput !== submitted.text) {
      deps.status(message.message);
      return;
    }
    const mayPresent = itemId === null || opening || deps.state.ui.mode === 'itemInteraction' || deps.state.ui.mode === 'itemInteractionText' || (view?.kind === 'confirm' && deps.state.ui.mode === 'confirmYesNo');
    const newSession = itemId !== message.itemId || sessionId !== (message.sessionId ?? null);
    const opensView = newSession || opening || view?.id !== message.view?.id;
    if (newSession) {
      menus.clear();
      view = null;
    }
    itemId = message.itemId;
    sessionId = message.sessionId ?? null;
    version = deps.state.world.items.get(itemId)?.version;
    opening = false;
    if (message.view) {
      // A view pushed by the grid can follow rule dialogue in the same speech stream.
      if (mayPresent) present(message.view, {
        announce: !message.message, opensView, polite: opensView && !message.requestId,
      });
      else view = message.view;
    }
    if (submitted?.adjust && message.message)
      fieldEditor.confirm(message.message);
    else if (message.message)
      deps.status(message.message);
  }
  function reconcile(): void {
    if (!itemId)
      return;
    const item = deps.state.world.items.get(itemId);
    // Refresh only read-only lists. Text and confirmation retain their original
    // opaque conflict context, even if another visitor changes the item.
    if (deps.state.ui.mode === 'itemInteraction' && item && view?.kind === 'list' && view.refresh && !pending && item.version !== version) {
      version = item.version;
      send(view.refresh);
    }
  }
  function commands(): Array<CommandDescriptor & {
    run: () => void;
  }> {
    if (!view || view.kind !== 'list')
      return [];
    const offered = view;
    // The selected entry's own actions come first, then the screen's.
    const selected = offered.rows[navigation().index];
    const menu = (selected?.menu ?? []).map(entry => ({ id: `menu:${entry.id}`, label: entry.label, tooltip: entry.tooltip,
      shortcut: orderedMoveShortcut(entry.id), section: selected!.label,
      run: () => { if (view === offered && !pending) send(entry.action); } }));
    return [...menu, ...view.commands.map(row => ({ id: row.id, label: row.label, tooltip: row.tooltip, shortcut: row.shortcut, section: offered.title, run: () => { if (view === offered && view.commands.includes(row)) send(row.action); } }))];
  }
  function handleInput(mode: string, input: ModeInput): boolean {
    if (mode === 'itemInteraction' && opening && !view) {
      if (input.code === 'Escape') { cancelView(); deps.cancel(); }
      return true;
    }
    if (mode === 'itemInteractionText' && view?.kind === 'text') {
      if (!pending) fieldEditor.handle(input.code, input.key, input.ctrlKey);
      return true;
    }
    if (mode !== 'itemInteraction' || !view)
      return false;
    if (input.code === 'Enter' && input.shiftKey) {
      const row = view.commands.find(row => row.shortcut === 'Shift+Enter');
      if (row)
        send(row.action);
      return true;
    }
    const selected = view.rows[navigation().index];
    const move = orderedMoveAction(input, selected?.menu, Boolean(selected?.menu.length));
    if (move) {
      if (move === 'blocked') { deps.status('It cannot move further.'); deps.cancel(); }
      else if (move !== 'ignored' && !pending) send(move.action);
      return true;
    }
    const operation = adjustments[input.code];
    if (operation && selected?.adjust) {
      if (!pending) send(selected.adjust, operation, 'adjust');
      return true;
    }
    const previous = navigation().selectedId;
    const control = navigation().handle(input.code, input.key, view.rows, { label: row => row.label, updateStatus: deps.status, blip: deps.blip,
      tooltip: row => row.field ? describePropertyHelp(row.label, { ...row.field, range: row.field.range ? { ...row.field.range, step: row.field.range.step ?? undefined } : undefined, tooltip: row.tooltip || undefined }, true, row.field.value) : row.tooltip });
    if (control.type === 'select' && previous && !view.rows.some(row => row.id === previous)) {
      deps.status('This action is no longer available.'); deps.cancel(); return true;
    }
    const chosen = view.rows[navigation().index];
    if (control.type === 'select' && chosen?.sound && deps.openSoundPicker) chooseSound(chosen);
    else if (control.type === 'select' && chosen)
      send(chosen.action);
    else if (control.type === 'cancel' && !pending) {
      back();
      deps.cancel();
    }
    return true;
  }
  /** Pick a library sound with the shared chooser, then send it with the row's action. */
  function chooseSound(row: ItemInteractionView['rows'][number]): void {
    const offered = view;
    const sound = row.sound!;
    fieldEditor.delegate<string>({ active: () => view === offered,
      open: (onSelect, onCancel) => {
        const request: SoundPickerRequest = { title: `Select ${row.label.split(',')[0]}`, purpose: sound.purpose, current: sound.value, inserts: sound.inserts, allowNone: true, onSelect, onCancel };
        if (!deps.openSoundPicker?.(request)) { onCancel(); return; }
        return () => { deps.closeSoundPicker?.(request); };
      },
      select: value => { deps.state.ui.mode = 'itemInteraction'; send(row.action, value === 'none' ? '' : value); },
      cancel: () => { deps.state.ui.mode = 'itemInteraction'; deps.status(row.label); } });
  }
  /** Start a server-authored interaction, such as an item's rules, from outside the item's use. */
  function open(target: string, action: ItemInteractionAction, options?: InteractionOpening): void {
    close();
    itemId = target;
    opening = true;
    openingOptions = options;
    deps.state.ui.mode = 'itemInteraction';
    send(action);
  }
  function textEntry(): MobileTextEntry | null {
    const entry = deps.state.ui.mode === 'itemInteractionText' && view?.kind === 'text' ? fieldEditor.getTextEntry() : null;
    return entry && view ? { ...entry, submitLabel: view.submitLabel } : null;
  }
  return { open, reset, result, closed, reconcile, commands, handleInput, textEntry };
}
