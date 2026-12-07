import { ItemSelection } from './itemSelection';
import type { CoordinateEditorRequest } from '../input/coordinateEditor';
import { createFieldEditorSession } from '../input/fieldEditorSession';
import type { MobileTextEntry } from '../input/mobileController';
import type { EffectEditorLease } from '../input/effectEditor';
import type { ItemPropertyMetadata } from './itemRegistry';
import { type WorldItem } from '../state/gameState';
import type { OptionSelectorRequest } from '../input/optionSelector';
import type { SoundPickerRequest } from '../input/soundLibraryController';
import { announcePropertyAdjustment, announcePropertyValue, formatPropertyRow, getPropertyOptions, propertyOperation } from '../input/propertyControls';
import type { IncomingMessage } from '../network/protocol';

/** A property edit shared by the editor and contextual item shortcuts. */
export type ItemPropertyChange = {
  itemId: string;
  key: string;
  code?: string;
  value?: string | number | boolean;
  expectedVersion?: number;
  context?: {
    isCurrent: () => boolean;
    onAccepted: (item: WorldItem, value: string) => void;
    onRejected?: (message: string) => void;
  };
};

/**
 * Dependencies required to drive item property inspect/edit flows.
 */
type EditorDeps = {
  selection: ItemSelection;
  formatItemPropertyEcho?: (previous: WorldItem, item: WorldItem, field: string, value: string) => string;
  openCoordinates?: (request: CoordinateEditorRequest) => void;
  closeCoordinates?: (request: CoordinateEditorRequest) => void;
  isCoordinatesActive?: (request: CoordinateEditorRequest) => boolean;
  openEffects?: (id: string, back: () => void) => EffectEditorLease;
  state: {
    ui: Pick<InterfaceState, 'mode' | 'nicknameInput' | 'cursorPos'>;
    world: { items: ReadonlyMap<string, WorldItem> };
  };
  signalingSend: (message: unknown) => void;
  getItemPropertyValue: (item: WorldItem, key: string) => string;
  itemPropertyLabel: (key: string) => string;
  isItemPropertyEditable: (item: WorldItem, key: string) => boolean;
  getItemPropertyOptionValues: (itemType: WorldItem['type'], key: string) => string[] | undefined;
  openOptionSelector: (request: OptionSelectorRequest) => void;
  closeOptionSelector?: (request: OptionSelectorRequest) => boolean;
  isOptionSelectorActive?: (request: OptionSelectorRequest) => boolean;
  openSoundPicker?: (request: SoundPickerRequest) => boolean;
  closeSoundPicker?: (request: SoundPickerRequest) => boolean;
  isSoundPickerActive?: (request: SoundPickerRequest) => boolean;
  describeItemPropertyHelp: (item: WorldItem, key: string) => string;
  getItemPropertyMetadata: (itemType: WorldItem['type'], key: string) => ItemPropertyMetadata | undefined;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, allowReplaceOnNextType?: boolean) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
  onPreviewPropertyChange?: (item: WorldItem, key: string, value: unknown) => void;
  updateStatus: (message: string) => void;
  sfxUiBlip: () => void;
  sfxUiCancel: () => void;
};

/**
 * Creates item property mode handlers so main input dispatch can stay lean.
 */
