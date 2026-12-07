import type { BuilderField } from '../state/builderCatalog';
import type { BuilderAuthoring, DoorAction, IncomingMessage } from '../network/protocol';
import type { WallDoor, WallStructure } from '../state/gameState';
import type { GameMode } from '../state/interfaceState';
import type { OptionSelectorRequest } from './optionSelector';
import type { ConfirmationRequest } from './confirmationController';
import type { MobileTextEntry } from './mobileController';
import { createBuilderFieldSession, type ProjectedBuilderField } from './builderFieldSession';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import { applyTextInput, mapTextInputKey } from './textInput';
import { formatPropertyRow, describePropertyHelp } from './propertyControls';
import { acceptsPinInput } from '../state/pinPolicy';

type Property = 'title' | 'unlockMode' | 'clearPin' | 'pin' | 'keypadSides' | 'pinRequiredFor' | 'unlockTimeoutSeconds' | 'delete';
type DoorSelection = { wallId: string; doorId: string; back: () => void };
let deletionSequence = 0;
type Deps = {
  getFields: () => BuilderField[];
  send: (packet: DoorAction) => void;
  sendBuilder: (packet: BuilderAuthoring) => void;
  choose: (request: OptionSelectorRequest) => void;
  closeChoice?: (request: OptionSelectorRequest) => boolean;
  confirm: (request: ConfirmationRequest) => void;
  closeConfirmation?: (request: ConfirmationRequest) => boolean;
  status: (message: string) => void;
  setMode: (mode: GameMode) => void;
  getWall: (id: string) => WallStructure | undefined;
  cue: (success: boolean) => void;
  blip: () => void;
  keypadSound: (name: 'keypad' | 'keypad_good' | 'keypad_bad') => Promise<void>;
  textState: { nicknameInput: string; cursorPos: number };
  applyTextInputEdit: (
    code: string,
    key: string,
    maxLength: number,
    ctrlKey?: boolean,
    allowReplaceOnNextType?: boolean,
  ) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
};

