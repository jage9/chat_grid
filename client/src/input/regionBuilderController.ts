import { createMenuCursor } from './menuCursor';
import { dispatchBuilderAction } from './builderAction';
import { createFieldEditorSession } from './fieldEditorSession';
import type { EffectEditorLease } from './effectEditor';
import { createAuthoringRequests } from './authoringRequests';
import { compareBuilderEntities } from './builderSort';
import { builderCategoryPresent, builderField, builderRows, builderListEntry } from './builderDefinitions';
import type { BuilderField } from '../state/builderCatalog';
import { describePropertyHelp, formatPropertyRow, formatPropertyValue, propertyOperation } from './propertyControls';
import type { NamedRegion } from '../state/gameState';
import type { RelativePropertyOperation } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';

type Action = 'name' | 'startX' | 'startY' | 'startZ' | 'endX' | 'endY' | 'endZ' | 'slideX' | 'slideY' | 'slideZ' | 'environmentPriority' | 'effects' | 'delete';


/** Build the accessible menu and text flows for named volumes. */
export function createRegionBuilderController(deps: WorldBuilderDeps, onBack: () => void) {
  const navigation = createMenuCursor();
  let selectedId: string | null = null;
  const listNavigation = createMenuCursor();
  let regions: NamedRegion[] = [];
  let adding = false;
  let deleting = false;
  let effectsChild: { field: Action; lease: EffectEditorLease } | undefined;
  const regionRequests = createAuthoringRequests<Exclude<Action, 'delete'>>('region');
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.confirm() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = 'worldBuilderRegionEdit'; } });
  type RegionWrite = Extract<Parameters<WorldBuilderDeps['send']>[0], { type: `region_${string}` }>;

  function sendRegion(packet: RegionWrite): void {
    const kind = packet.type === 'region_add' ? 'add' : packet.type === 'region_delete' ? 'delete' : 'update';
    const requestId = regionRequests.begin(kind, 'regionId' in packet ? packet.regionId : null);
    deps.send({ ...packet, requestId });
  }

  function definition(id: string): BuilderField {
    return actionRows().find((row) => row.id === id) ?? builderField(deps.state.session.builderCatalog, 'region', id)!;
  }

  function actionRows() {
    return (selectedId ? deps.state.world.regions.get(selectedId)?.editor?.fields ?? [] : builderRows(deps.state.session.builderCatalog, 'region', 'existing')) as (BuilderField & { id: Action })[];
  }

  function setField(field: Exclude<Action, 'delete'>, value: string | number | boolean | undefined, expectedRevision = selectedId ? deps.state.world.regions.get(selectedId)?.editor?.revision : undefined, operation?: RelativePropertyOperation): boolean {
    if (!selectedId || !expectedRevision || regionRequests.pending) return false;
    const requestId = regionRequests.begin('update', selectedId, field);
    deps.send({ type: 'region_update', regionId: selectedId, requestId, field,
      ...(operation ? { operation } : { value }), expectedRevision });
    return true;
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

  function allowed(): boolean {
    if (builderCategoryPresent(deps.state.session.builderCatalog, 'region')) {
      if (!deps.state.session.serverCapabilities.includes('builder_action_ids')) {
        fieldEditor.reset();
        deps.updateStatus('Update this server to edit regions.');
        deps.state.ui.mode = 'normal';
        deps.cancel();
        return false;
      }
      if (builderField(deps.state.session.builderCatalog, 'region', 'add') && builderRows(deps.state.session.builderCatalog, 'region', 'existing').length) return true;
      fieldEditor.reset();
      deps.state.ui.mode = 'normal';
      deps.updateStatus('Region builder definitions are unavailable. Reconnect to update them.');
      deps.cancel();
      return false;
    }
    deps.state.ui.mode = 'normal';
    fieldEditor.reset();
    deps.updateStatus('World Builder permission required.');
    deps.cancel();
    return false;
  }

  function current(): NamedRegion | null {
    const region = selectedId ? deps.state.world.regions.get(selectedId) : undefined;
    if (region) return region;
    openList(selectedId);
    deps.updateStatus('Region no longer exists.');
    deps.cancel();
    return null;
  }

  function actionEntries(region: NamedRegion) {
    return actionRows().map((entry) => ({
      ...entry,
      label: entry.valueType === 'effects' ? formatPropertyRow(entry.label, entry.displayValue ?? `${region.effects?.length ?? 0} effects`)
        : entry.value !== undefined ? formatPropertyRow(entry.label, entry.displayValue ?? formatPropertyValue(entry.value, entry)) : entry.label,
    }));
  }

  function openActions(region: NamedRegion, selectedField?: string): void {
    regionRequests.reset();
    fieldEditor.reset();
    selectedId = region.id;
    refreshList(region.id);
    const rows = actionEntries(region);
    navigation.open(rows, selectedField);
    deps.state.ui.mode = 'worldBuilderRegionActions';
    deps.announceMenuEntry(region.name, rows[navigation.index]?.label ?? 'No properties available.');
  }

  function refreshList(focusId = listNavigation.selectedId): void {
    regions = [...deps.state.world.regions.values()].sort((left, right) => compareBuilderEntities(left, right));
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
    fieldEditor.reset();
    if (!allowed()) return;
    if (focusId === null) listNavigation.reset();
    refreshList(focusId ?? undefined);
    adding = false;
    deleting = false;
    selectedId = null;
    deps.setReplaceTextOnNextType(false);
    deps.state.ui.mode = 'worldBuilderRegionList';
    deps.announceMenuEntry('Regions', listEntries()[listNavigation.index].label);
  }

  function reconcileWorld(): void {
    const effects = effectsChild;
    if (effects?.lease.isActive()) {
      if (!allowed()) return;
      const region = current();
      if (region && !actionRows().some(row => row.id === effects.field && row.valueType === 'effects')) {
        openActions(region, effects.field);
        deps.updateStatus('This property is no longer editable.');
        deps.cancel();
      }
      return;
    }
    if (deps.state.ui.mode === 'worldBuilderRegionList') refreshList();
    else if (deps.state.ui.mode === 'worldBuilderRegionActions' || deps.state.ui.mode === 'worldBuilderRegionEdit') {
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
      const selected = entries[listNavigation.index] as BuilderField | undefined;
      let workflow = '';
      if (selected?.executor) dispatchBuilderAction(selected.executor, '', deps, {
        'builder.add': () => { workflow = 'add'; },
      });
      if (selected?.id === 'add' && workflow !== 'add') {
        if (!selected.executor) dispatchBuilderAction(undefined, '', deps, {});
        return;
      }
      const region = workflow === 'add' ? undefined : regions[listNavigation.index - 1];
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
      let workflow = '';
      if (entry.executor) {
        dispatchBuilderAction(entry.executor, region.id, deps, {
          'builder.effects': () => { workflow = 'effects'; },
          'builder.delete': () => { workflow = 'delete'; },
        });
        if (!workflow) return;
      } else if (entry.context === 'existing' && (!entry.valueType || entry.valueType === 'action')) {
        dispatchBuilderAction(undefined, region.id, deps, {});
        return;
      }
      if (workflow === 'effects' || entry.valueType === 'effects') {
        const openEffects = deps.openEnvironmentEffects;
        if (openEffects) {
          fieldEditor.delegate<void>({
            active: () => selectedId === region.id,
            open: (_select, onCancel) => {
              const lease = openEffects('region', region.id, onCancel);
              effectsChild = { field: entry.id, lease };
              return () => {
                if (effectsChild?.lease === lease) effectsChild = undefined;
                lease();
              };
            },
            select: () => {},
            cancel: () => {
              if (!allowed()) return;
              const latest = current();
              if (latest) openActions(latest, entry.id);
            },
          });
        }
      } else if (entry.id !== 'delete' && ['text', 'number'].includes(entry.valueType ?? '')) {
        const property = entry.id;
        fieldEditor.open({ id: property, label: definition(property).label, value: entry.value ?? '',
          revision: region.editor?.revision, metadata: () => actionRows().find(row => row.id === property),
          active: () => allowed() && !!selectedId && deps.state.world.regions.has(selectedId),
          submit: (value, revision) => setField(property, value, revision),
          submitted: () => { deps.state.ui.mode = 'worldBuilderRegionActions'; },
          cancel: () => { deps.state.ui.mode = 'worldBuilderRegionActions'; navigation.reconcile(actionEntries(region)); deps.updateStatus(actionEntries(region)[navigation.index]?.label ?? 'No properties available.'); },
        });
      } else if (workflow === 'delete') {
        const expectedRevision = region.editor?.revision;
        if (!expectedRevision) return;
        deps.openConfirmation({
          prompt: definition('delete').confirmation ?? definition('delete').label,
          onConfirm: () => {
            if (editorSession !== regionRequests.session) return;
            if (!allowed() || !current()) return;
            deleting = true;
            deps.state.ui.mode = 'worldBuilderRegionActions';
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
    if (!current()) return;
    fieldEditor.handle(code, key, ctrlKey);
  }

  return {
    getTextEntry: () => fieldEditor.getTextEntry(),
    getEditingMaxLength: () => fieldEditor.maxLength(),
    reset: () => { regionRequests.reset(); fieldEditor.reset(); },
    openList, reconcileWorld, handleList, handleActions, handleEdit,
    handleActionResult(message: { ok: boolean; action: string; message: string; regionId?: string; requestId?: string }) {
      const operation = regionRequests.takeResult(message.requestId);
      if (!operation) return;
      if (operation.objectId && operation.objectId !== selectedId) return;
      const inEditor = deps.state.ui.mode === 'worldBuilderRegionActions' || deps.state.ui.mode === 'worldBuilderRegionEdit';
      if (operation.kind === 'add' ? deps.state.ui.mode !== 'worldBuilderRegionList' : !inEditor) return;
      const newer = regionRequests.operations.some((entry) => entry.objectId === operation.objectId
        && entry.property === operation.property && entry.sequence > operation.sequence);
      if (newer) return;
      const openAdded = message.action === 'add' && adding && deps.state.ui.mode === 'worldBuilderRegionList';
      if (message.action === 'add') adding = false;
      const returnAfterDelete = message.action === 'delete' && deleting
        && deps.state.ui.mode === 'worldBuilderRegionActions' && message.regionId === selectedId;
      if (message.action === 'delete') deleting = false;
      navigation.reconcile(actionRows());
      const selectedProperty = deps.state.ui.mode === 'worldBuilderRegionEdit' ? fieldEditor.field : actionRows()[navigation.index]?.id;
      if (message.ok && operation.kind === 'update' && operation.property && selectedProperty !== operation.property) {
        fieldEditor.accepted();
        deps.confirm();
        sendQueuedStep();
        return;
      }
      if (!message.ok) {
        regionRequests.clearSteps();
        if (!fieldEditor.reject(message.message, selectedId ? deps.state.world.regions.get(selectedId)?.editor?.revision : undefined,
          fieldEditor.field ? definition(fieldEditor.field)?.value : undefined)) { deps.updateStatus(message.message); deps.cancel(); }
        return;
      }
      fieldEditor.confirm(message.message);
      if (openAdded && message.regionId) {
        const region = deps.state.world.regions.get(message.regionId);
        if (region) openActions(region);
      }
      if (returnAfterDelete) openList(selectedId);
      sendQueuedStep();
    },
  };
}
