import { fieldRegistry } from './fieldRegistry';
import { dispatchBuilderAction } from './builderAction';
import { createFieldEditorSession } from './fieldEditorSession';
import { createAuthoringRequests } from './authoringRequests';
import { compareBuilderEntities } from './builderSort';
import type { Elevator, GameState, Incline, Travelator } from '../state/gameState';
import type { GameMode } from '../state/interfaceState';
import { builderCategoryPresent, builderField, builderListActions, builderListEntry, type BuilderListRow } from './builderDefinitions';
import type { BuilderField, BuilderListEntry } from '../state/builderCatalog';
import type { WorldBuilderDeps } from './worldBuilderController';
import { createMenuCursor } from './menuCursor';
import type { DraftAuthoringRequest, ElevatorDraft, InclineDraft, OutgoingMessage, TravelatorDraft } from '../network/protocol';
import type { MobileTextEntry } from './mobileController';
import {
  describePropertyHelp, formatPropertyRow, formatPropertyValue, getPropertyOptions, isReadonlyProperty,
  propertyOperation, type PropertyControlMetadata,
} from './propertyControls';

type ProjectedField = BuilderField & { value?: string | number | boolean; displayValue?: string };
type DraftEntity = { id: string; name: string; listEntry?: BuilderListEntry | null };

/** Server reply to a draft-entity authoring request, keyed by the kind's target id field. */
export type DraftAuthoringResult<Draft, IdKey extends string> = {
  requestId: string; ok: boolean; message: string; draft?: Draft; fields?: ProjectedField[]; revision?: string;
} & Partial<Record<IdKey, string>>;
type DraftActionResult<IdKey extends string> = { ok: boolean; message: string; requestId?: string } & Partial<Record<IdKey, string>>;

/** Everything that distinguishes one server-projected draft entity kind from another. */
export type DraftEntityKind<Draft, Entity extends DraftEntity, IdKey extends string> = {
  /** Builder category and field catalog id. */
  kind: string;
  capability: string;
  idKey: IdKey;
  singular: string;
  plural: string;
  modes: { list: GameMode; actions: GameMode; edit: GameMode };
  entities: (state: GameState) => ReadonlyMap<string, Entity>;
  authoring: (request: DraftAuthoringRequest<Draft>, entityId?: string) => OutgoingMessage;
  remove: (entityId: string, expectedRevision: string, requestId: string) => OutgoingMessage;
};

export const travelatorBuilder: DraftEntityKind<TravelatorDraft, Travelator, 'travelatorId'> = {
  kind: 'travelator', capability: 'travelator_authoring', idKey: 'travelatorId', singular: 'travelator', plural: 'travelators',
  modes: { list: 'worldBuilderTravelatorList', actions: 'worldBuilderTravelatorActions', edit: 'worldBuilderTravelatorEdit' },
  entities: (state) => state.world.travelators,
  authoring: (request, travelatorId) => ({ type: 'travelator_authoring', ...request, ...(travelatorId ? { travelatorId } : {}) }),
  remove: (travelatorId, expectedRevision, requestId) => ({ type: 'travelator_delete', travelatorId, expectedRevision, requestId }),
};

export const inclineBuilder: DraftEntityKind<InclineDraft, Incline, 'inclineId'> = {
  kind: 'incline', capability: 'incline_authoring', idKey: 'inclineId', singular: 'incline', plural: 'inclines',
  modes: { list: 'worldBuilderInclineList', actions: 'worldBuilderInclineActions', edit: 'worldBuilderInclineEdit' },
  entities: (state) => state.world.inclines,
  authoring: (request, inclineId) => ({ type: 'incline_authoring', ...request, ...(inclineId ? { inclineId } : {}) }),
  remove: (inclineId, expectedRevision, requestId) => ({ type: 'incline_delete', inclineId, expectedRevision, requestId }),
};

