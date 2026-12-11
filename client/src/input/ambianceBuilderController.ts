import { fieldRegistry } from './fieldRegistry';
import { createFieldEditorSession } from './fieldEditorSession';
import type { OutgoingMessage } from '../network/protocol';
import { createAuthoringRequests } from './authoringRequests';
import { createBuilderFieldSession } from './builderFieldSession';
import { compareBuilderEntities } from './builderSort';
import { createMenuCursor } from './menuCursor';
import { dispatchBuilderAction } from './builderAction';
import { builderCategoryPresent, builderField, builderListEntry } from './builderDefinitions';
import type { BuilderField } from '../state/builderCatalog';
import {
  announcePropertyValue,
  describePropertyHelp,
  formatPropertyRow,
  getPropertyOptions,
  type PropertyControlMetadata,
} from './propertyControls';
import type { AmbianceRegion, AmbianceType } from '../state/gameState';
import type { WorldBuilderDeps } from './worldBuilderController';

type MenuEntry<T extends string = string> = { id: T; label: string; tooltip?: string; context?: BuilderField['context']; valueType?: string; executor?: BuilderField['executor'] };
type AmbianceProperty = 'name' | 'volume' | 'fadeDistance';
type AmbianceUpdateProperty = AmbianceProperty | 'soundId';
type AmbianceEdgeAction = 'startX' | 'startY' | 'startZ' | 'endX' | 'endY' | 'endZ';
type AmbianceSlideAction = 'slideX' | 'slideY' | 'slideZ';
type AmbianceAction =
  | 'effects'
  | 'type'
  | AmbianceProperty
  | AmbianceEdgeAction
  | AmbianceSlideAction
  | 'delete';

function isAmbianceEdgeAction(action: AmbianceAction | undefined): action is AmbianceEdgeAction {
  return action === 'startX' || action === 'startY' || action === 'startZ' || action === 'endX' || action === 'endY' || action === 'endZ';
}

function isAmbianceSlideAction(action: AmbianceAction | undefined): action is AmbianceSlideAction {
  return action === 'slideX' || action === 'slideY' || action === 'slideZ';
}

