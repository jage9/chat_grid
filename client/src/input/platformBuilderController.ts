import { createMenuCursor } from './menuCursor';
import { dispatchBuilderAction } from './builderAction';
import { createFieldEditorSession } from './fieldEditorSession';
import type { EffectEditorLease } from './effectEditor';
import { createAuthoringRequests } from './authoringRequests';
import { builderCategoryPresent, builderField, builderRows, builderListEntry } from './builderDefinitions';
import type { Platform } from '../state/platformGeometry';
import type { RelativePropertyOperation } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';
import type { BuilderField } from '../state/builderCatalog';
import { compareBuilderEntities } from './builderSort';
import type { MobileTextEntry } from './mobileController';
import { adjustPropertyValue, announcePropertyValue, describePropertyHelp, formatPropertyRow, formatPropertyValue, getPropertyOptions, propertyOperation } from './propertyControls';

type PlatformDraft = Omit<Platform, 'id' | 'editor' | 'listEntry'>;
type Property = keyof PlatformDraft;

/** Edit flat platforms through the shared property, text, menu and confirmation controls. */
export function createPlatformBuilderController(deps: WorldBuilderDeps, back: () => void) {
  const navigation = createMenuCursor();
  let selectedId: string | null = null;
  let draft: PlatformDraft | null = null;
  let draftFields: BuilderField[] = [];
  const requests = createAuthoringRequests<Property>('platform');
  let platforms: Platform[] = [];
  let effectsChild: { field: string; lease: EffectEditorLease } | undefined;
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.blip() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = 'worldBuilderPlatformEdit'; } });
  const metadata = (property: Property) => editRows().find((row) => row.id === property)!;
  const editRows = () => selectedId ? deps.state.world.platforms.get(selectedId)?.editor?.fields ?? [] : draftFields.length ? draftFields : builderRows(deps.state.session.builderCatalog, 'platform', 'draft');
  function propertyAtIndex(): Property | undefined {
    const rows = editRows();
    navigation.reconcile(rows);
    const row = rows[navigation.index];
    return row && !row.context ? row.id as Property : undefined;
  }

  function reset(): void {
    requests.reset();
    fieldEditor.reset();
    draft = null;
    draftFields = [];
    selectedId = null;
    platforms = [];
    navigation.reset();
    deps.setReplaceTextOnNextType(false);
  }

  function beginRequest(kind: 'add' | 'update' | 'delete', property?: Property): string {
    return requests.begin(kind, selectedId, property);
  }

  function allowed(): boolean {
    if (builderCategoryPresent(deps.state.session.builderCatalog, 'platform')) return true;
    fieldEditor.reset();
    deps.state.ui.mode = 'normal';
    deps.updateStatus('Platform editing permission required.');
    deps.cancel();
    return false;
  }

  function current(): PlatformDraft | undefined {
    return draft ?? (selectedId ? deps.state.world.platforms.get(selectedId) : undefined);
  }

  function entries() {
    const platform = current();
    return editRows().map((row) => ({
      ...row,
      label: row.valueType === 'effects' ? formatPropertyRow(row.label, row.displayValue ?? `${platform?.effects?.length ?? 0} effects`) : platform && !row.context
        ? formatPropertyRow(row.label, formatPropertyValue(propertyValue(platform, row.id as Property), row))
        : row.label,
    }));
  }

  function propertyValue(platform: PlatformDraft, property: Property): string | number | boolean {
    if (metadata(property).valueType === 'effects') return platform.effects?.length ?? 0;
    return (!draft ? metadata(property).value : undefined) ?? (property === 'effects' ? '' : platform[property]) ?? metadata(property).default ?? '';
  }

  function openActions(): void {
    const platform = current();
    if (!platform) { openList(); return; }
    const rows = entries();
    navigation.reconcile(rows);
    deps.state.ui.mode = 'worldBuilderPlatformActions';
    deps.announceMenuEntry(draft ? 'New platform' : platform.name, rows[navigation.index]?.label ?? 'No properties available.');
  }

  function openList(focusId?: string): void {
    if (!allowed()) return;
    reset();
    if (!builderField(deps.state.session.builderCatalog, 'platform', 'add') || !editRows().length) {
      deps.updateStatus('Platform controls unavailable.');
      deps.cancel();
      return;
    }
    platforms = [...deps.state.world.platforms.values()].sort((a, b) => compareBuilderEntities(a, b));
    navigation.reset();
    navigation.open(listEntries());
    if (focusId) navigation.reconcile(listEntries(), focusId);
    deps.state.ui.mode = 'worldBuilderPlatformList';
    deps.announceMenuEntry('Platforms', listEntries()[navigation.index].label);
  }

  function listEntries() {
    return [
      ...builderRows(deps.state.session.builderCatalog, 'platform', 'list'),
      ...platforms.map(builderListEntry),
    ];
  }

  function reconcileWorld(): void {
    const effects = effectsChild;
    if (effects?.lease.isActive()) {
      if (!allowed()) return;
      if (!current()) {
        openList();
        deps.updateStatus('Platform no longer exists.');
        deps.cancel();
      } else if (!editRows().some(row => row.id === effects.field && row.valueType === 'effects')) {
        fieldEditor.reset();
        openActions();
        deps.updateStatus('This property is no longer editable.');
        deps.cancel();
      }
      return;
    }
    if (deps.state.ui.mode === 'worldBuilderPlatformList') {
      platforms = [...deps.state.world.platforms.values()].sort((a, b) => compareBuilderEntities(a, b));
      navigation.reconcile(listEntries());
    } else if ((deps.state.ui.mode === 'worldBuilderPlatformActions' || deps.state.ui.mode === 'worldBuilderPlatformEdit')
      && selectedId && !deps.state.world.platforms.has(selectedId)) {
      openList();
      deps.updateStatus('Platform no longer exists.');
      deps.cancel();
    }
  }

  function handleList(code: string, key: string): void {
    if (!allowed()) return;
    reconcileWorld();
    const rows = listEntries();
    const control = navigation.handle(code, key, rows, { label: (row) => row.label, tooltip: (row) => row.tooltip, updateStatus: deps.updateStatus, blip: deps.blip });
    if (control.type === 'move') return;
    else if (control.type === 'cancel') { reset(); back(); deps.cancel(); }
    else if (control.type === 'select') {
      if (requests.pending) return;
      const selected = rows[navigation.index] as BuilderField;
      if (selected.id === 'add') {
        let workflow = '';
        dispatchBuilderAction(selected.executor, '', deps, {
          'builder.add': () => { workflow = 'add'; },
        });
        if (workflow !== 'add') return;
        deps.send({ type: 'platform_new', requestId: beginRequest('add') });
        return;
      } else {
        selectedId = selected.id;
        if (!editRows().length) { deps.updateStatus('Platform editor unavailable. Reconnect to update this grid.'); return; }
      }
      navigation.reset();
      openActions();
    }
  }

  function setProperty(property: Property, value: string | number | boolean, expectedRevision = selectedId ? deps.state.world.platforms.get(selectedId)?.editor?.revision : undefined): boolean {
    if (draft) {
      draft = { ...draft, [property]: value };
      announcePropertyValue(deps.updateStatus, value, metadata(property));
      deps.blip();
      return true;
    }
    if (!selectedId || !expectedRevision || requests.pending) return false;
    const requestId = beginRequest('update', property);
    deps.send({ type: 'platform_update', platformId: selectedId, requestId, field: property, value, expectedRevision });
    return true;
  }

  function setOperation(property: Property, operation: RelativePropertyOperation): void {
    if (!selectedId || requests.pending) return;
    const expectedRevision = deps.state.world.platforms.get(selectedId)?.editor?.revision;
    if (!expectedRevision) return;
    const requestId = beginRequest('update', property);
    deps.send({ type: 'platform_update', platformId: selectedId, requestId, field: property, operation,
      expectedRevision });
  }

  function sendQueuedStep(): void {
    while (requests.hasSteps) {
      const { property, code } = requests.nextStep()!;
      const platform = current();
      if (!platform) return;
      const projected = editRows().find(row => row.id === property);
      if (!projected) { requests.discardProperty(property); continue; }
      const operation = propertyOperation(code, projected);
      if (!operation) {
        if (propertyAtIndex() === property) deps.cancel();
        continue;
      }
      if (draft) {
        const adjustment = adjustPropertyValue(code, propertyValue(platform, property), metadata(property));
        if (!adjustment || adjustment.hitBoundary) {
          if (propertyAtIndex() === property) deps.cancel();
          continue;
        }
        setProperty(property, adjustment.value);
      } else setOperation(property, operation);
      return;
    }
  }

  function handleActions(code: string, key: string): void {
    if (!allowed()) return;
    const platform = current();
    if (!platform) { openList(); deps.updateStatus('Platform no longer exists.'); return; }
    const rows = entries();
    navigation.reconcile(rows);
    if (!rows.length) { openList(); return; }
    const property = propertyAtIndex();
    if (property) {
      const operation = propertyOperation(code, metadata(property));
      if (operation) {
        if (requests.pending) {
          if (requests.pending.kind === 'update') requests.queueStep(property, code);
        } else if (draft) {
          const adjustment = adjustPropertyValue(code, propertyValue(platform, property), metadata(property));
          if (adjustment?.hitBoundary) deps.cancel();
          else if (adjustment) setProperty(property, adjustment.value);
        } else setOperation(property, operation);
        return;
      }
    }
    const control = navigation.handle(code, key, rows, {
      label: (row) => row.label, tooltip: (row) => property && row.id === property ? describePropertyHelp(editRows()[navigation.index].label, metadata(property), true) : row.tooltip,
      updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') {
      return;
    }
    else if (control.type === 'cancel') { openList(selectedId ?? undefined); deps.cancel(); }
    else if (control.type === 'select') {
      if (requests.pending) return;
      const selectedRow = editRows()[navigation.index];
      let workflow = '';
      if (selectedRow?.executor) {
        dispatchBuilderAction(selectedRow.executor, selectedId ?? '', deps, {
          'builder.effects': () => { workflow = 'effects'; },
          'builder.create': () => { workflow = 'create'; },
          'builder.delete': () => { workflow = 'delete'; },
        });
        if (!workflow) return;
      } else if (selectedRow?.context === 'existing' || selectedRow?.valueType === 'action') {
        dispatchBuilderAction(undefined, selectedId ?? '', deps, {});
        return;
      }
      if (workflow === 'effects' || selectedRow?.valueType === 'effects') {
        const id = selectedId;
        const openEffects = deps.openEnvironmentEffects;
        if (id && openEffects) {
          fieldEditor.delegate<void>({
            active: () => selectedId === id,
            open: (_select, onCancel) => {
              const lease = openEffects('platform', id, onCancel);
              effectsChild = { field: selectedRow.id, lease };
              return () => {
                if (effectsChild?.lease === lease) effectsChild = undefined;
                lease();
              };
            },
            select: () => {},
            cancel: () => { if (allowed()) openActions(); },
          });
        }
        return;
      }
      if (property) {
        if (metadata(property).valueType === 'boolean') {
          if (draft) setProperty(property, !Boolean(propertyValue(platform, property)));
          else setOperation(property, 'next');
          return;
        }
        if (getPropertyOptions(metadata(property)).length) {
          const objectId = selectedId;
          const revision = selectedId ? deps.state.world.platforms.get(selectedId)?.editor?.revision : undefined;
          fieldEditor.delegate<string>({ active: () => objectId === selectedId && allowed(),
            open: (onSelect, onCancel) => {
              const request = { title: metadata(property).label, options: getPropertyOptions(metadata(property)),
                selectedId: String(propertyValue(platform, property)),
                propertyHelp: () => describePropertyHelp(metadata(property).label, metadata(property), true), onSelect, onCancel };
              deps.openOptionSelector(request);
              return () => { deps.closeOptionSelector?.(request); };
            },
            select: value => {
              if (!current()) { openList(); deps.updateStatus('Platform no longer exists.'); deps.cancel(); return; }
              deps.state.ui.mode = 'worldBuilderPlatformActions';
              fieldEditor.submitChoice({ id: property, active: () => objectId === selectedId && allowed(),
                submit: () => setProperty(property, value, revision) });
              if (draft) fieldEditor.accepted();
            },
            cancel: () => {
              if (!current()) { openList(); deps.updateStatus('Platform no longer exists.'); deps.cancel(); return; }
              openActions();
            },
          });
          return;
        }
        fieldEditor.open({ id: property, label: metadata(property).label, value: propertyValue(platform, property),
          revision: selectedId ? deps.state.world.platforms.get(selectedId)?.editor?.revision : undefined,
          metadata: () => metadata(property), active: () => allowed() && !!current(),
          submit: (value, revision) => setProperty(property, value, revision),
          submitted: () => { deps.state.ui.mode = 'worldBuilderPlatformActions'; if (draft) fieldEditor.accepted(); },
          cancel: () => { deps.state.ui.mode = 'worldBuilderPlatformActions'; navigation.reconcile(entries()); deps.updateStatus(entries()[navigation.index]?.label ?? 'No properties available.'); },
        });
      } else if (workflow === 'create' || (draft && !selectedRow?.executor)) {
        if (!draft) return;
        const requestId = beginRequest('add');
        deps.send({ type: 'platform_add', ...draft, requestId });
      } else if (workflow === 'delete') {
        const id = selectedId;
        if (!id) return;
        const revision = deps.state.world.platforms.get(id)?.editor?.revision;
        if (!revision) return;
        const confirmationSession = requests.session;
        deps.openConfirmation({ prompt: editRows()[navigation.index].confirmation ?? editRows()[navigation.index].label, onConfirm: () => {
          if (confirmationSession !== requests.session || !allowed() || requests.pending) return;
          if (!deps.state.world.platforms.has(id)) {
            openList();
            deps.updateStatus('Platform no longer exists.');
            deps.cancel();
            return;
          }
          deps.state.ui.mode = 'worldBuilderPlatformActions';
          const requestId = beginRequest('delete');
          deps.send({ type: 'platform_delete', platformId: id, requestId, expectedRevision: revision });
        }, onCancel: () => { if (confirmationSession === requests.session) openActions(); } });
      }
    }
  }

  function handleEdit(code: string, key: string, ctrlKey = false): void {
    if (!allowed()) return;
    if (!current()) { openList(); return; }
    fieldEditor.handle(code, key, ctrlKey);
  }

  return {
    openList, handleList, handleActions, handleEdit, reset, reconcileWorld,
    getEditingMaxLength: () => fieldEditor.maxLength(),
    getTextEntry: (): MobileTextEntry => fieldEditor.getTextEntry()!,
    handleActionResult(message: { ok: boolean; message: string; platformId?: string; requestId?: string; draft?: PlatformDraft | null; fields?: BuilderField[] | null }) {
      const operation = requests.takeResult(message.requestId);
      if (!operation) return;
      const inEditor = deps.state.ui.mode === 'worldBuilderPlatformActions' || deps.state.ui.mode === 'worldBuilderPlatformEdit'
        || (operation.kind === 'add' && deps.state.ui.mode === 'worldBuilderPlatformList');
      if (operation.session !== requests.session || !inEditor) { requests.clearSteps(); return; }
      if (!message.ok) {
        if (operation.kind === 'update') requests.discardProperty(operation.property);
        else requests.clearSteps();
        const property = fieldEditor.field as Property | undefined;
        const row = property ? metadata(property) : undefined;
        if (!fieldEditor.reject(message.message, selectedId ? deps.state.world.platforms.get(selectedId)?.editor?.revision : undefined, row?.value)) {
          deps.updateStatus(message.message); deps.cancel();
        }
        sendQueuedStep();
        return;
      }
      if (message.draft && message.fields) {
        draft = message.draft;
        draftFields = message.fields;
        selectedId = null;
        navigation.reset();
        openActions();
        return;
      }
      if (operation?.kind === 'update' && operation.property) {
        if (operation.objectId !== selectedId) { requests.clearSteps(); return; }
        const platform = operation.objectId ? deps.state.world.platforms.get(operation.objectId) : undefined;
        const value = platform?.[operation.property];
        fieldEditor.confirm(message.message, value !== undefined && !!platform && propertyAtIndex() === operation.property);
        sendQueuedStep();
      } else if (operation?.kind === 'add' && message.platformId) {
        selectedId = message.platformId;
        draft = null;
        navigation.reset();
        openActions();
        deps.confirm();
      } else if (operation?.kind === 'delete') { openList(); deps.confirm(); }
    },
  };
}
