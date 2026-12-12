import { createAuthoringRequests } from './authoringRequests';
import { createBuilderFieldSession } from './builderFieldSession';
import { createFieldEditorSession } from './fieldEditorSession';
import { createMenuCursor } from './menuCursor';
import { dispatchBuilderAction } from './builderAction';
import { compareBuilderEntities } from './builderSort';
import { builderCategoryPresent, builderField, builderListActions, builderListEntry, type BuilderListRow } from './builderDefinitions';
import type { BuilderField } from '../state/builderCatalog';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { WallStructure } from '../state/gameState';
import type { WorldBuilderDeps } from './worldBuilderController';
import { announcePropertyValue, describePropertyHelp, formatPropertyRow, getPropertyOptions, type PropertyControlMetadata } from './propertyControls';

type MenuEntry<T extends string = string> = { id: T; label: string; tooltip?: string; context?: BuilderField['context']; valueType?: string; executor?: BuilderField['executor'] };
type WallAction = 'type' | 'orientation' | 'setStart' | 'setEnd' | 'slide' | 'startZ' | 'endZ' | 'slideZ' | 'properties' | 'doors' | 'delete';
type PropertyId = 'soundTransmission' | 'occlusionLowpassHz' | 'contactSound';

/** Own wall authoring while the World Builder routes categories and shared prompts. */
export function createWallBuilderController(deps: WorldBuilderDeps, back: () => void) {
  function definition(id: string): BuilderField { return fields.field(id) ?? builderField(deps.state.session.builderCatalog, 'wall', id)!; }
  function wallActions(): (BuilderField & { id: WallAction })[] {
    return fields.fields().filter((row) => row.section !== 'properties') as (BuilderField & { id: WallAction })[];
  }
  function propertyRows(): (BuilderField & { id: PropertyId })[] {
    return fields.fields().filter((row) => row.section === 'properties') as (BuilderField & { id: PropertyId })[];
  }
  function directions(): MenuEntry<'north' | 'south' | 'east' | 'west'>[] { return getPropertyOptions(definition('direction')).map((option) => ({ ...option, id: option.id as 'north' | 'south' | 'east' | 'west', tooltip: option.tooltip ?? definition('direction').tooltip })); }
  function typeMetadata(): PropertyControlMetadata { return definition('type'); }

  const navigation = createMenuCursor();
  let selectedPreset: { id: string; label: string } | null = null;
  let wallRows: BuilderListRow[] = [];
  let selectedWallId: string | null = null;
  const wallRequests = createAuthoringRequests('wall', { concurrent: true });
  function sendWall(packet: Extract<OutgoingMessage, { type: 'structure_add_wall' | 'structure_delete' }>): void {
    const kind = packet.type === 'structure_add_wall' ? 'add' : 'delete';
    const requestId = wallRequests.begin(kind, 'structureId' in packet ? packet.structureId : null);
    deps.send({ ...packet, requestId });
  }

  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.confirm() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = 'worldBuilderPropertyEdit'; } });
  function allowed(): boolean { return builderCategoryPresent(deps.state.session.builderCatalog, 'wall'); }
  function ensureAccess(): boolean {
    if (allowed()) return true;
    reset(); deps.state.ui.mode = 'normal'; deps.updateStatus('World Builder permission required.'); deps.cancel(); return false;
  }
  const fields = createBuilderFieldSession({ send: deps.send, status: deps.updateStatus, cue: (ok) => ok ? deps.confirm() : deps.cancel() });
  function sendSetting(property: string, value: string | number | boolean, expectedRevision: string | undefined): boolean {
    if (!allowed() || !selectedWall() || !fields.field(property)) return false;
    fields.set(property, value, undefined, true, expectedRevision); return true;
  }
  function selectedWall(): WallStructure | null {
    if (!selectedWallId || !deps.state.world.structures.has(selectedWallId)) return null;
    return fields.entity() as WallStructure | null;
  }

  function wallActionEntries(_wall: WallStructure | null): MenuEntry<WallAction>[] {
    return wallActions().map((entry) => {
      const projected = fields.field(entry.id)!;
      return projected.value === undefined ? entry : { ...entry, label: formatPropertyRow(entry.label, fields.display(projected)) };
    });
  }

  function propertyEntries(_wall: WallStructure | null): MenuEntry<PropertyId>[] {
    return propertyRows().map((entry) => ({ ...entry, label: formatPropertyRow(entry.label, fields.display(fields.field(entry.id)!)) }));
  }

  function openWallActions(wall: WallStructure): void {
    fieldEditor.reset();
    wallRequests.reset();
    selectedWallId = wall.id;
    navigation.reset();
    fields.open('wall', wall.id, undefined, () => {
      navigation.open(wallActionEntries(selectedWall()));
      deps.state.ui.mode = 'worldBuilderWallActions';
      deps.announceMenuEntry(wall.title, wallActionEntries(selectedWall())[0].label);
    });
  }

  function refreshWallRows(selectedId = navigation.selectedId): void {
    const walls = [...deps.state.world.structures.values()].sort((a, b) =>
      compareBuilderEntities(a, b));
    wallRows = [
      ...builderListActions(deps.state.session.builderCatalog, 'wall'),
      ...walls.map(builderListEntry),
    ];
    navigation.reconcile(wallRows, selectedId);
  }

  function openWallList(focusId?: string, keepRequests = false): void {
    fieldEditor.reset();
    fields.reset();
    if (!keepRequests) wallRequests.reset();
    if (!deps.state.session.serverCapabilities.includes('builder_action_ids')) {
      deps.updateStatus('Update this server to edit walls.');
      deps.state.ui.mode = 'normal';
      deps.cancel();
      return;
    }
    navigation.reset();
    refreshWallRows(focusId);
    deps.state.ui.mode = 'worldBuilderWallList';
    deps.announceMenuEntry('Walls', wallRows[navigation.index]?.label ?? 'No walls available.');
  }

  function reconcileWalls(): void {
    if (deps.state.ui.mode === 'worldBuilderWallList') refreshWallRows();
    else if (['worldBuilderWallActions', 'worldBuilderPropertyList', 'worldBuilderPropertyEdit'].includes(deps.state.ui.mode)
      && selectedWallId && !deps.state.world.structures.has(selectedWallId)) openWallList(selectedWallId);
    else if (selectedWallId) fields.refresh();
  }

  function handleList<T extends string>(
    code: string,
    key: string,
    entries: readonly MenuEntry<T>[],
    onSelect: (entry: T) => void,
    menu: string,
    onCancel: () => void,
    tooltip: (entry: MenuEntry<T>) => string | undefined = (entry) => entry.tooltip,
  ): void {
    const control = navigation.handle(code, key, entries, {
      label: (entry) => entry.label, tooltip, updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') {
      return;
    } else if (control.type === 'select') {
      onSelect(entries[navigation.index].id);
    } else if (code === 'Escape') {
      onCancel();
      deps.cancel();
    }
  }

  function handlePreset(code: string, key: string): void {
    if (!ensureAccess()) return;
    const entries = getPropertyOptions(typeMetadata()).map((option) => ({ ...option, tooltip: option.tooltip ?? definition('type').tooltip }));
    handleList(code, key, entries, (_entry) => {
      selectedPreset = entries[navigation.index];
      navigation.reset();
      navigation.open(directions());
      deps.state.ui.mode = 'worldBuilderDirection';
      deps.announceMenuEntry('Wall side', directions()[0].label);
    }, 'Wall presets', openWallList);
  }

  function handleDirection(code: string, key: string): void {
    if (!ensureAccess()) return;
    if (code === 'Escape') wallRequests.reset();
    if (code === 'Enter' && wallRequests.pending?.kind === 'add') return;
    handleList(code, key, directions(), (direction) => {
      if (!selectedPreset) return;
      sendWall({ type: 'structure_add_wall', preset: selectedPreset.id, direction });
    }, 'Wall side', () => {
      navigation.reset();
      deps.state.ui.mode = 'worldBuilderPreset';
      deps.announceMenuEntry('Wall presets', getPropertyOptions(typeMetadata())[0]?.label ?? 'No presets');
    });
  }

  function handleWallList(code: string, key: string): void {
    if (!ensureAccess()) return;
    refreshWallRows();
    handleList(code, key, wallRows, (id) => {
      const row = wallRows.find((entry) => entry.id === id);
      if (row && 'action' in row) {
        dispatchBuilderAction(row.action.executor, row.action.id, deps, {
          'builder.add': () => {
            const presets = getPropertyOptions(typeMetadata());
            if (!presets.length) { deps.updateStatus('No wall presets are configured.'); deps.cancel(); return; }
            navigation.reset();
            deps.state.ui.mode = 'worldBuilderPreset';
            deps.announceMenuEntry('Wall presets', presets[0].label);
          },
        });
        return;
      }
      const wall = deps.state.world.structures.get(id);
      if (wall) openWallActions(wall);
      else openWallList(id);
    }, 'Walls', back);
  }

  function handleWallActions(code: string, key: string): void {
    if (!ensureAccess()) return;
    const expectedRevision = fields.revision();
    const editorSession = wallRequests.session;
    const wall = selectedWall();
    const entries = wallActionEntries(wall);
    navigation.reconcile(entries);
    const currentAction = entries[navigation.index]?.id;
    if (wall && currentAction && fields.adjust(currentAction, code)) return;
    handleList(code, key, entries, (offeredAction) => {
      const wall = selectedWall();
      if (!wall) {
        deps.updateStatus('Wall no longer exists.');
        deps.state.ui.mode = 'normal';
        deps.cancel();
        return;
      }
      const offeredRow = entries.find((entry) => entry.id === offeredAction);
      let action = offeredAction;
      if (offeredRow?.executor) {
        let workflow = '';
        dispatchBuilderAction(offeredRow.executor, wall.id, deps, {
          'builder.properties': () => { workflow = 'properties'; },
          'builder.doors': () => { workflow = 'doors'; },
          'builder.delete': () => { workflow = 'delete'; },
        });
        if (!workflow) return;
        action = workflow as WallAction;
      } else if (offeredRow?.context === 'existing' && (!offeredRow.valueType || offeredRow.valueType === 'action')) {
        dispatchBuilderAction(undefined, wall.id, deps, {});
        return;
      }
      if (action === 'doors') {
        fieldEditor.delegate<void>({ active: () => allowed(), open: (_select, onCancel) => deps.editDoors?.(wall, onCancel),
          select: () => {}, cancel: () => { returnToMenu('worldBuilderWallActions'); fields.refresh(); } });
        return;
      }
      if (action === 'properties') {
        navigation.reset();
        navigation.open(propertyEntries(wall));
        deps.state.ui.mode = 'worldBuilderPropertyList';
        deps.announceMenuEntry(`${wall.title} properties`, propertyRows()[0].label);
        return;
      }
      if (action === 'type' || action === 'orientation') {
        const metadata = fields.field(action)!;
        if (!getPropertyOptions(metadata).length) { deps.updateStatus('No wall presets are configured.'); deps.cancel(); return; }
        fieldEditor.delegate<string>({ active: () => allowed(), open: (onSelect, onCancel) => {
          const request = { title: action === 'type' ? 'Wall type' : 'Orientation', options: getPropertyOptions(metadata),
            selectedId: String(metadata.value ?? ''), propertyHelp: () => describePropertyHelp(metadata.label, metadata, true), onSelect, onCancel };
          deps.openOptionSelector(request); return () => { deps.closeOptionSelector?.(request); };
        }, select: value => {
          if (!selectedWall()) { openWallList(selectedWallId ?? undefined); return; }
          deps.state.ui.mode = 'worldBuilderWallActions';
          fieldEditor.submitChoice({ id: action, active: () => allowed(), submit: () => sendSetting(action, value, expectedRevision) });
        }, cancel: () => returnToMenu('worldBuilderWallActions') });
        return;
      }
      if (action === 'startZ' || action === 'endZ' || action === 'slideZ') {
        editNumberOrText(action, 'worldBuilderWallActions', expectedRevision);
        return;
      }
      if (action === 'delete') {
        const expectedRevision = fields.revision();
        if (!expectedRevision) return;
        fieldEditor.delegate<void>({ active: () => allowed(), open: (onConfirm, onCancel) => {
          const request = { prompt: definition('delete').confirmation ?? definition('delete').label, onConfirm, onCancel };
          deps.openConfirmation(request); return () => { deps.closeConfirmation?.(request); };
        }, select: () => {
            if (editorSession !== wallRequests.session) return;
            if (!selectedWall()) { openWallList(wall.id); return; }
            sendWall({ type: 'structure_delete', structureId: wall.id, expectedRevision });
            openWallList(wall.id, true);
          }, cancel: () => returnToMenu('worldBuilderWallActions'),
        });
        return;
      }
      deps.updateStatus(entries[navigation.index].tooltip ?? 'No tooltip available.');
    }, 'Wall actions', () => openWallList(selectedWallId ?? undefined), (entry) => {
      const field = fields.field(entry.id);
      return field?.valueType ? describePropertyHelp(field.label, field, true) : entry.tooltip;
    });
  }

  function returnToMenu(mode: 'worldBuilderWallActions' | 'worldBuilderPropertyList'): void {
    if (!selectedWall()) { openWallList(selectedWallId ?? undefined); return; }
    const rows = mode === 'worldBuilderWallActions' ? wallActionEntries(selectedWall()) : propertyEntries(selectedWall());
    navigation.reconcile(rows); deps.state.ui.mode = mode;
    deps.announceMenuEntry(mode === 'worldBuilderWallActions' ? 'Wall actions' : 'Wall properties', rows[navigation.index]?.label ?? 'No properties available.');
  }

  function handlePropertyList(code: string, key: string): void {
    if (!ensureAccess()) return;
    const entries = propertyEntries(selectedWall()); navigation.reconcile(entries);
    const property = entries[navigation.index]?.id;
    if (property && fields.adjust(property, code)) return;
    handleList(code, key, entries, property => {
      if (!selectedWall()) { openWallList(selectedWallId ?? undefined); return; }
      const metadata = fields.field(property)!; const expectedRevision = fields.revision();
      if (property === 'contactSound') {
        let opened = false;
        fieldEditor.delegate<string>({ active: () => allowed(), open: (onSelect, onCancel) => {
          const request = { title: 'Select contact sound', purpose: 'one-shot' as const, allowNone: true,
            current: String(metadata.value ?? ''), onSelect, onCancel };
          opened = deps.openSoundPicker?.(request) ?? false;
          if (opened) return () => { deps.closeSoundPicker?.(request); };
        }, select: value => {
          if (!selectedWall()) { openWallList(selectedWallId ?? undefined); return; }
          deps.state.ui.mode = 'worldBuilderPropertyList';
          fieldEditor.submitChoice({ id: property, active: () => allowed(), submit: () => sendSetting(property, value, expectedRevision) });
        }, cancel: () => returnToMenu('worldBuilderPropertyList') });
        if (opened) return;
      }
      editNumberOrText(property, 'worldBuilderPropertyList', expectedRevision);
    }, 'Wall properties', () => { navigation.reset(); returnToMenu('worldBuilderWallActions'); },
    entry => describePropertyHelp(fields.field(entry.id)?.label ?? entry.label, fields.field(entry.id), true));
  }

  function editNumberOrText(property: WallAction | PropertyId, mode: 'worldBuilderWallActions' | 'worldBuilderPropertyList',
    expectedRevision: string | undefined): void {
    const metadata = fields.field(property)!;
    fieldEditor.open({ id: property, label: metadata.label, value: metadata.value ?? '', revision: expectedRevision,
      metadata: () => {
        const field = fields.field(property);
        return field && property === 'contactSound' ? { ...field, valueType: 'text' } : field;
      }, active: () => allowed() && !!selectedWall(),
      submit: (value, revision) => sendSetting(property, value, revision),
      submitted: () => { deps.state.ui.mode = mode; }, cancel: () => returnToMenu(mode) });
  }

  function handlePropertyEdit(code: string, key: string, ctrlKey = false): void {
    if (!ensureAccess()) return;
    if (!selectedWall()) { openWallList(selectedWallId ?? undefined); return; }
    fieldEditor.handle(code, key, ctrlKey);
  }

  function handleActionResult(message: {
      ok: boolean;
      action: 'add' | 'resize' | 'slide' | 'rotate' | 'update' | 'delete';
      message: string;
      structureId?: string | null;
      requestId?: string;
    }) {
      const operation = wallRequests.takeResult(message.requestId);
      if (!operation) return;
      if (operation.objectId && operation.objectId !== selectedWallId) return;
      const inEditor = ['worldBuilderWallActions', 'worldBuilderPropertyList', 'worldBuilderPropertyEdit'].includes(deps.state.ui.mode);
      if (operation.kind === 'add' ? deps.state.ui.mode !== 'worldBuilderDirection'
        : operation.kind === 'delete' ? deps.state.ui.mode !== 'worldBuilderWallList' : !inEditor) return;
      const newer = wallRequests.operations.some((entry) => entry.objectId === operation.objectId
        && entry.property === operation.property && entry.sequence > operation.sequence);
      if (newer) return;
      if (!message.ok) {
        deps.updateStatus(message.message);
        deps.cancel();
        return;
      }
      announcePropertyValue(deps.updateStatus, message.message);
      deps.confirm();
      if (message.action === 'add' && message.structureId) {
        const wall = deps.state.world.structures.get(message.structureId);
        if (wall) openWallActions(wall);
      }
    }
  function reset(): void { fieldEditor.reset(); fields.reset(); wallRequests.reset(); selectedWallId = null; navigation.reset(); }
  return { reset, openList: openWallList, handlePreset, handleDirection, handleWallList, reconcileWalls,
    handleWallActions, handlePropertyList, handlePropertyEdit, handleActionResult,
    handleAuthoringResult: (message: Extract<IncomingMessage, { type: 'builder_authoring_result' }>) => fields.result(message, () => { fieldEditor.accepted(); return false; },
      response => fieldEditor.reject(response.message, response.revision ?? undefined, fieldEditor.field ? fields.field(fieldEditor.field)?.value : undefined)),
    getEditingPropertyLabel: () => fieldEditor.getTextEntry()?.label ?? 'Wall property',
    getTextEntry: () => fieldEditor.getTextEntry(), getEditingMaxLength: () => fieldEditor.maxLength(),
  };
}