/** Create the accessible World Builder controller for server-owned ambiance regions. */
export function createAmbianceBuilderController(deps: WorldBuilderDeps & { onBackToRoot?: () => void }) {
  function definition(id: string): BuilderField { return fields.field(id) ?? builderField(deps.state.session.builderCatalog, 'ambiance', id)!; }
  function actionRows(): (BuilderField & { id: AmbianceAction })[] {
    return fields.fields() as (BuilderField & { id: AmbianceAction })[];
  }
  function propertyMetadata(property: AmbianceProperty): PropertyControlMetadata { return definition(property); }
  function typeMetadata(): PropertyControlMetadata { return definition('type'); }

  let ambiances: AmbianceRegion[] = [];
  const listNavigation = createMenuCursor();
  let selectedAmbianceId: string | null = null;
  const navigation = createMenuCursor();
  let adding = false;
  let deleting = false;
  const ambianceRequests = createAuthoringRequests<AmbianceAction | 'soundId'>('ambiance', { concurrent: true });
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.blip() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = 'worldBuilderAmbianceEdit'; } });
  const editingProperty = () => fieldEditor.field as AmbianceProperty | undefined;


  function sendAmbiance(packet: Extract<OutgoingMessage, { type: 'ambiance_add' | 'ambiance_delete' }>): void {
    const kind = packet.type === 'ambiance_add' ? 'add' : 'delete';
    const requestId = ambianceRequests.begin(kind, 'ambianceId' in packet ? packet.ambianceId : null);
    deps.send({ ...packet, requestId });
  }

  const fields = createBuilderFieldSession({ send: deps.send, status: deps.updateStatus, cue: (ok) => ok ? deps.confirm() : deps.cancel() });
  function selectedAmbiance(): AmbianceRegion | null {
    if (!selectedAmbianceId || !deps.state.world.ambiances.has(selectedAmbianceId)) return null;
    return fields.entity() as AmbianceRegion | null;
  }

  function refreshList(focusId = listNavigation.selectedId): void {
    ambiances = [...deps.state.world.ambiances.values()].sort((left, right) => compareBuilderEntities(left, right));
    listNavigation.reconcile(listEntries(), focusId);
  }

  function listEntries() {
    return [
      definition('add'),
      ...ambiances.map(builderListEntry),
    ];
  }

  function actionEntries(_ambiance: AmbianceRegion | null): MenuEntry<AmbianceAction>[] {
    return actionRows().map((entry) => {
      const projected = fields.field(entry.id)!;
      return projected.value === undefined ? entry : { ...entry, label: formatPropertyRow(entry.label, fields.display(projected)) };
    });
  }

  function announceCurrentAction(): void {
    const ambiance = selectedAmbiance();
    if (!ambiance) return;
    const entries = actionEntries(ambiance); navigation.reconcile(entries);
    deps.announceMenuEntry(ambiance.name, entries[navigation.index]?.label ?? entries[0].label);
  }

  function returnToRoot(): void {
    fields.reset();
    ambianceRequests.reset();
    adding = false;
    selectedAmbianceId = null;
    fieldEditor.reset();
    navigation.reset();
    if (deps.onBackToRoot) deps.onBackToRoot();
    else deps.state.ui.mode = 'worldBuilder';
  }

  function handleStaleSelection(): void {
    openList(selectedAmbianceId);
    deps.updateStatus('Ambiance no longer exists.');
    deps.cancel();
  }

  function openActions(ambiance: AmbianceRegion): void {
    ambianceRequests.reset();
    selectedAmbianceId = ambiance.id;
    refreshList(ambiance.id);
    fieldEditor.reset();
    navigation.reset();
    fields.open('ambiance', ambiance.id, undefined, () => {
      deps.state.ui.mode = 'worldBuilderAmbianceActions';
      deps.announceMenuEntry(ambiance.name, actionEntries(selectedAmbiance())[0].label);
    });
  }

  function hasPermission(): boolean {
    if (builderCategoryPresent(deps.state.session.builderCatalog, 'ambiance')) {
      if (!deps.state.session.serverCapabilities.includes('builder_action_ids')) {
        deps.updateStatus('Update this server to edit ambiances.');
        deps.state.ui.mode = 'normal';
        deps.cancel();
        return false;
      }
      if (builderField(deps.state.session.builderCatalog, 'ambiance', 'add')) return true;
      deps.updateStatus('Ambiance builder definitions are unavailable. Reconnect to update them.');
      deps.state.ui.mode = 'normal';
      deps.cancel();
      return false;
    }
    deps.updateStatus('World Builder permission required.');
    deps.state.ui.mode = 'normal';
    deps.cancel();
    return false;
  }

  function openList(focusId: string | null = null): void {
    fields.reset();
    ambianceRequests.reset();
    if (!hasPermission()) return;
    if (focusId === null) listNavigation.reset();
    refreshList(focusId ?? undefined);
    adding = false;
    deleting = false;
    selectedAmbianceId = null;
    fieldEditor.reset();
    deps.setReplaceTextOnNextType(false);
    deps.state.ui.mode = 'worldBuilderAmbianceList';
    deps.announceMenuEntry('Ambiances', listEntries()[listNavigation.index].label);
  }

  function reconcileWorld(): void {
    if (deps.state.ui.mode === 'worldBuilderAmbianceList') refreshList();
    else if (deps.state.ui.mode === 'worldBuilderAmbianceActions' || deps.state.ui.mode === 'worldBuilderAmbianceEdit') {
      if (selectedAmbianceId && !deps.state.world.ambiances.has(selectedAmbianceId) && !deleting) handleStaleSelection();
      else { refreshList(selectedAmbianceId ?? undefined); fields.refresh(); }
    }
  }

  function handleList<T extends string>(
    code: string,
    key: string,
    entries: readonly MenuEntry<T>[],
    onSelect: (entry: T) => void,
    onCancel: () => void,
    tooltip: (entry: MenuEntry<T>) => string | undefined = (entry) => entry.tooltip,
  ): void {
    if (entries.length === 0) {
      onCancel();
      deps.cancel();
      return;
    }
    const control = navigation.handle(code, key, entries, {
      label: (entry) => entry.label, tooltip, updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') {
      return;
    } else if (control.type === 'select') {
      onSelect(entries[navigation.index].id);
    } else if (control.type === 'cancel') {
      onCancel();
      deps.cancel();
    }
  }

  function sendUpdate(
    ambianceId: string,
    property: AmbianceUpdateProperty,
    value: string | number,
    expectedRevision = fields.revision(),
  ): boolean {
    const latest = deps.state.world.ambiances.get(ambianceId);
    if (!latest) {
      handleStaleSelection();
      return false;
    }
    fields.set(property === 'soundId' ? 'type' : property, value, undefined, true, expectedRevision);
    return true;
  }

  function handleListInput(code: string, key: string): void {
    if (!hasPermission()) return;
    refreshList();
    const entries = listEntries();
    const control = listNavigation.handle(code, key, entries, {
      label: (entry) => entry.label, tooltip: (entry) => entry.tooltip,
      updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') return;
    else if (control.type === 'cancel') { returnToRoot(); deps.cancel(); }
    else if (control.type === 'select' && !adding) {
      const selected = entries[listNavigation.index] as BuilderField | undefined;
      let workflow = '';
      if (selected?.executor) dispatchBuilderAction(selected.executor, '', deps, {
        'builder.add': () => { workflow = 'add'; },
      });
      if (selected?.id === 'add' && workflow !== 'add') {
        if (!selected.executor) dispatchBuilderAction(undefined, '', deps, {});
        return;
      }
      const ambiance = workflow === 'add' ? undefined : ambiances[listNavigation.index - 1];
      if (ambiance) openActions(ambiance);
      else {
        adding = true;
        sendAmbiance({ type: 'ambiance_add' });
      }
    }
  }

  function handleActions(code: string, key: string): void {
    const expectedRevision = fields.revision();
    if (!hasPermission()) return;
    const editorSession = ambianceRequests.session;
    if (deleting) {
      if (code === 'Escape') { openList(selectedAmbianceId); deps.cancel(); }
      return;
    }
    const ambiance = selectedAmbiance();
    if (!ambiance) {
      handleStaleSelection();
      return;
    }
    const entries = actionEntries(ambiance); navigation.reconcile(entries);
    const currentAction = entries[navigation.index]?.id;

    const soundLibraryAvailable = deps.state.session.serverCapabilities.includes('sound_library');
    if (currentAction && (currentAction !== 'type' || !soundLibraryAvailable) && fields.adjust(currentAction, code)) return;
    handleList(code, key, entries, (action) => {
      const current = selectedAmbiance();
      if (!current) {
        handleStaleSelection();
        return;
      }
      let workflow = '';
      const selectedAction = entries.find((entry) => entry.id === action);
      if (selectedAction?.executor) {
        dispatchBuilderAction(selectedAction.executor, current.id, deps, {
          'builder.effects': () => { workflow = 'effects'; },
          'builder.delete': () => { workflow = 'delete'; },
        });
        if (!workflow) return;
      } else if (selectedAction?.context === 'existing' && (!selectedAction.valueType || selectedAction.valueType === 'action')) {
        dispatchBuilderAction(undefined, current.id, deps, {});
        return;
      }
      if (workflow === 'effects') {
        fieldEditor.delegate<void>({ active: () => hasPermission(),
          open: (_select, onCancel) => deps.openEffects?.(current.id, onCancel), select: () => {},
          cancel: () => { if (!selectedAmbiance()) { handleStaleSelection(); return; } deps.state.ui.mode = 'worldBuilderAmbianceActions'; fields.refresh(); announceCurrentAction(); } });
        return;
      }
      if (action === 'type') {
        fieldEditor.delegate<string>({ active: () => hasPermission(),
          open: (onSelect, onCancel) => {
            const soundRequest = { title: 'Select ambiance sound', purpose: 'ambiance' as const,
              current: current.soundId, onSelect, onCancel };
            if (deps.openSoundPicker?.(soundRequest)) return () => { deps.closeSoundPicker?.(soundRequest); };
            if (getPropertyOptions(typeMetadata()).length === 0) {
              deps.updateStatus('No ambiance types are configured.'); deps.cancel(); return;
            }
            const request = { title: 'Ambiance type', options: getPropertyOptions(typeMetadata()), selectedId: current.soundId,
              propertyHelp: () => describePropertyHelp(definition('type').label, typeMetadata(), true), onSelect, onCancel };
            deps.openOptionSelector(request);
            return () => { deps.closeOptionSelector?.(request); };
          },
          select: value => {
            if (fieldEditor.submitChoice({ id: 'type', active: () => hasPermission(),
              submit: () => sendUpdate(current.id, 'soundId', value, expectedRevision) })) deps.state.ui.mode = 'worldBuilderAmbianceActions';
          },
          cancel: () => { if (!selectedAmbiance()) { handleStaleSelection(); return; } deps.state.ui.mode = 'worldBuilderAmbianceActions'; announceCurrentAction(); },
        });
        return;
      }
      const projected = fields.field(action);
      if (projected?.valueType && ['text', 'number', 'protected'].includes(fieldRegistry.resolve(projected).editor)) {
        fieldEditor.open({ id: action, label: definition(action).label, value: definition(action).value ?? '',
          revision: fields.revision(), metadata: () => fields.field(action),
          active: () => hasPermission() && !!selectedAmbiance(),
          submit: (value, revision) => {
            if (!deps.state.world.ambiances.has(current.id)) { handleStaleSelection(); return false; }
            fields.set(action, value, undefined, true, revision); return true;
          },
          submitted: () => { deps.state.ui.mode = 'worldBuilderAmbianceActions'; },
          cancel: () => { if (!selectedAmbiance()) { handleStaleSelection(); return; } deps.state.ui.mode = 'worldBuilderAmbianceActions'; announceCurrentAction(); },
        });
        return;
      }
      if (workflow === 'delete') {
        const expectedRevision = fields.revision();
        if (!expectedRevision) return;
        deps.openConfirmation({
          prompt: definition('delete').confirmation ?? definition('delete').label,
          onConfirm: () => {
            if (editorSession !== ambianceRequests.session) return;
            if (!hasPermission()) return;
            if (!selectedAmbiance()) {
              handleStaleSelection();
              return;
            }
            deleting = true;
            deps.state.ui.mode = 'worldBuilderAmbianceActions';
            sendAmbiance({ type: 'ambiance_delete', ambianceId: current.id, expectedRevision });
          },
          onCancel: () => {
            if (editorSession !== ambianceRequests.session) return;
            if (!selectedAmbiance()) {
              handleStaleSelection();
              return;
            }
            deps.state.ui.mode = 'worldBuilderAmbianceActions';
            announceCurrentAction();
          },
        });
        return;
      }
      deps.updateStatus(entries[navigation.index].tooltip ?? 'No tooltip available.');
    }, () => openList(selectedAmbianceId), (entry) => {
      if (entry.id === 'type') return describePropertyHelp(definition('type').label, typeMetadata(), true);
      if (isAmbianceEdgeAction(entry.id)) return describePropertyHelp(entry.label, definition(entry.id), true);
      if (isAmbianceSlideAction(entry.id)) return describePropertyHelp(entry.label, definition(entry.id), true);
      if (entry.id === 'name' || entry.id === 'volume' || entry.id === 'fadeDistance')
        return describePropertyHelp(editingPropertyLabel(entry.id), propertyMetadata(entry.id), true);
      return entry.tooltip;
    });
  }

  function editingPropertyLabel(property: AmbianceProperty | null): string {
    return definition(property ?? 'name').label;
  }

  function handleEdit(code: string, key: string, ctrlKey = false): void {
    if (!selectedAmbiance() || !fieldEditor.field) { handleStaleSelection(); return; }
    fieldEditor.handle(code, key, ctrlKey);
  }

  function handleActionResult(message: {
    ok: boolean;
    action: 'add' | 'resize' | 'slide' | 'update' | 'delete';
    message: string;
    ambianceId?: string | null;
    requestId?: string;
  }): void {
    const operation = ambianceRequests.takeResult(message.requestId);
    if (!operation) return;
    if (operation.objectId && operation.objectId !== selectedAmbianceId) return;
    const inEditor = deps.state.ui.mode === 'worldBuilderAmbianceActions' || deps.state.ui.mode === 'worldBuilderAmbianceEdit';
    if (operation.kind === 'add' ? deps.state.ui.mode !== 'worldBuilderAmbianceList' : !inEditor) return;
    const newer = ambianceRequests.operations.some((entry) => entry.objectId === operation.objectId
      && entry.property === operation.property && entry.sequence > operation.sequence);
    if (newer) return;
    const openAdded = message.action === 'add' && adding && deps.state.ui.mode === 'worldBuilderAmbianceList';
    if (message.action === 'add') adding = false;
    const returnAfterDelete = message.action === 'delete' && deleting
      && deps.state.ui.mode === 'worldBuilderAmbianceActions' && message.ambianceId === selectedAmbianceId;
    if (message.action === 'delete') deleting = false;
    if (!message.ok) {
      deps.updateStatus(message.message);
      deps.cancel();
      return;
    }
    const selectedProperty = deps.state.ui.mode === 'worldBuilderAmbianceEdit' ? editingProperty()
      : actionEntries(selectedAmbiance())[navigation.index]?.id === 'type' ? 'soundId' : actionEntries(selectedAmbiance())[navigation.index]?.id;
    if (operation.kind === 'update' && operation.property && selectedProperty !== operation.property) {
      deps.confirm();
      return;
    }
    announcePropertyValue(deps.updateStatus, message.message);
    deps.confirm();
    if (openAdded && message.ambianceId) {
      const ambiance = deps.state.world.ambiances.get(message.ambianceId);
      if (ambiance) openActions(ambiance);
    }
    if (returnAfterDelete) openList(selectedAmbianceId);
  }

  return {
    getTextEntry: () => fieldEditor.getTextEntry(),
    getEditingMaxLength: () => fieldEditor.maxLength(),
    setTypes(_next: AmbianceType[]) {
      fieldEditor.reset(); fields.reset();
      ambianceRequests.reset();
    },
    openList,
    reconcileWorld,
    handleList: handleListInput,
    handleActions,
    handleEdit,
    getEditingPropertyLabel() {
      return editingPropertyLabel(editingProperty() ?? null);
    },
    handleActionResult,
    handleAuthoringResult: (reply: Parameters<typeof fields.result>[0]) => fields.result(reply, () => { fieldEditor.accepted(); return false; },
      response => fieldEditor.reject(response.message, response.revision ?? undefined,
        editingProperty() ? fields.field(editingProperty()!)?.value : undefined)),
    reset: () => { fields.reset(); fieldEditor.reset(); },
  };
}

export type AmbianceBuilderController = ReturnType<typeof createAmbianceBuilderController>;