/** Native World Builder property controls, with private confirmed PIN input. */
export function createDoorSettingsController(deps: Deps) {
  let selection: DoorSelection | null = null;
  let pinRevision: string | undefined;
  let deletion: { id: string; selection: DoorSelection } | null = null;
  const navigation = createMenuCursor();
  let editing: 'pin' | 'confirmPin' | null = null;
  let text = '';
  let cursor = 0;
  let replace = false;
  let newPin = '';
  let digitSounds = Promise.resolve();

  function beep(count = 1) {
    for (let i = 0; i < count; i++)
      digitSounds = digitSounds.then(() => deps.keypadSound('keypad')).catch(() => undefined);
  }

  const fieldEditor = createFieldEditorSession({ state: deps.textState, status: deps.status, cue: deps.cue,
    text: deps.applyTextInputEdit, setReplace: deps.setReplaceTextOnNextType, enter: () => deps.setMode('doorSettingsEdit') });
  const fields = createBuilderFieldSession({ send: deps.sendBuilder, status: deps.status, cue: deps.cue });

  function door(): WallDoor | undefined {
    if (!selection || !deps.getWall(selection.wallId)?.doors?.some((entry) => entry.id === selection?.doorId)) return undefined;
    return fields.entity() as WallDoor | undefined;
  }

  function options(property: Property): { id: string; label: string }[] {
    return fields.field(property)?.options ?? [];
  }

  function propertyMetadata(property: Property): ProjectedBuilderField { return fields.field(property) ?? { id: property, label: property, tooltip: '' }; }

  function entries() {
    return fields.fields().map((field) => ({
      id: field.id as Property, name: field.label, value: fields.display(field),
      label: field.value === undefined ? field.label : formatPropertyRow(field.label, fields.display(field), ', '),
    }));
  }

  function clearInput() {
    text = newPin = '';
    cursor = 0;
    editing = null;
  }

  function menu() {
    clearInput();
    const rows = entries();
    if (!door() || !rows.length) {
      const back = selection?.back;
      close();
      back?.();
      deps.status('This door is no longer available.');
      return;
    }
    navigation.reconcile(rows);
    deps.setMode('doorSettings');
    deps.status(`Door settings. ${rows[navigation.index].label}`);
  }

  function close() {
    clearInput();
    fieldEditor.reset();
    navigation.reset();
    selection = null;
    fields.reset();
    deletion = null;
  }

  function sendPin(pin: string, expectedRevision = fields.revision()) {
    if (!door() || !selection) { menu(); return; }
    fields.set('pin', undefined, pin, true, expectedRevision);
    clearInput();
    deps.setMode('doorSettings');
  }

  function beginEdit(property: 'pin' | 'confirmPin', value = '') {
    const policy = propertyMetadata('pin').pinPolicy;
    if (!policy) {
      deps.status('This grid did not provide PIN controls.');
      return;
    }
    fieldEditor.reset();
    editing = property;
    if (property !== 'confirmPin') pinRevision = fields.revision();
    text = value;
    cursor = text.length;
    replace = true;
    deps.setMode('doorSettingsEdit');
    deps.status(property === 'pin' ? policy.setupPrompt : policy.confirmationPrompt);
  }

  function handleMenu(code: string, key: string) {
    if (!selection) return;
    if (!deps.getFields().length) { const back = selection.back; close(); back(); deps.status('Door settings access changed.'); return; }
    if (code === 'Escape') {
      const back = selection.back;
      close();
      back();
      return;
    }
    if (deletion) return;
    const rows = entries();
    const current = door();
    if (!current || !rows.length) {
      menu();
      return;
    }
    navigation.reconcile(rows);
    const property = rows[navigation.index].id;
    if (fields.adjust(property, code)) return;
    const control = navigation.handle(code, key, rows, {
      label: (row) => row.label,
      tooltip: (row) => describePropertyHelp(row.name, propertyMetadata(row.id), true),
      updateStatus: deps.status,
      blip: deps.blip,
    });
    if (control.type !== 'select') return;
    const expectedRevision = fields.revision();
    if (property === 'delete' || property === 'clearPin') {
      const selected = selection; const revision = current.revision;
      fieldEditor.delegate<void>({ active: () => selection === selected && !!deps.getFields().length,
        open: (onConfirm, onCancel) => {
          const request = { prompt: propertyMetadata(property).confirmation ?? propertyMetadata(property).label,
            onConfirm, onCancel };
          deps.confirm(request); return () => { deps.closeConfirmation?.(request); };
        }, cancel: menu, select: () => {
          if (!door()) { menu(); return; }
          deps.setMode('doorSettings');
          if (property === 'clearPin') { fields.set('clearPin', undefined, undefined, true, expectedRevision); return; }
          const requestId = `door-delete-${++deletionSequence}`;
          deletion = { id: requestId, selection: selected };
          deps.send({ type: 'door_action', action: 'remove', requestId, structureId: selected.wallId, doorId: selected.doorId, revision });
        } });
      return;
    }
    if (property === 'pin') { beginEdit('pin'); return; }
    const owner = selection;
    if (property === 'title' || property === 'unlockTimeoutSeconds') {
      const field = propertyMetadata(property);
      fieldEditor.open({ id: property, label: field.label, value: field.value ?? '', revision: expectedRevision,
        metadata: () => fields.field(property), active: () => selection === owner && !!door() && !!deps.getFields().length,
        submit: (value, revision) => {
          if (!door()) { menu(); return false; }
          fields.set(property, value, undefined, true, revision); return true;
        }, submitted: () => deps.setMode('doorSettings'), cancel: () => menu() });
      return;
    }
    fieldEditor.delegate<string>({ active: () => selection === owner && !!deps.getFields().length,
      open: (onSelect, onCancel) => {
        const request = { title: rows[navigation.index].name, options: options(property),
          selectedId: String(propertyMetadata(property).value ?? ''),
          propertyHelp: () => describePropertyHelp(propertyMetadata(property).label, propertyMetadata(property), true), onSelect, onCancel };
        deps.choose(request); return () => { deps.closeChoice?.(request); };
      }, select: value => {
        if (!door()) { menu(); return; }
        fieldEditor.submitChoice({ id: property, value, revision: expectedRevision, active: () => selection === owner,
          submit: () => { fields.set(property, value, undefined, true, expectedRevision); return true; } });
        deps.setMode('doorSettings');
      }, cancel: menu });
  }

  function handleEdit(code: string, key: string, ctrlKey = false) {
    if (!deps.getFields().length) { const back = selection?.back; close(); back?.(); deps.status('Door settings access changed.'); return; }
    if (!door()) { menu(); return; }
    if (editing && !fields.field('pin')?.pinPolicy) { menu(); deps.status('This property is no longer editable.'); return; }
    if (!editing) { fieldEditor.handle(code, key, ctrlKey); return; }
    if (code === 'Escape') {
      menu();
      return;
    }
    if (code === 'Enter') {
      const policy = propertyMetadata('pin').pinPolicy;
      if (!policy) return;
      if (!acceptsPinInput(text, policy) || text.length < policy.minLength || text.length > policy.maxLength) {
        deps.status(policy.invalidMessage); return;
      }
      if (editing === 'pin') { newPin = text; beginEdit('confirmPin'); return; }
      if (newPin !== text) { newPin = ''; beginEdit('pin'); deps.status(policy.mismatchMessage); return; }
      sendPin(text, pinRevision); return;
    }
    if (key.length === 1 && !/^\d$/.test(key)) return;
    if (replace && key.length === 1) { text = ''; cursor = 0; }
    replace = false;
    const result = applyTextInput(mapTextInputKey(code, key), text, cursor, propertyMetadata('pin').pinPolicy?.maxLength ?? 0);
    if (/^\d$/.test(key) && result.newString.length > text.length) beep();
    text = result.newString; cursor = result.newCursorPos;
  }

  return {
    open(wall: WallStructure, selected: WallDoor, back: () => void) {
      close();
      if (!deps.getFields().length) {
        deps.status('This grid needs an update to provide shared door settings.');
        return;
      }
      selection = { wallId: wall.id, doorId: selected.id, back };
      navigation.reset();
      fields.open('door', selected.id, wall.id, menu);
    },
    handleInput(mode: GameMode, code: string, key: string, ctrlKey = false) {
      if (mode === 'doorSettings') handleMenu(code, key);
      else handleEdit(code, key, ctrlKey);
    },
    result(reply: Extract<IncomingMessage, { type: 'door_action_result' }>) {
      if (!deletion || reply.requestId !== deletion.id) return false;
      const completed = deletion;
      deletion = null;
      if (selection !== completed.selection) return true;
      if (reply.ok) {
        const back = completed.selection.back;
        close();
        back();
      } else fields.refresh();
      deps.status(reply.message);
      deps.cue(reply.ok);
      return true;
    },
    handleAuthoringResult(reply: Extract<IncomingMessage, { type: 'builder_authoring_result' }>) {
      return fields.result(reply, (result) => {
        fieldEditor.accepted();
        if (!result.pinSetupRequired) return false;
        beginEdit('pin');
        return true;
      }, response => fieldEditor.reject(response.message, response.revision ?? undefined,
        fieldEditor.field ? fields.field(fieldEditor.field)?.value : undefined));
    },
    reconcileWorld: () => { if (!deletion) fields.refresh(); },
    getTextEntry(): MobileTextEntry | null {
      if (!editing) return fieldEditor.getTextEntry();
      return { label: editing === 'pin' ? propertyMetadata('pin').pinPolicy?.setupPrompt ?? '' : propertyMetadata('pin').pinPolicy?.confirmationPrompt ?? '',
        value: text, maxLength: propertyMetadata('pin').pinPolicy?.maxLength ?? 0,
        inputMode: 'numeric', secret: true, submitLabel: 'Save' };
    },
    setText(value: string, position: number) {
      if (editing === 'pin' || editing === 'confirmPin') {
        const policy = propertyMetadata('pin').pinPolicy;
        if (!policy || !acceptsPinInput(value, policy)) return;
        const added = Math.max(0, value.length - text.length);
        beep(added);
      }
      text = value;
      cursor = position;
      replace = false;
      if (!editing && fieldEditor.field) {
        deps.textState.nicknameInput = value;
        deps.textState.cursorPos = position;
        deps.setReplaceTextOnNextType(false);
      }
    },
    isSecretEdit: () => editing === 'pin' || editing === 'confirmPin',
    close,
  };
}
