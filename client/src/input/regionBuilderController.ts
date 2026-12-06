import { createMenuCursor } from './menuCursor';
import { parseFieldInput } from './fieldRegistry';
import { createAuthoringRequests } from './authoringRequests';
import { compareBuilderSortKeys } from './builderSort';
import { getEditSessionAction } from './editSession';
import { builderCategoryPresent, builderField, builderRows, builderListEntry } from './builderDefinitions';
import type { BuilderField } from '../state/builderCatalog';
import { applyNumericPropertyKey, describePropertyHelp, formatPropertyRow, formatPropertyValue, propertyOperation } from './propertyControls';
import type { NamedRegion } from '../state/gameState';
import type { RelativePropertyOperation } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';

type Action = 'name' | 'startX' | 'startY' | 'endX' | 'endY' | 'slideX' | 'slideY' | 'floorZ' | 'delete';


/** Build the existing accessible menu and text flows for named rectangles. */
export function createRegionBuilderController(deps: WorldBuilderDeps, onBack: () => void) {
  const navigation = createMenuCursor();
  let selectedId: string | null = null;
  const listNavigation = createMenuCursor();
  let regions: NamedRegion[] = [];
  let adding = false;
  let deleting = false;
  let editingRevision: string | undefined;
  let editing: Exclude<Action, 'delete'> = 'name';
  const regionRequests = createAuthoringRequests<Exclude<Action, 'delete'>>('region');
  type RegionWrite = Extract<Parameters<WorldBuilderDeps['send']>[0], { type: `region_${string}` }>;

  function sendRegion(packet: RegionWrite): void {
    const kind = packet.type === 'region_add' ? 'add' : packet.type === 'region_delete' ? 'delete' : 'update';
    const requestId = regionRequests.begin(kind, 'regionId' in packet ? packet.regionId : null);
    deps.send({ ...packet, requestId });
  }

  function definition(id: string): BuilderField {
    return actionRows().find((row) => row.id === id) ?? builderField(deps.state.builderCatalog, 'region', id)!;
  }

  function actionRows() {
    return (selectedId ? deps.state.regions.get(selectedId)?.editor?.fields ?? [] : builderRows(deps.state.builderCatalog, 'region', 'existing')) as (BuilderField & { id: Action })[];
  }

  function setField(field: Exclude<Action, 'delete'>, value: string | number | boolean | undefined, expectedRevision = selectedId ? deps.state.regions.get(selectedId)?.editor?.revision : undefined, operation?: RelativePropertyOperation): void {
    if (!selectedId || !expectedRevision || regionRequests.pending) return;
    const requestId = regionRequests.begin('update', selectedId, field);
    deps.send({ type: 'region_update', regionId: selectedId, requestId, field,
      ...(operation ? { operation } : { value }), expectedRevision });
  }

  function sendQueuedStep(): void {
    while (!regionRequests.pending && regionRequests.hasSteps) {
      const step = regionRequests.nextStep()!;
      const row = actionRows().find(row => row.id === step.property);
      if (!row) { regionRequests.discardProperty(step.property); continue; }
      const operation = propertyOperation(step.code, row);
      if (operation) { setField(step.property, undefined, undefined, operation); return; }
    }
  }

  function maxLength(): number {
    const row = definition(editing);
    return row.maxLength ?? Math.max(String(row.range?.min).length, String(row.range?.max).length);
  }

  function allowed(): boolean {
    if (builderCategoryPresent(deps.state.builderCatalog, 'region')) {
      if (!deps.state.serverCapabilities.includes('builder_action_ids')) {
        deps.updateStatus('Update this server to edit regions.');
        deps.state.mode = 'normal';
        deps.cancel();
        return false;
      }
      if (builderField(deps.state.builderCatalog, 'region', 'add') && builderRows(deps.state.builderCatalog, 'region', 'existing').length) return true;
      deps.state.mode = 'normal';
      deps.updateStatus('Region builder definitions are unavailable. Reconnect to update them.');
      deps.cancel();
      return false;
    }
    deps.state.mode = 'normal';
    deps.updateStatus('World Builder permission required.');
    deps.cancel();
    return false;
  }

  function current(): NamedRegion | null {
    const region = selectedId ? deps.state.regions.get(selectedId) : undefined;
    if (region) return region;
    openList(selectedId);
    deps.updateStatus('Region no longer exists.');
    deps.cancel();
    return null;
  }

  function actionEntries(_region: NamedRegion) {
    return actionRows().map((entry) => ({
      ...entry,
      label: entry.value !== undefined ? formatPropertyRow(entry.label, entry.displayValue ?? formatPropertyValue(entry.value, entry)) : entry.label,
    }));
  }

  function openActions(region: NamedRegion): void {
    regionRequests.reset();
    selectedId = region.id;
    refreshList(region.id);
    navigation.open(actionEntries(region));
    deps.state.mode = 'worldBuilderRegionActions';
    deps.announceMenuEntry(region.name, actionEntries(region)[0].label);
  }

  function refreshList(focusId = listNavigation.selectedId): void {
    regions = [...deps.state.regions.values()].sort((left, right) => compareBuilderSortKeys(left.sortKey ?? left.id, right.sortKey ?? right.id));
    listNavigation.reconcile(listEntries(), focusId);
  }

  function listEntries() {
    return [
      definition('add'),
      ...regions.map(builderListEntry),
    ];
  }

  function openList(focusId: string | null = null): void {
    regionRequests.reset();
    if (!allowed()) return;
    if (focusId === null) listNavigation.reset();
    refreshList(focusId ?? undefined);
    adding = false;
    deleting = false;
    selectedId = null;
    deps.setReplaceTextOnNextType(false);
    deps.state.mode = 'worldBuilderRegionList';
    deps.announceMenuEntry('Regions', listEntries()[listNavigation.index].label);
  }

  function reconcileWorld(): void {
    if (deps.state.mode === 'worldBuilderRegionList') refreshList();
    else if (deps.state.mode === 'worldBuilderRegionActions' || deps.state.mode === 'worldBuilderRegionEdit') {
      if (!deleting && !current()) return;
      refreshList(selectedId ?? undefined);
    }
  }

  function handleMenu<T extends { id: string; label: string }>(
    code: string, key: string, entries: readonly T[], select: (entry: T) => void, back: () => void,
    tooltip: (entry: T) => string | undefined,
  ): void {
    const control = navigation.handle(code, key, entries, {
      label: (entry) => entry.label, tooltip, updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') {
      return;
    } else if (control.type === 'select') select(entries[navigation.index]);
    else if (control.type === 'cancel') { back(); deps.cancel(); }
  }

  function handleList(code: string, key: string): void {
    if (!allowed()) return;
    refreshList();
    const entries = listEntries();
    const control = listNavigation.handle(code, key, entries, {
      label: (entry) => entry.label, tooltip: (entry) => entry.tooltip,
      updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') return;
    else if (control.type === 'cancel') {
      regionRequests.reset();
      adding = false;
      onBack();
      deps.cancel();
    } else if (control.type === 'select' && !adding) {
      const region = regions[listNavigation.index - 1];
      if (region) openActions(region);
      else {
        adding = true;
        sendRegion({ type: 'region_add' });
      }
    }
  }

  function handleActions(code: string, key: string): void {
    const editorSession = regionRequests.session;
    if (!allowed()) return;
    if (deleting) {
      if (code === 'Escape') { openList(selectedId); deps.cancel(); }
      return;
    }
    const region = current();
    if (!region) return;
    const entries = actionEntries(region);
    navigation.reconcile(entries);
    if (!entries.length) { openList(); return; }
    const action: Action = entries[navigation.index].id;
    const row = entries[navigation.index];
    const operation = propertyOperation(code, row);
    if (operation && action !== 'delete') {
      if (regionRequests.pending) regionRequests.queueStep(action, code);
      else setField(action, undefined, undefined, operation);
      return;
    }
    handleMenu(code, key, entries, (entry) => {
      if (regionRequests.pending) return;
      if (entry.id !== 'delete' && ['text', 'number'].includes(entry.valueType ?? '')) {
        editing = entry.id;
        editingRevision = region.editor?.revision;
        deps.state.nicknameInput = String(entry.value ?? '');
        deps.state.cursorPos = deps.state.nicknameInput.length;
        deps.setReplaceTextOnNextType(true);
        deps.state.mode = 'worldBuilderRegionEdit';
        deps.updateStatus(`Edit ${definition(entry.id).label.toLowerCase()}: ${deps.state.nicknameInput}`);
      } else if (entry.id === 'delete') {
        const expectedRevision = region.editor?.revision;
        if (!expectedRevision) return;
        deps.openConfirmation({
          prompt: definition('delete').confirmation ?? definition('delete').label,
          onConfirm: () => {
            if (editorSession !== regionRequests.session) return;
            if (!allowed() || !current()) return;
            deleting = true;
            deps.state.mode = 'worldBuilderRegionActions';
            sendRegion({ type: 'region_delete', regionId: region.id, expectedRevision });
          },
          onCancel: () => {
            if (editorSession !== regionRequests.session) return;
            const latest = current();
            if (latest) openActions(latest);
          },
        });
      }
    }, () => openList(selectedId), (entry) => {
      if (entry.id === 'delete') return entry.tooltip;
      return describePropertyHelp(definition(entry.id).label, definition(entry.id), true);
    });
  }

  function handleEdit(code: string, key: string, ctrlKey = false): void {
    if (!allowed()) return;
    const region = current();
    if (!region) return;
    if (!actionRows().some(row => row.id === editing)) {
      deps.setReplaceTextOnNextType(false); openActions(region); deps.updateStatus('This property is no longer editable.'); deps.cancel(); return;
    }
    if (definition(editing).valueType === 'number' && applyNumericPropertyKey(code, deps.state, definition(editing), {
      setReplaceTextOnNextType: deps.setReplaceTextOnNextType, updateStatus: deps.updateStatus,
      cue: (success) => success ? deps.blip() : deps.cancel(),
    }, definition(editing).value)) return;
    const action = getEditSessionAction(code);
    if (action === 'cancel') {
      deps.setReplaceTextOnNextType(false);
      openActions(region);
      deps.cancel();
    } else if (action === 'submit') {
      const raw = deps.state.nicknameInput.trim();
      const row = definition(editing);
      const parsed = parseFieldInput(row.label, raw, row);
      if (!parsed.ok) { deps.updateStatus(parsed.message); deps.cancel(); return; }
      setField(editing, parsed.value, editingRevision);
      deps.setReplaceTextOnNextType(false);
      deps.state.mode = 'worldBuilderRegionActions';
    } else deps.applyTextInputEdit(code, key, maxLength(), ctrlKey, true);
  }

  return {
    reset: regionRequests.reset,
    openList, reconcileWorld, handleList, handleActions, handleEdit,
    handleActionResult(message: { ok: boolean; action: string; message: string; regionId?: string; requestId?: string }) {
      const operation = regionRequests.takeResult(message.requestId);
      if (!operation) return;
      if (operation.objectId && operation.objectId !== selectedId) return;
      const inEditor = deps.state.mode === 'worldBuilderRegionActions' || deps.state.mode === 'worldBuilderRegionEdit';
      if (operation.kind === 'add' ? deps.state.mode !== 'worldBuilderRegionList' : !inEditor) return;
      const newer = regionRequests.operations.some((entry) => entry.objectId === operation.objectId
        && entry.property === operation.property && entry.sequence > operation.sequence);
      if (newer) return;
      const openAdded = message.action === 'add' && adding && deps.state.mode === 'worldBuilderRegionList';
      if (message.action === 'add') adding = false;
      const returnAfterDelete = message.action === 'delete' && deleting
        && deps.state.mode === 'worldBuilderRegionActions' && message.regionId === selectedId;
      if (message.action === 'delete') deleting = false;
      const selectedProperty = deps.state.mode === 'worldBuilderRegionEdit' ? editing : actionRows()[navigation.index]?.id;
      if (message.ok && operation.kind === 'update' && operation.property && selectedProperty !== operation.property) {
        deps.confirm();
        sendQueuedStep();
        return;
      }
      deps.updateStatus(message.message);
      if (!message.ok) { regionRequests.clearSteps(); deps.cancel(); return; }
      deps.confirm();
      if (openAdded && message.regionId) {
        const region = deps.state.regions.get(message.regionId);
        if (region) openActions(region);
      }
      if (returnAfterDelete) openList(selectedId);
      sendQueuedStep();
    },
  };
}
