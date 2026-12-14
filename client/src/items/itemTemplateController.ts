import type { ModeInput } from '../input/commandTypes';
import type { ConfirmationRequest } from '../input/confirmationController';
import type { MobileTextEntry } from '../input/mobileController';
import { createPendingAnnouncement } from '../input/pendingAnnouncement';
import { createTextEditorSession, type TextEditorDependencies } from '../input/textEditorSession';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import type { TemplateImportOffer } from '../state/sessionState';

type Request = Extract<OutgoingMessage, { type: 'item_template' }>;
type Result = Extract<IncomingMessage, { type: 'item_template_result' }>;

const MODE: GameMode = 'itemTemplateText';
const WAITING: Record<Request['action'], string> = {
  export: 'Preparing template...',
  preview: 'Checking template...',
  import: 'Placing item...',
};

/**
 * Export an item's template into a text field for copying, or import pasted
 * template text: the grid previews it, a default-No confirmation reads the
 * preview, and Yes sends the same text with that preview's token. The grid
 * places it only if the preview still describes what it would place.
 */
export function createItemTemplateController(deps: Omit<TextEditorDependencies, 'state'> & {
  state: TextEditorDependencies['state'] & { mode: GameMode };
  send: (packet: Request) => boolean;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
  status: (message: string) => void;
  cue: (ok: boolean) => void;
  /** Keep a placement in message history, as Add item does. */
  record: (message: string) => void;
  touchControls: () => boolean;
  /** Copy to the system clipboard and return what to announce. */
  copy: (text: string) => Promise<string>;
  importOffer: () => TemplateImportOffer | undefined;
}) {
  const editor = createTextEditorSession(deps);
  const waiting = createPendingAnnouncement(deps.status);
  let sequence = 0;
  let pending: Request | null = null;
  let confirmation: ConfirmationRequest | null = null;
  // What the open field is: exported text to copy, or an import draft.
  let field: { kind: 'export' } | { kind: 'import'; label: string; maxLength: number } | null = null;
  // The mode an export was asked from: its text opens only there, and Escape returns to it.
  let origin: GameMode = 'normal';

  function stillCurrent(sent: Request): boolean {
    if (sent.action === 'export') return deps.state.mode === origin;
    return deps.state.mode === MODE && (sent.action !== 'preview' || deps.state.nicknameInput === sent.text);
  }

  function request(packet: Omit<Request, 'type' | 'requestId'>): boolean {
    const next: Request = { type: 'item_template', requestId: `template-${++sequence}`, ...packet };
    if (!deps.send(next)) {
      deps.status('Connect to the grid first.');
      deps.cue(false);
      return false;
    }
    pending = next;
    waiting.start(WAITING[next.action], () => pending === next && stillCurrent(next));
    return true;
  }

  function reset(): void {
    pending = null;
    waiting.cancel();
    const open = confirmation;
    confirmation = null;
    if (open) deps.closeConfirmation(open);
    const back = field?.kind === 'export' ? origin : 'normal';
    const owned = field !== null || open !== null;
    field = null;
    editor.reset();
    if (owned && (deps.state.mode === MODE || deps.state.mode === 'confirmYesNo')) {
      deps.state.mode = back;
      deps.state.nicknameInput = '';
      deps.state.cursorPos = 0;
    }
  }

  function close(message: string, ok: boolean): void {
    reset();
    deps.status(message);
    deps.cue(ok);
  }

  function openField(value: string, announcement: string): void {
    const current = field;
    if (!current) return;
    deps.state.mode = MODE;
    editor.open({
      value,
      allowReplace: true,
      presentation: () => ({
        label: current.kind === 'export' ? 'Template' : current.label,
        maxLength: current.kind === 'export' ? Math.max(value.length, 1) : current.maxLength,
        inputMode: 'text',
        readOnly: current.kind === 'export',
        submitLabel: current.kind !== 'export' ? 'Preview' : deps.touchControls() ? 'Copy' : 'Close',
      }),
      submit: text => {
        if (pending) return;
        if (current.kind === 'export') {
          // Touch has no Control+C, so its button copies and Cancel closes.
          if (!deps.touchControls()) { close('Closed.', false); return; }
          void deps.copy(text).then(message => { if (field === current && deps.state.mode === MODE) deps.status(message); });
          return;
        }
        if (!text.trim()) { deps.status('Paste a template first.'); deps.cue(false); return; }
        request({ action: 'preview', text });
      },
      cancel: () => close('Closed.', false),
    });
    deps.status(announcement);
  }

  function preview(text: string, message: string, previewToken: string | undefined): void {
    const current: ConfirmationRequest = {
      prompt: message,
      onConfirm: () => {
        if (confirmation !== current) return;
        confirmation = null;
        deps.state.mode = MODE;
        request({ action: 'import', text, previewToken });
      },
      onCancel: () => {
        if (confirmation !== current) return;
        confirmation = null;
        if (field?.kind === 'import') openField(text, `Not placed. Back to ${field.label}.`);
      },
    };
    confirmation = current;
    deps.confirm(current);
  }

  return {
    reset,
    /** Ask the grid for an item's template text. */
    exportItem(itemId: string): void {
      reset();
      origin = deps.state.mode;
      request({ action: 'export', itemId });
    },
    /** Open an empty field for pasting template text. */
    openImport(): void {
      const offer = deps.importOffer();
      if (!offer) { deps.status('This grid does not offer template import.'); deps.cue(false); return; }
      reset();
      field = { kind: 'import', label: offer.label, maxLength: offer.maxLength };
      openField('', `Edit ${offer.label}.`);
    },
    result(message: Result): void {
      const sent = pending;
      if (!sent || message.requestId !== sent.requestId || message.action !== sent.action) return;
      pending = null;
      waiting.cancel();
      if (!stillCurrent(sent)) return;
      if (sent.action === 'export') {
        if (!message.ok || message.text == null) { close(message.message, false); return; }
        field = { kind: 'export' };
        const hint = deps.touchControls() ? 'Choose Copy.' : 'Copy it with Control+C.';
        openField(message.text, `${message.message} ${hint}`);
        return;
      }
      if (!message.ok) {
        // Back to the same draft, so the text can be fixed or tried again.
        deps.state.mode = MODE;
        deps.state.nicknameInput = sent.text ?? '';
        deps.state.cursorPos = deps.state.nicknameInput.length;
        deps.setReplace(false);
        deps.status(message.message);
        deps.cue(false);
        return;
      }
      if (sent.action === 'preview') preview(sent.text ?? '', message.message, message.previewToken ?? undefined);
      else { reset(); deps.record(message.message); }
    },
    handle({ code, key, ctrlKey, repeat }: ModeInput): void {
      if (pending?.action === 'import') return;
      if (ctrlKey && code === 'KeyA') {
        deps.setReplace(true);
        deps.state.cursorPos = deps.state.nicknameInput.length;
        deps.status('Template selected.');
        return;
      }
      if (field?.kind === 'export' && !['ArrowLeft', 'ArrowRight', 'Home', 'End', 'Enter', 'Escape'].includes(code)) return;
      if (pending && code === 'Escape') { close('Cancelled.', false); return; }
      if (pending && code === 'Enter') return;
      editor.handle({ code, key, ctrlKey, repeat });
    },
    getTextEntry(): MobileTextEntry | null {
      return field && pending?.action !== 'import' ? editor.getTextEntry() : null;
    },
  };
}
