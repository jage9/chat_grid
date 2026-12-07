import type { CoordinateEditorRequest } from './coordinateEditor';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import type { MobileTextEntry } from './mobileController';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import { describePropertyHelp, formatPropertyRow } from './propertyControls';
import { createPendingAnnouncement } from './pendingAnnouncement';

type Result = Extract<IncomingMessage, { type: 'grid_settings_result' }>;
type Field = Result['fields'][number];
type State = { mode: GameMode; nicknameInput: string; cursorPos: number };

/** Present the grid's live settings projection through the shared property controls. */
export function createGridSettingsController(deps: {
  openCoordinates?: (request: CoordinateEditorRequest) => void;
  closeCoordinates?: (request: CoordinateEditorRequest) => void;
  state: State;
  send: (packet: OutgoingMessage) => void;
  status: (message: string) => void;
  blip: () => void;
  cue: (success: boolean) => void;
  back: () => void;
  focusGrid: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, replace?: boolean) => void;
  setReplaceTextOnNextType: (replace: boolean) => void;
}) {
  let available = false;
  let activeCoordinates: CoordinateEditorRequest | null = null;
  let coordinateDraft = '';
  let coordinateCompletion: ((ok: boolean, message: string) => void) | null = null;
  let projection: Result | null = null;
  const navigation = createMenuCursor();
  let editing = false;
  let coordinateRevision: number | undefined;
  let sequence = 0;
  let pending: { id: string; action: 'inspect' | 'set'; mode: GameMode; field?: string; revision?: number } | null = null;
  const fieldEditor = createFieldEditorSession({ state: deps.state, status: deps.status, cue: deps.cue,
    text: deps.applyTextInputEdit, setReplace: deps.setReplaceTextOnNextType,
    enter: () => { editing = true; deps.state.mode = 'adminGridSettingsEdit'; } });
  const loading = createPendingAnnouncement(deps.status);

  function clearEditing() {
    if (editing) {
      deps.state.nicknameInput = '';
      deps.state.cursorPos = 0;
    }
    editing = false;
  }

  function reset() {
    fieldEditor.reset();
    navigation.reset();
    activeCoordinates = null; coordinateCompletion = null;
    loading.cancel();
    projection = null;
    pending = null;
    clearEditing();
  }

  function setAvailable(value: boolean) {
    available = value;
    const active = activeCoordinates !== null || pending !== null || editing || deps.state.mode === 'adminGridSettings' || deps.state.mode === 'adminGridSettingsEdit';
    if (!value) {
      reset();
    }
    if (!value && active) {
      deps.state.mode = 'normal';
      deps.status('Grid settings are no longer available.');
      deps.focusGrid();
    }
  }

  function open() {
    if (!available) return;
    reset();
    deps.state.mode = 'adminGridSettings';
    const id = `grid-settings-${++sequence}`;
    pending = { id, action: 'inspect', mode: deps.state.mode };
    loading.start('Loading grid settings...', () => pending?.id === id && deps.state.mode === pending.mode);
    deps.send({ type: 'grid_settings', action: 'inspect', requestId: id });
  }

  function value(field: Field): string { return projection?.values[field.id] ?? ''; }
  function validRevision(value: number | undefined): value is number { return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0; }
  const revisionUnavailable = 'Grid settings revision is unavailable. Reopen settings before retrying.';

  function result(message: Result) {
    if (!pending || message.requestId !== pending.id || deps.state.mode !== pending.mode) return;
    loading.cancel();
    const action = pending.action;
    const stale = action === 'set' && pending.revision !== message.revision;
    const fieldId = pending.field;
    pending = null;
    projection = message;
    const offeredField = fieldId ? message.fields.find(row => row.id === fieldId) : undefined;
    if (coordinateCompletion && (!offeredField || offeredField.editable === false)) {
      fieldEditor.reset(); activeCoordinates = null; coordinateCompletion = null;
      if (message.fields.length) deps.state.mode = 'adminGridSettings';
      else { reset(); deps.back(); }
      deps.status(message.message || 'This property is no longer editable.'); deps.cue(message.ok); return;
    }
    if (message.fields.length && !validRevision(message.revision)) {
      if (coordinateCompletion) {
        const complete = coordinateCompletion; coordinateCompletion = null;
        complete(false, revisionUnavailable); deps.cue(false); return;
      }
      if (editing && fieldEditor.reject(`${revisionUnavailable} Your draft: ${deps.state.nicknameInput}.`, fieldEditor.revision)) return;
      deps.status(revisionUnavailable); deps.cue(false); return;
    }
    if (coordinateCompletion && message.fields.length && message.revision !== undefined) {
      const complete = coordinateCompletion; coordinateCompletion = null;
      if (!message.ok && stale) coordinateRevision = message.revision;
      const feedback = !message.ok && stale
        ? `${message.message} Current coordinates: ${message.values[fieldId ?? ''] ?? ''}. Your draft: ${coordinateDraft}.`
        : message.message;
      complete(message.ok, message.ok ? message.values[fieldId ?? ''] ?? message.message : feedback);
      deps.cue(message.ok);
      return;
    }
    if (!message.fields.length || message.revision === undefined) {
      reset();
      deps.back();
      deps.status(message.message);
      deps.cue(false);
      return;
    }
    navigation.reconcile(message.fields);
    if (!message.ok) {
      const field = fieldId ? message.fields.find(row => row.id === fieldId) : undefined;
      if (field && field.editable !== false && fieldEditor.reject(message.message, String(message.revision), value(field))) return;
      fieldEditor.reset(); clearEditing();
      deps.state.mode = 'adminGridSettings';
      deps.status(`${message.message} ${field ? formatPropertyRow(field.label, value(field), ', ') : ''}`.trim());
      deps.focusGrid(); deps.cue(false); return;
    }
    const accepted = fieldId ? message.values[fieldId] : '';
    fieldEditor.accepted(); clearEditing();
    deps.state.mode = 'adminGridSettings';
    deps.status(action === 'set' ? accepted || message.message : `${message.message} ${formatPropertyRow(message.fields[navigation.index].label, value(message.fields[navigation.index]), ', ')}`.trim());
    deps.focusGrid(); deps.cue(true);
  }

  function cancelField(): boolean {
    fieldEditor.reset(); clearEditing(); deps.state.mode = 'adminGridSettings';
    if (pending) pending.mode = deps.state.mode;
    const fields = projection?.fields ?? []; navigation.reconcile(fields);
    const field = fields[navigation.index];
    if (field) deps.status(formatPropertyRow(field.label, value(field), ', '));
    deps.focusGrid(); return false;
  }

  function handleInput(code: string, key: string, ctrlKey = false) {
    if (code === 'Escape') {
      if (editing) fieldEditor.handle(code, key, ctrlKey);
      else { reset(); deps.back(); deps.focusGrid(); }
      return;
    }
    if (!available || pending || !projection) return;
    if (!validRevision(projection.revision)) { deps.status(revisionUnavailable); deps.cue(false); return; }
    if (editing) { fieldEditor.handle(code, key, ctrlKey); return; }
    const rows = projection.fields;
    const control = navigation.handle(code, key, rows, {
      label: field => formatPropertyRow(field.label, value(field), ', '),
      tooltip: field => describePropertyHelp(field.label, field, field.editable !== false),
      updateStatus: deps.status, blip: deps.blip,
    });
    if (control.type !== 'select') return;
    const field = rows[navigation.index];
    if (field.editable === false) return;
    if (field.valueType === 'coordinates' && deps.openCoordinates) {
      coordinateRevision = projection.revision;
      fieldEditor.delegate<boolean>({ active: () => available,
        open: (onSelect) => {
          const request: CoordinateEditorRequest = { title: field.label, value: value(field), metadata: field,
            onSubmit: (draft, complete) => {
              if (!available || !projection || pending || activeCoordinates !== request) return;
              if (!validRevision(projection.revision) || !validRevision(coordinateRevision)) { complete(false, revisionUnavailable); deps.cue(false); return; }
              const offered = projection.fields.find(row => row.id === field.id);
              if (!offered || offered.editable === false) { complete(false, 'This property is no longer editable.'); return; }
              const id = `grid-settings-${++sequence}`;
              pending = { id, action: 'set', mode: deps.state.mode, field: field.id, revision: coordinateRevision };
              coordinateDraft = draft; coordinateCompletion = complete;
              deps.send({ type: 'grid_settings', action: 'set', requestId: id, field: field.id, value: draft, expectedRevision: coordinateRevision });
            }, onClose: onSelect };
          activeCoordinates = request; deps.openCoordinates!(request);
          return () => { deps.closeCoordinates?.(request); if (activeCoordinates === request) { activeCoordinates = null; coordinateCompletion = null; } };
        }, select: saved => {
          activeCoordinates = null; coordinateCompletion = null; pending = null;
          deps.state.mode = 'adminGridSettings'; navigation.reconcile(projection?.fields ?? []);
          const current = projection?.fields.find(row => row.id === field.id);
          if (!saved && current) deps.status(formatPropertyRow(current.label, value(current)));
        }, cancel: () => {} });
      return;
    }
    fieldEditor.open({ id: field.id, label: field.label, value: value(field), revision: String(projection.revision),
      metadata: () => {
        const row = projection?.fields.find(row => row.id === field.id);
        return row?.editable === false ? undefined : row;
      }, active: () => available && !!projection,
      submit: (value, revision) => {
        if (pending || !projection) return false;
        const id = `grid-settings-${++sequence}`, expectedRevision = Number(revision);
        if (!validRevision(expectedRevision) || !validRevision(projection.revision)) { deps.status(revisionUnavailable); deps.cue(false); return false; }
        pending = { id, action: 'set', mode: deps.state.mode, field: field.id, revision: expectedRevision };
        deps.send({ type: 'grid_settings', action: 'set', requestId: id, field: field.id, value: String(value), expectedRevision }); return true;
      }, submitted: () => {}, cancel: cancelField });
    deps.blip();
  }

  return {
    open, reset, result, handleInput, setAvailable,
    getTextEntry: (): MobileTextEntry | null => editing ? fieldEditor.getTextEntry() : null,
  };
}