export const elevatorBuilder: DraftEntityKind<ElevatorDraft, Elevator, 'elevatorId'> = {
  kind: 'elevator', capability: 'elevator_authoring', idKey: 'elevatorId', singular: 'elevator', plural: 'elevators',
  modes: { list: 'worldBuilderElevatorList', actions: 'worldBuilderElevatorActions', edit: 'worldBuilderElevatorEdit' },
  entities: (state) => state.world.elevators,
  authoring: (request, elevatorId) => ({ type: 'elevator_authoring', ...request, ...(elevatorId ? { elevatorId } : {}) }),
  remove: (elevatorId, expectedRevision, requestId) => ({ type: 'elevator_delete', elevatorId, expectedRevision, requestId }),
};

const ADJUSTMENT_KEYS = new Set(['ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown']);

function capitalize(text: string): string { return text.charAt(0).toUpperCase() + text.slice(1); }

/**
 * Edit one kind of server-projected entity through the shared property, text, menu and confirmation controls.
 * New entities are drafts previewed by the grid until created; existing ones edit live against the shown revision.
 */
export function createDraftEntityBuilderController<Draft extends { name: string }, Entity extends DraftEntity, IdKey extends string>(
  deps: WorldBuilderDeps,
  back: () => void,
  spec: DraftEntityKind<Draft, Entity, IdKey>,
) {
  const { modes } = spec;
  const Singular = capitalize(spec.singular);
  const missingMessage = `${Singular} no longer exists.`;
  const navigation = createMenuCursor();
  let selectedId: string | null = null;
  let draft: Draft | null = null;
  let fields: ProjectedField[] = [];
  let revision: string | undefined;
  let opening = false;
  let projected: Draft | null = null;
  let deferredAnnouncement: { rowId: string | undefined; announce: () => void } | null = null;
  /** Canonical values last compared with the projection, so a stale cache cannot request the same refresh forever. */
  let comparedCanonical: string | undefined;
  const requests = createAuthoringRequests<string>(spec.kind);
  let entities: Entity[] = [];
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.blip() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = modes.edit; } });


  function reset(): void {
    requests.reset();
    draft = null;
    fields = [];
    revision = undefined;
    opening = false;
    projected = null;
    fieldEditor.reset();
    deferredAnnouncement = null;
    comparedCanonical = undefined;
    selectedId = null;
    entities = [];
    navigation.reset();
    deps.setReplaceTextOnNextType(false);
  }

  function beginRequest(kind: 'add' | 'update' | 'delete', property?: string): string {
    return requests.begin(kind, selectedId, property);
  }

  function definition(id: string): BuilderField {
    return builderField(deps.state.session.builderCatalog, spec.kind, id)!;
  }

  function sendAuthoring(request: Omit<DraftAuthoringRequest<Draft>, 'requestId'>, kind: 'add' | 'update', property?: string): void {
    const requestId = beginRequest(kind, property);
    deps.send(spec.authoring({ ...request, requestId }, selectedId ?? undefined));
  }

  function requestProjection(action: 'new' | 'inspect'): void {
    opening = true;
    sendAuthoring({ action }, 'update');
  }

  function propertyAtIndex(): string | undefined {
    const rows = entries(); navigation.reconcile(rows);
    const entry = rows[navigation.index];
    // Create and Delete are actions; a saved-only field such as Stops is still a property.
    return entry && entry.valueType !== 'action' && (!entry.context || entry.valueType) ? entry.id : undefined;
  }

  function textLimit(): number { return fieldEditor.maxLength(); }

  function deny(message: string): false {
    deps.state.ui.mode = 'normal';
    deps.updateStatus(message);
    deps.cancel();
    return false;
  }

  function allowed(): boolean {
    if (!builderCategoryPresent(deps.state.session.builderCatalog, spec.kind)) return deny(`${Singular} editing permission required.`);
    if (!deps.state.session.serverCapabilities.includes(spec.capability)) return deny(`Update this server to edit ${spec.plural}.`);
    if (builderField(deps.state.session.builderCatalog, spec.kind, 'name')) return true;
    return deny(`${Singular} builder definitions are unavailable. Reconnect to update them.`);
  }

  function current(): Draft | undefined {
    return draft ?? projected ?? undefined;
  }

  function metadata(property: string): PropertyControlMetadata & { label: string } {
    return fields.find((field) => field.id === property) ?? definition(property);
  }

  function propertyLabel(property: string): string { return metadata(property).label; }

  function propertyValue(property: string): string | number {
    return fields.find((field) => field.id === property)?.value as string | number;
  }

  function displayValue(property: string): string {
    return fields.find((field) => field.id === property)?.displayValue ?? formatPropertyValue(propertyValue(property), metadata(property));
  }

  function entries() {
    const entity = current();
    return fields.map((entry) => ({ ...entry, label: entity && !entry.context
      ? formatPropertyRow(entry.label, displayValue(entry.id)) : entry.label }));
  }

  /**
   * Leave a selector, confirmation or text editor, catching up on world changes it hid. `cue` is false when the
   * closing shared control plays its own cancel cue. When the entity changed, `announce` waits for the refreshed
   * projection and speaks only if the same row still has focus.
   */
  function returnToActions(cue: boolean, announce: () => void): boolean {
    deps.state.ui.mode = modes.actions;
    const outcome = reconcile(cue);
    if (outcome === 'gone') return false;
    if (outcome === 'refreshing') deferredAnnouncement = { rowId: entries()[navigation.index]?.id, announce };
    else announce();
    return true;
  }

  function reportMissing(cue: boolean): void {
    openList();
    deps.updateStatus(missingMessage);
    if (cue) deps.cancel();
  }

  function openActions(notice = ''): void {
    const entity = current();
    if (!entity) { openList(); return; }
    deps.state.ui.mode = modes.actions;
    const rows = entries(); navigation.reconcile(rows);
    const label = rows[navigation.index]?.label ?? 'No properties available.';
    deps.announceMenuEntry(draft ? `New ${spec.singular}` : entity.name, notice ? `${notice} ${label}` : label);
  }

  function sortedEntities(): Entity[] {
    return [...spec.entities(deps.state).values()].sort((a, b) => compareBuilderEntities(a, b));
  }

  function openList(focusId?: string): void {
    if (!allowed()) return;
    reset();
    entities = sortedEntities();
    navigation.reset();
    navigation.open(listEntries());
    if (focusId) navigation.reconcile(listEntries(), focusId);
    deps.state.ui.mode = modes.list;
    const title = deps.state.session.builderCatalog.root?.find((entry) => entry.id === spec.kind)?.label ?? capitalize(spec.plural);
    deps.announceMenuEntry(title, listEntries()[navigation.index]?.label ?? `No ${spec.plural} available.`);
  }

  function listEntries(): BuilderListRow[] {
    return [...builderListActions(deps.state.session.builderCatalog, spec.kind), ...entities.map(builderListEntry)];
  }

  function reconcileWorld(): void { reconcile(true); }

  /** Follow canonical world changes into whichever builder screen is open. */
  function reconcile(cue: boolean): 'gone' | 'refreshing' | 'current' {
    const existing = spec.entities(deps.state);
    if (deps.state.ui.mode === modes.list) {
      entities = sortedEntities();
      navigation.reconcile(listEntries());
    } else if ((deps.state.ui.mode === modes.actions || deps.state.ui.mode === modes.edit) && selectedId && !existing.has(selectedId)
      && !(requests.pending?.kind === 'delete' && requests.pending.objectId === selectedId)) {
      // The grid broadcasts our own deletion before its result; only another builder's removal is a surprise.
      reportMissing(cue);
      return 'gone';
    } else if (selectedId && projected && !requests.pending && deps.state.ui.mode === modes.actions) {
      const canonical = existing.get(selectedId) as Record<string, unknown> | undefined;
      const keys = Object.keys(projected);
      const snapshot = canonical && JSON.stringify(keys.map((key) => canonical[key]));
      if (canonical && snapshot !== comparedCanonical) {
        comparedCanonical = snapshot;
        const shown = projected as Record<string, unknown>;
        if (keys.some((key) => canonical[key] !== shown[key])) {
          sendAuthoring({ action: 'inspect' }, 'update');
          return 'refreshing';
        }
      }
    }
    return 'current';
  }

  function handleList(code: string, key: string): void {
    if (!allowed()) return;
    // Rows belong to the editor that is opening; only Escape still leaves.
    if (opening && code !== 'Escape') return;
    reconcileWorld();
    const rows = listEntries();
    const control = navigation.handle(code, key, rows, { label: (row) => row.label, tooltip: (row) => row.tooltip, updateStatus: deps.updateStatus, blip: deps.blip });
    if (control.type === 'move') return;
    else if (code === 'Escape') { reset(); back(); deps.cancel(); }
    else if (control.type === 'select') {
      if (requests.pending) return;
      const selected = rows[navigation.index];
      if ('action' in selected) {
        dispatchBuilderAction(selected.action.executor, selected.action.id, deps, {
          'builder.add': () => {
            selectedId = null;
            navigation.reset();
            requestProjection('new');
          },
        });
        return;
      }
      selectedId = selected.id;
      navigation.reset();
      requestProjection('inspect');
    }
  }

  /** Bind a write to the shown revision for saved entities, or to the previewed draft for new ones. */
  function target(entity: Draft) {
    return selectedId ? { expectedRevision: revision } : { draft: entity };
  }

  function setProperty(property: string, value: string | number | boolean, expectedRevision = revision): boolean {
    const entity = current();
    if (!entity || requests.pending) return false;
    sendAuthoring({ action: 'set', field: property, value, ...target(entity), ...(selectedId ? { expectedRevision } : {}) }, 'update', property);
    return true;
  }

  function setOperation(property: string, code: string): boolean {
    const entity = current();
    if (!entity || requests.pending) return false;
    const operation = propertyOperation(code, metadata(property));
    if (!operation) return false;
    sendAuthoring({ action: 'set', field: property, operation, ...target(entity) }, 'update', property);
    return true;
  }

  function sendQueuedStep(): void {
    while (requests.hasSteps) {
      const { property, code } = requests.nextStep()!;
      if (!current()) return;
      const field = fields.find(row => row.id === property);
      if (!field) { requests.discardProperty(property); continue; }
      if (!propertyOperation(code, field)) {
        if (propertyAtIndex() === property) deps.cancel();
        continue;
      }
      if (setOperation(property, code)) return;
    }
  }

  function openOptions(property: string): void {
    const objectId = selectedId;
    const expectedRevision = revision;
    fieldEditor.delegate<string>({
      active: () => objectId === selectedId && allowed(),
      open: (onSelect, onCancel) => {
        const request = { title: propertyLabel(property), options: getPropertyOptions(metadata(property)),
          selectedId: String(propertyValue(property)), propertyHelp: () => describePropertyHelp(propertyLabel(property), metadata(property), true), onSelect, onCancel };
        deps.openOptionSelector(request);
        return () => { deps.closeOptionSelector?.(request); };
      },
      select: value => {
        if (selectedId && !spec.entities(deps.state).has(selectedId)) { reportMissing(true); return; }
        deps.state.ui.mode = modes.actions;
        fieldEditor.submitChoice({ id: property,
          active: () => objectId === selectedId && allowed(), submit: () => setProperty(property, value, expectedRevision) });
      },
      cancel: () => { returnToActions(false, () => deps.updateStatus(entries()[navigation.index].label)); },
    });
  }

  /** Choose a library sound; the grid stores the reference and confirms the accepted value. */
  function openSound(property: string): boolean {
    const objectId = selectedId;
    const expectedRevision = revision;
    let opened = false;
    fieldEditor.delegate<string>({
      active: () => objectId === selectedId && allowed(),
      open: (onSelect, onCancel) => {
        // A looping World Builder sound: a recording or live stream, as for ambiances.
        const request = { title: propertyLabel(property), purpose: 'ambiance' as const,
          current: String(propertyValue(property) ?? ''), allowNone: true, onSelect, onCancel };
        opened = deps.openSoundPicker?.(request) ?? false;
        return opened ? () => { deps.closeSoundPicker?.(request); } : undefined;
      },
      select: value => {
        if (selectedId && !spec.entities(deps.state).has(selectedId)) { reportMissing(true); return; }
        deps.state.ui.mode = modes.actions;
        fieldEditor.submitChoice({ id: property,
          active: () => objectId === selectedId && allowed(), submit: () => setProperty(property, value, expectedRevision) });
      },
      cancel: () => { returnToActions(false, () => deps.updateStatus(entries()[navigation.index].label)); },
    });
    return opened;
  }

  /** Edit a saved elevator's effect chain or stop list in the shared ordered-list editor. */
  function openEffects(target: 'elevator' | 'elevator_outside' | 'elevator_stops' = 'elevator'): void {
    const objectId = selectedId;
    const openEnvironment = deps.openEnvironmentEffects;
    if (!objectId || !openEnvironment || (spec.kind !== 'elevator')) { deps.updateStatus('Effects are unavailable here.'); deps.cancel(); return; }
    fieldEditor.delegate<void>({
      active: () => objectId === selectedId && allowed(),
      open: (_select, onCancel) => openEnvironment(target, objectId, onCancel),
      select: () => {},
      cancel: () => { returnToActions(false, () => deps.updateStatus(entries()[navigation.index].label)); },
    });
  }

  function openTextEditor(property: string): void {
    fieldEditor.open({ id: property, label: propertyLabel(property), value: propertyValue(property),
      revision, metadata: () => fields.find(field => field.id === property), numericAuthority: 'server',
      active: () => allowed() && !!current() && (!selectedId || spec.entities(deps.state).has(selectedId)),
      submit: (value, expectedRevision) => setProperty(property, value, expectedRevision),
      cancel: () => returnToActions(true, () => deps.updateStatus(entries()[navigation.index].label)),
      submitted: () => { deps.state.ui.mode = modes.actions; },
    });
  }

  function confirmDelete(): void {
    const id = selectedId;
    const expectedRevision = revision;
    if (!id || !expectedRevision) return;
    const confirmationSession = requests.session;
    deps.openConfirmation({ prompt: entries()[navigation.index].confirmation ?? entries()[navigation.index].label, onConfirm: () => {
      if (confirmationSession !== requests.session || !allowed() || requests.pending) return;
      if (!spec.entities(deps.state).has(id)) { reportMissing(true); return; }
      deps.state.ui.mode = modes.actions;
      deps.send(spec.remove(id, expectedRevision, beginRequest('delete')));
    }, onCancel: () => { if (confirmationSession === requests.session) returnToActions(false, openActions); } });
  }

  function handleActions(code: string, key: string): void {
    if (!allowed()) return;
    const entity = current();
    if (!entity) { openList(); deps.updateStatus(missingMessage); return; }
    const rows = entries(); navigation.reconcile(rows);
    if (!rows.length) { deps.updateStatus('No properties are currently available.'); return; }
    const property = propertyAtIndex();
    if (property && isReadonlyProperty(metadata(property)) && (code === 'Enter' || ADJUSTMENT_KEYS.has(code))) {
      deps.updateStatus(`${propertyLabel(property)} is not editable.`);
      deps.cancel();
      return;
    }
    if (property) {
      const operation = propertyOperation(code, metadata(property));
      if (operation) {
        if (requests.pending) {
          if (requests.pending.kind === 'update') requests.queueStep(property, code);
        } else setOperation(property, code);
        return;
      }
    }
    const control = navigation.handle(code, key, rows, {
      label: (row) => row.label, tooltip: (row) => property && row.id === property ? describePropertyHelp(propertyLabel(property), metadata(property), true) : row.tooltip,
      updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') return;
    else if (control.type === 'cancel') { openList(); deps.cancel(); }
    else if (control.type === 'select') {
      if (requests.pending) return;
      if (property) {
        const editor = fieldRegistry.resolve(metadata(property)).editor;
        if (metadata(property).valueType === 'boolean') setOperation(property, 'ArrowRight');
        else if (editor === 'options') openOptions(property);
        else if (editor === 'sound') { if (!openSound(property)) { deps.updateStatus('The sound library is unavailable.'); deps.cancel(); } }
        else if (editor === 'effects') openEffects(property === 'outsideEmitEffects' ? 'elevator_outside' : 'elevator');
        else if (editor === 'stops') openEffects('elevator_stops');
        else openTextEditor(property);
      } else {
        const row = rows[navigation.index];
        dispatchBuilderAction(row?.executor, selectedId ?? '', deps, {
          'builder.create': () => { if (draft) sendAuthoring({ action: 'create', draft }, 'add'); },
          'builder.delete': confirmDelete,
        });
      }
    }
  }

  function handleEdit(code: string, key: string, ctrlKey = false): void {
    if (!allowed()) return;
    if (!current()) { openList(); return; }
    fieldEditor.handle(code, key, ctrlKey);
  }

  function handleActionResult(message: DraftActionResult<IdKey>): void {
    const operation = requests.takeResult(message.requestId);
    if (!operation) return;
    const deferred = operation.kind === 'update' && !operation.property ? deferredAnnouncement : null;
    if (deferred) deferredAnnouncement = null;
    const inEditor = deps.state.ui.mode === modes.actions || deps.state.ui.mode === modes.edit;
    if (operation.session !== requests.session || !inEditor) { requests.clearSteps(); return; }
    if (!message.ok) {
      requests.clearSteps();
      if (!fieldEditor.reject(message.message, revision, operation.property ? propertyValue(operation.property) : undefined)) { deps.updateStatus(message.message); deps.cancel(); }
      return;
    }
    const ids: Partial<Record<IdKey, string>> = message;
    const createdId = ids[spec.idKey];
    if (operation.kind === 'update') {
      if ((operation.objectId ?? null) !== selectedId) { requests.clearSteps(); return; }
      if (operation.property) {
        fieldEditor.confirm(displayValue(operation.property), !!current() && propertyAtIndex() === operation.property);
      } else if (deferred && deps.state.ui.mode === modes.actions && entries()[navigation.index]?.id === deferred.rowId) deferred.announce();
      sendQueuedStep();
    } else if (operation.kind === 'add' && createdId) {
      selectedId = createdId;
      draft = null;
      navigation.reset();
      openActions(message.message);
      deps.confirm();
    } else if (operation.kind === 'delete') { openList(); deps.confirm(); }
  }

  function handleAuthoringResult(message: DraftAuthoringResult<Draft, IdKey>): void {
    if (message.requestId !== requests.pending?.requestId) return;
    const wasOpening = opening;
    opening = false;
    if (message.draft && message.fields) {
      projected = message.draft;
      fields = message.fields;
      revision = message.revision;
      if (!selectedId) draft = message.draft;
    }
    if (wasOpening) {
      requests.takeResult(message.requestId);
      navigation.reset();
      if (!message.ok || !message.draft || !message.fields) {
        deps.updateStatus(message.message); deps.cancel(); return;
      }
      openActions();
      return;
    }
    handleActionResult(message);
  }

  return {
    openList, handleList, handleActions, handleEdit, reset, reconcileWorld, handleActionResult, handleAuthoringResult,
    /** Whether this builder owns the given input mode's text buffer. */
    ownsTextEntry: (mode: GameMode) => mode === modes.edit,
    getEditingMaxLength: () => textLimit(),
    getTextEntry: (): MobileTextEntry => fieldEditor.getTextEntry()!,
  };
}