export function createItemPropertyEditor(deps: EditorDeps): {
  handleItemPropertiesModeInput: (code: string, key: string) => void;
  handleItemPropertyEditModeInput: (code: string, key: string, ctrlKey: boolean) => void;
  reset: () => void;
  requestPropertyChange: (change: ItemPropertyChange) => void;
  handleActionResult: (message: Extract<IncomingMessage, { type: 'item_action_result' }>) => boolean;
  ownsCurrentScreen: () => boolean;
  reconcile: () => void;
  getTextEntry: () => MobileTextEntry | null;
  selectedPropertyKey: () => string | undefined;
  handleItemChange: (previous: WorldItem | undefined, item: WorldItem) => void;
} {
  const selection = deps.selection;
  type Change = ItemPropertyChange;
  type LocalChange = Change & { fieldGeneration?: number };
  const queued: LocalChange[] = [];
  let pending: (LocalChange & { requestId: string }) | null = null;
  let requestSequence = 0;
  let child: { field: string; active: () => boolean } | null = null;
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.sfxUiBlip() : deps.sfxUiCancel(), text: deps.applyTextInputEdit,
    setReplace: deps.setReplaceTextOnNextType, enter: () => {
      deps.state.ui.mode = 'itemPropertyEdit';
    } });

  function reset(): void { fieldEditor.reset(); child = null; selection.propertyNavigation.reset(); queued.length = 0; pending = null; }
  function rows() { return selection.itemPropertyKeys.map(id => ({ id })); }
  function reconcileSelection(): void { selection.propertyNavigation.reconcile(rows()); }
  function selectedPropertyKey(): string | undefined { reconcileSelection(); return selection.propertyNavigation.selectedId; }
  function ownsCurrentScreen(): boolean { return child?.active() || deps.state.ui.mode === 'itemProperties' || deps.state.ui.mode === 'itemPropertyEdit'; }
  function isEditing(itemId: string): boolean { return selection.selectedItemId === itemId && ownsCurrentScreen(); }
  function isCurrent(change: Change): boolean { return change.context ? change.context.isCurrent() : isEditing(change.itemId); }
  function metadata(item: WorldItem, key: string) {
    const projected = deps.getItemPropertyMetadata(item.type, key);
    return { ...projected, options: deps.getItemPropertyOptionValues(item.type, key) ?? projected?.options,
      ...(projected?.valueType === undefined || projected.valueType === 'text' ? { maxLength: projected?.maxLength ?? 500 } : {}) };
  }
  function returnToProperties(key?: string): void {
    child = null;
    const item = selection.selectedItemId ? deps.state.world.items.get(selection.selectedItemId) : undefined;
    if (!item) { reset(); selection.clearProperties(); deps.state.ui.mode = 'normal'; deps.updateStatus('Item no longer exists.'); return; }
    deps.state.ui.mode = 'itemProperties'; reconcileSelection();
    const selected = key ?? selectedPropertyKey();
    if (selected) deps.updateStatus(formatPropertyRow(deps.itemPropertyLabel(selected), deps.getItemPropertyValue(item, selected)));
  }
  function rejectChange(change: LocalChange, message: string, item?: WorldItem): void {
    if (change.context?.onRejected) { change.context.onRejected(message); deps.sfxUiCancel(); return; }
    const ownsField = change.fieldGeneration !== undefined && change.fieldGeneration === fieldEditor.generation;
    if (ownsField && item && deps.isItemPropertyEditable(item, change.key)
      && fieldEditor.reject(message, String(item.version), deps.getItemPropertyValue(item, change.key))) return;
    if (ownsField) { fieldEditor.reset(); deps.state.ui.mode = 'itemProperties'; }
    if (ownsField || change.fieldGeneration === undefined) { deps.updateStatus(message); deps.sfxUiCancel(); }
  }
  function sendNext(): void {
    if (pending) return;
    while (queued.length) {
      const change = queued.shift()!, item = deps.state.world.items.get(change.itemId);
      if (!isCurrent(change)) continue;
      if (!item) { rejectChange(change, 'Item no longer exists.'); continue; }
      if (!deps.isItemPropertyEditable(item, change.key)) {
        rejectChange(change, `${deps.itemPropertyLabel(change.key)} is not editable.`, item); continue;
      }
      const operation = change.code ? propertyOperation(change.code, metadata(item, change.key)) : 'set';
      if (!operation) continue;
      pending = { ...change, requestId: `item-property-${++requestSequence}` };
      deps.signalingSend({ type: 'item_update', itemId: item.id, requestId: pending.requestId,
        fieldEdit: { field: change.key, operation, ...(operation === 'set' ? { value: change.value, expectedVersion: change.expectedVersion ?? item.version } : {}) } });
      return;
    }
  }
  function enqueue(change: LocalChange): boolean {
    if (!isCurrent(change)) return false;
    const item = deps.state.world.items.get(change.itemId);
    if (!item || !deps.isItemPropertyEditable(item, change.key)) {
      rejectChange(change, item ? `${deps.itemPropertyLabel(change.key)} is not editable.` : 'Item no longer exists.', item); return false;
    }
    if (pending && !isCurrent(pending)) pending = null;
    queued.push(change); sendNext(); return true;
  }
  function handleActionResult(message: Extract<IncomingMessage, { type: 'item_action_result' }>): boolean {
    if (message.action !== 'update' || !message.requestId?.startsWith('item-property-')) return false;
    if (!pending || message.requestId !== pending.requestId) return true;
    const change = pending; pending = null;
    const item = deps.state.world.items.get(change.itemId);
    if (!isCurrent(change) || !item) { sendNext(); return true; }
    const ownsField = change.fieldGeneration !== undefined && change.fieldGeneration === fieldEditor.generation;
    if (!message.ok) {
      for (let index = queued.length - 1; index >= 0; index--) {
        const candidate = queued[index];
        if (candidate.itemId === change.itemId && candidate.key === change.key && (candidate.code || candidate.fieldGeneration === change.fieldGeneration)) queued.splice(index, 1);
      }
      rejectChange(change, message.message, item);
      sendNext(); return true;
    }
    const accepted = message.acceptedField?.id === change.key ? message.acceptedField : undefined;
    const value = accepted?.displayValue ?? deps.getItemPropertyValue(item, change.key);
    deps.onPreviewPropertyChange?.(item, change.key, accepted?.value ?? item.params[change.key] ?? value);
    if (change.context) { change.context.onAccepted(item, value); deps.sfxUiBlip(); }
    else if (deps.state.ui.mode === 'itemProperties' && selectedPropertyKey() === change.key) {
      if (ownsField) fieldEditor.confirm(value);
      else announcePropertyAdjustment({ updateStatus: deps.updateStatus, cue: ok => ok ? deps.sfxUiBlip() : deps.sfxUiCancel() }, value);
    } else if (ownsField) fieldEditor.accepted();
    sendNext(); return true;
  }
  function handleItemPropertiesModeInput(code: string, key: string): void {
    const itemId = selection.selectedItemId, item = itemId ? deps.state.world.items.get(itemId) : undefined;
    if (!itemId || !item) { reset(); selection.clearProperties(); deps.state.ui.mode = 'normal'; if (itemId) { deps.updateStatus('Item no longer exists.'); deps.sfxUiCancel(); } return; }
    const control = selection.propertyNavigation.handle(code, key, rows(), { label: row => formatPropertyRow(deps.itemPropertyLabel(row.id), deps.getItemPropertyValue(item, row.id)),
      searchLabel: row => row.id, tooltip: row => deps.describeItemPropertyHelp(item, row.id), updateStatus: deps.updateStatus, blip: deps.sfxUiBlip, helpBlip: deps.sfxUiBlip });
    if (control.type === 'move' || code === 'Space') return;
    const selectedKey = selectedPropertyKey();
    if (control.type === 'cancel') {
      reset(); selection.clearProperties(); deps.state.ui.mode = 'normal';
      deps.updateStatus('Closed item properties.'); deps.sfxUiCancel(); return;
    }
    if (!selectedKey) return;
    if (control.type !== 'select' && !['ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown'].includes(code)) return;
    if (!deps.isItemPropertyEditable(item, selectedKey)) { deps.updateStatus(`${deps.itemPropertyLabel(selectedKey)} is not editable.`); deps.sfxUiCancel(); return; }
    const field = metadata(item, selectedKey);
    if (control.type !== 'select' || field.valueType === 'boolean') { enqueue({ itemId, key: selectedKey, code: control.type === 'select' ? 'ArrowRight' : code }); return; }
    const expectedVersion = item.version;
    if (field.valueType === 'effects' && deps.openEffects) {
      fieldEditor.delegate<void>({ active: () => selection.selectedItemId === itemId,
        open: (_select, onCancel) => { const lease = deps.openEffects!(itemId, onCancel); child = { field: selectedKey, active: lease.isActive }; return lease; },
        select: () => {}, cancel: () => returnToProperties(selectedKey) }); return;
    }
    if (field.valueType === 'sound') {
      let opened = false;
      fieldEditor.delegate<string>({ active: () => selection.selectedItemId === itemId, open: (onSelect, onCancel) => {
        const request: SoundPickerRequest = { title: `Select ${deps.itemPropertyLabel(selectedKey)}`, purpose: field.soundPurpose ?? 'continuous',
          current: String(item.editorFields?.find(row => row.id === selectedKey)?.value ?? ''), allowNone: true, onSelect, onCancel };
        opened = deps.openSoundPicker?.(request) ?? false;
        if (opened) { child = { field: selectedKey, active: () => deps.isSoundPickerActive?.(request) ?? deps.state.ui.mode === 'soundLibrary' }; return () => { deps.closeSoundPicker?.(request); child = null; }; }
      }, select: value => { child = null; deps.state.ui.mode = 'itemProperties'; fieldEditor.submitChoice({ id: selectedKey, value, revision: String(expectedVersion), active: () => isEditing(itemId),
        submit: () => enqueue({ itemId, key: selectedKey, value, expectedVersion, fieldGeneration: fieldEditor.generation }) }); }, cancel: () => returnToProperties(selectedKey) });
      if (opened) return;
    }
    if (field.valueType === 'coordinates' && deps.openCoordinates) {
      let reviewedVersion = expectedVersion;
      fieldEditor.delegate<boolean>({ active: () => selection.selectedItemId === itemId, open: onClose => {
        const generation = fieldEditor.generation;
        const request: CoordinateEditorRequest = { title: deps.itemPropertyLabel(selectedKey), metadata: field,
          value: String(item.editorFields?.find(row => row.id === selectedKey)?.value ?? item.params[selectedKey] ?? ''),
          onSubmit: (value, complete) => enqueue({ itemId, key: selectedKey, value, expectedVersion: reviewedVersion, context: {
            isCurrent: () => fieldEditor.generation === generation && selection.selectedItemId === itemId && !!deps.isCoordinatesActive?.(request),
            onAccepted: (_item, accepted) => complete(true, accepted), onRejected: message => {
              const current = deps.state.world.items.get(itemId), changed = current && current.version !== reviewedVersion;
              const feedback = changed ? `${message} Current coordinates: ${deps.getItemPropertyValue(current, selectedKey)}. Your draft: ${value}.` : message;
              reviewedVersion = current?.version ?? reviewedVersion; complete(false, feedback);
            } } }), onClose };
        child = { field: selectedKey, active: () => deps.isCoordinatesActive?.(request) ?? false }; deps.openCoordinates!(request);
        return () => { deps.closeCoordinates?.(request); child = null; };
      }, select: saved => { child = null; deps.state.ui.mode = 'itemProperties'; if (!saved) returnToProperties(selectedKey); }, cancel: () => returnToProperties(selectedKey) }); return;
    }
    const options = getPropertyOptions(field);
    if (options.length) {
      fieldEditor.delegate<string>({ active: () => selection.selectedItemId === itemId, open: (onSelect, onCancel) => {
        const request: OptionSelectorRequest = { title: `Select ${deps.itemPropertyLabel(selectedKey)}`, options, selectedId: String(item.editorFields?.find(row => row.id === selectedKey)?.value ?? ''),
          propertyHelp: () => deps.describeItemPropertyHelp(item, selectedKey), onSelect, onCancel };
        child = { field: selectedKey, active: () => deps.isOptionSelectorActive?.(request) ?? deps.state.ui.mode === 'optionSelect' }; deps.openOptionSelector(request);
        return () => { deps.closeOptionSelector?.(request); child = null; };
      }, select: value => { child = null; deps.state.ui.mode = 'itemProperties';
        fieldEditor.submitChoice({ id: selectedKey, value, revision: String(expectedVersion), active: () => isEditing(itemId),
          submit: () => enqueue({ itemId, key: selectedKey, value, expectedVersion, fieldGeneration: fieldEditor.generation }) });
      }, cancel: () => returnToProperties(selectedKey) }); return;
    }
    fieldEditor.open({ id: selectedKey, label: deps.itemPropertyLabel(selectedKey), value: item.editorFields?.find(row => row.id === selectedKey)?.value ?? item.params[selectedKey] as string | number | boolean ?? '',
      revision: String(expectedVersion), numericEntry: 'stepped', metadata: () => {
        const current = deps.state.world.items.get(itemId); if (!current || !deps.isItemPropertyEditable(current, selectedKey)) return undefined;
        const meta = metadata(current, selectedKey); return meta.valueType === 'sound' ? { ...meta, valueType: 'text' } : meta;
      }, active: () => isEditing(itemId), onAdjust: value => { const current = deps.state.world.items.get(itemId); if (current) deps.onPreviewPropertyChange?.(current, selectedKey, value); },
      submit: (value, revision) => {
        const version = Number(revision); if (!Number.isSafeInteger(version) || version < 0) { deps.updateStatus('Refresh this item before editing.'); deps.sfxUiCancel(); return false; }
        return enqueue({ itemId, key: selectedKey, value, expectedVersion: version, fieldGeneration: fieldEditor.generation });
      }, submitted: () => { deps.state.ui.mode = 'itemProperties'; },
      cancel: () => { deps.state.ui.mode = 'itemProperties'; deps.updateStatus('Cancelled.'); } });
    deps.sfxUiBlip();
  }
  function reconcile(): void {
    if (!ownsCurrentScreen()) return;
    const itemId = selection.selectedItemId;
    if (itemId && !deps.state.world.items.has(itemId)) {
      reset(); selection.clearProperties(); deps.state.ui.mode = 'normal'; deps.updateStatus('Item no longer exists.'); deps.sfxUiCancel();
    } else {
      reconcileSelection();
      const item = itemId ? deps.state.world.items.get(itemId) : undefined;
      if (child && item && !deps.isItemPropertyEditable(item, child.field)) {
        const label = deps.itemPropertyLabel(child.field); fieldEditor.reset(); child = null; returnToProperties();
        deps.updateStatus(`${label} is not editable.`); deps.sfxUiCancel();
      } else if (deps.state.ui.mode === 'itemPropertyEdit') fieldEditor.reconcile();
    }
  }
  function handleItemPropertyEditModeInput(code: string, key: string, ctrlKey: boolean): void { reconcile(); if (deps.state.ui.mode === 'itemPropertyEdit') fieldEditor.handle(code, key, ctrlKey); }
  function handleItemChange(previous: WorldItem | undefined, item: WorldItem): void {
    if (!previous || deps.state.ui.mode !== 'itemProperties' || selection.selectedItemId !== item.id || pending?.itemId === item.id) return;
    const key = selectedPropertyKey();
    if (!key) return;
    const value = deps.getItemPropertyValue(item, key);
    if (value === deps.getItemPropertyValue(previous, key)) return;
    announcePropertyValue(deps.updateStatus, deps.formatItemPropertyEcho?.(previous, item, key, value) ?? value);
  }
  return { handleItemPropertiesModeInput, handleItemPropertyEditModeInput, reset, requestPropertyChange: enqueue,
    handleActionResult, ownsCurrentScreen, reconcile, handleItemChange,
    getTextEntry: () => deps.state.ui.mode === 'itemPropertyEdit' ? fieldEditor.getTextEntry() : null, selectedPropertyKey };
}
import type { InterfaceState } from '../state/interfaceState';
