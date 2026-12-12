import { createMenuCursor } from './menuCursor';
import { dispatchBuilderAction } from './builderAction';
import { createFieldEditorSession } from './fieldEditorSession';
import { createAuthoringRequests } from './authoringRequests';
import { builderCategoryPresent, builderField, builderListActions, builderRows, builderListEntry } from './builderDefinitions';
import type { BuilderField } from '../state/builderCatalog';
import type { BuilderListRow } from './builderDefinitions';
import { describePropertyHelp, formatPropertyRow, getPropertyOptions, formatPropertyValue, propertyOperation } from './propertyControls';
import type { AudioChannel } from '../state/gameState';
import type { RelativePropertyOperation } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';

type Action = 'name' | 'volume' | 'regionOutput' | 'region' | 'outside' | 'delete';


/** World Builder list and property editor for audio channels. */
export function createChannelBuilderController(deps: WorldBuilderDeps, onBack: () => void) {
  const navigation = createMenuCursor();
  let selectedId: string | null = null;
  const listNavigation = createMenuCursor();
  let channels: AudioChannel[] = [];
  let adding = false;
  let deleting = false;
  const channelRequests = createAuthoringRequests<Exclude<Action, 'delete'>>('channel');
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.confirm() : deps.cancel(), setReplace: deps.setReplaceTextOnNextType,
    text: deps.applyTextInputEdit, enter: () => { deps.state.ui.mode = 'worldBuilderChannelEdit'; } });
  type ChannelWrite = Extract<Parameters<WorldBuilderDeps['send']>[0], { type: `channel_${string}` }>;

  function sendChannel(packet: ChannelWrite): void {
    const kind = packet.type === 'channel_add' ? 'add' : packet.type === 'channel_delete' ? 'delete' : 'update';
    const requestId = channelRequests.begin(kind, 'channelId' in packet ? packet.channelId : null);
    deps.send({ ...packet, requestId });
  }

  function definition(id: string): BuilderField {
    return actionRows().find((row) => row.id === id) ?? builderField(deps.state.session.builderCatalog, 'channel', id)!;
  }

  function actionRows() {
    return (selectedId ? deps.state.world.channels.get(selectedId)?.editor?.fields ?? [] : builderRows(deps.state.session.builderCatalog, 'channel', 'existing')) as (BuilderField & { id: Action })[];
  }

  function setField(field: Exclude<Action, 'delete'>, value: string | number | boolean | undefined, expectedRevision = selectedId ? deps.state.world.channels.get(selectedId)?.editor?.revision : undefined, operation?: RelativePropertyOperation): boolean {
    if (!selectedId || !expectedRevision || channelRequests.pending) return false;
    const requestId = channelRequests.begin('update', selectedId, field);
    deps.send({ type: 'channel_update', channelId: selectedId, requestId, field,
      ...(operation ? { operation } : { value }), expectedRevision });
    return true;
  }

  function sendQueuedStep(): void {
    while (!channelRequests.pending && channelRequests.hasSteps) {
      const step = channelRequests.nextStep()!;
      const row = actionRows().find(row => row.id === step.property);
      if (!row) { channelRequests.discardProperty(step.property); continue; }
      const operation = propertyOperation(step.code, row);
      if (operation) { setField(step.property, undefined, undefined, operation); return; }
    }
  }

  function allowed(): boolean {
    if (builderCategoryPresent(deps.state.session.builderCatalog, 'channel')) {
      if (!deps.state.session.serverCapabilities.includes('builder_action_ids')) {
        fieldEditor.reset();
        deps.updateStatus('Update this server to edit audio channels.');
        deps.state.ui.mode = 'normal';
        deps.cancel();
        return false;
      }
      if (builderRows(deps.state.session.builderCatalog, 'channel', 'existing').length) return true;
      fieldEditor.reset();
      deps.state.ui.mode = 'normal';
      deps.updateStatus('Channel builder definitions are unavailable. Reconnect to update them.');
      deps.cancel();
      return false;
    }
    deps.state.ui.mode = 'normal';
    fieldEditor.reset();
    deps.updateStatus('World Builder permission required.');
    deps.cancel();
    return false;
  }

  function current(): AudioChannel | null {
    const channel = selectedId ? deps.state.world.channels.get(selectedId) : undefined;
    if (channel) return channel;
    openList(selectedId);
    deps.updateStatus('Channel no longer exists.');
    deps.cancel();
    return null;
  }

  function actionEntries(_channel: AudioChannel) {
    return actionRows().map((entry) => ({
      ...entry,
      label: entry.value !== undefined ? formatPropertyRow(entry.label, entry.displayValue ?? formatPropertyValue(entry.value, entry)) : entry.label,
    }));
  }

  function openActions(channel: AudioChannel, selectedField?: string): void {
    channelRequests.reset();
    fieldEditor.reset();
    selectedId = channel.id;
    refreshList(channel.id);
    const rows = actionEntries(channel);
    navigation.open(rows, selectedField);
    deps.state.ui.mode = 'worldBuilderChannelActions';
    deps.announceMenuEntry(channel.name, rows[navigation.index]?.label ?? 'No properties available.');
  }

  function refreshList(focusId = listNavigation.selectedId): void {
    channels = [...deps.state.world.channels.values()].sort((left, right) => left.name.localeCompare(right.name) || left.id.localeCompare(right.id));
    listNavigation.reconcile(listEntries(), focusId);
  }

  function listEntries(): BuilderListRow[] {
    return [
      ...builderListActions(deps.state.session.builderCatalog, 'channel'),
      ...channels.map(builderListEntry),
    ];
  }

  function openList(focusId: string | null = null): void {
    channelRequests.reset();
    fieldEditor.reset();
    if (!allowed()) return;
    if (focusId === null) listNavigation.reset();
    refreshList(focusId ?? undefined);
    adding = false;
    deleting = false;
    selectedId = null;
    deps.setReplaceTextOnNextType(false);
    deps.state.ui.mode = 'worldBuilderChannelList';
    deps.announceMenuEntry('Audio channels', listEntries()[listNavigation.index]?.label ?? 'No channels available.');
  }

  function reconcileWorld(): void {
    if (deps.state.ui.mode === 'worldBuilderChannelList') refreshList();
    else if (deps.state.ui.mode === 'worldBuilderChannelActions' || deps.state.ui.mode === 'worldBuilderChannelEdit') {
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
    else if (code === 'Escape') {
      channelRequests.reset();
      adding = false;
      onBack();
      deps.cancel();
    } else if (control.type === 'select' && !adding) {
      const selected = entries[listNavigation.index];
      if ('action' in selected) {
        dispatchBuilderAction(selected.action.executor, selected.action.id, deps, {
          'builder.add': () => {
            adding = true;
            sendChannel({ type: 'channel_add' });
          },
        });
        return;
      }
      const channel = deps.state.world.channels.get(selected.id);
      if (channel) openActions(channel);
    }
  }

  function handleActions(code: string, key: string): void {
    const editorSession = channelRequests.session;
    if (!allowed()) return;
    if (deleting) {
      if (code === 'Escape') { openList(selectedId); deps.cancel(); }
      return;
    }
    const channel = current();
    if (!channel) return;
    const entries = actionEntries(channel);
    navigation.reconcile(entries);
    if (!entries.length) { openList(); return; }
    const action: Action = entries[navigation.index].id;
    const row = entries[navigation.index];
    const operation = propertyOperation(code, row);
    if (operation && action !== 'delete') {
      if (channelRequests.pending) channelRequests.queueStep(action, code);
      else setField(action, undefined, undefined, operation);
      return;
    }
    handleMenu(code, key, entries, (entry) => {
      if (channelRequests.pending) return;
      let workflow = '';
      if (entry.executor) {
        dispatchBuilderAction(entry.executor, channel.id, deps, {
          'builder.delete': () => { workflow = 'delete'; },
        });
        if (!workflow) return;
      } else if (entry.context === 'existing' && (!entry.valueType || entry.valueType === 'action')) {
        dispatchBuilderAction(undefined, channel.id, deps, {});
        return;
      }
      if (entry.valueType === 'list' && entry.id !== 'delete') {
        const property = entry.id;
        const expectedRevision = channel.editor?.revision;
        fieldEditor.delegate<string>({ active: () => allowed() && !!current(),
          open: (onSelect, onCancel) => {
            const request = { title: definition(property).label, options: getPropertyOptions(definition(property)),
              selectedId: String(entry.value ?? ''),
              propertyHelp: () => describePropertyHelp(definition(property).label, definition(property), true), onSelect, onCancel };
            deps.openOptionSelector(request);
            return () => { deps.closeOptionSelector?.(request); };
          },
          select: value => {
            if (fieldEditor.submitChoice({ id: property, active: () => allowed(),
              submit: () => setField(property, value, expectedRevision) })) deps.state.ui.mode = 'worldBuilderChannelActions';
          },
          cancel: () => { const latest = current(); if (latest) openActions(latest, property); },
        });
      } else if (entry.id !== 'delete' && ['text', 'number'].includes(entry.valueType ?? '')) {
        const property = entry.id;
        fieldEditor.open({ id: property, label: definition(property).label, value: entry.value ?? '',
          revision: channel.editor?.revision, metadata: () => actionRows().find(row => row.id === property),
          active: () => allowed() && !!selectedId && deps.state.world.channels.has(selectedId),
          submit: (value, revision) => setField(property, value, revision),
          submitted: () => { deps.state.ui.mode = 'worldBuilderChannelActions'; },
          cancel: () => { deps.state.ui.mode = 'worldBuilderChannelActions'; navigation.reconcile(actionEntries(channel)); deps.updateStatus(actionEntries(channel)[navigation.index]?.label ?? 'No properties available.'); },
        });
      } else if (workflow === 'delete') {
        const expectedRevision = channel.editor?.revision;
        if (!expectedRevision) return;
        deps.openConfirmation({
          prompt: definition('delete').confirmation ?? definition('delete').label,
          onConfirm: () => {
            if (editorSession !== channelRequests.session) return;
            if (!allowed() || !current()) return;
            deleting = true;
            deps.state.ui.mode = 'worldBuilderChannelActions';
            sendChannel({ type: 'channel_delete', channelId: channel.id, expectedRevision });
          },
          onCancel: () => {
            if (editorSession !== channelRequests.session) return;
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
    reset: () => { channelRequests.reset(); fieldEditor.reset(); },
    openList, reconcileWorld, handleList, handleActions, handleEdit,
    handleActionResult(message: { ok: boolean; action: string; message: string; channelId?: string | null; requestId?: string | null }) {
      const operation = channelRequests.takeResult(message.requestId ?? undefined);
      if (!operation) return;
      if (operation.objectId && operation.objectId !== selectedId) return;
      const inEditor = deps.state.ui.mode === 'worldBuilderChannelActions' || deps.state.ui.mode === 'worldBuilderChannelEdit';
      if (operation.kind === 'add' ? deps.state.ui.mode !== 'worldBuilderChannelList' : !inEditor) return;
      const newer = channelRequests.operations.some((entry) => entry.objectId === operation.objectId
        && entry.property === operation.property && entry.sequence > operation.sequence);
      if (newer) return;
      const openAdded = message.action === 'add' && adding && deps.state.ui.mode === 'worldBuilderChannelList';
      if (message.action === 'add') adding = false;
      const returnAfterDelete = message.action === 'delete' && deleting
        && deps.state.ui.mode === 'worldBuilderChannelActions' && message.channelId === selectedId;
      if (message.action === 'delete') deleting = false;
      navigation.reconcile(actionRows());
      const selectedProperty = deps.state.ui.mode === 'worldBuilderChannelEdit' ? fieldEditor.field : actionRows()[navigation.index]?.id;
      if (message.ok && operation.kind === 'update' && operation.property && selectedProperty !== operation.property) {
        fieldEditor.accepted();
        deps.confirm();
        sendQueuedStep();
        return;
      }
      if (!message.ok) {
        channelRequests.clearSteps();
        if (!fieldEditor.reject(message.message, selectedId ? deps.state.world.channels.get(selectedId)?.editor?.revision : undefined,
          fieldEditor.field ? definition(fieldEditor.field)?.value : undefined)) { deps.updateStatus(message.message); deps.cancel(); }
        return;
      }
      fieldEditor.confirm(message.message);
      if (openAdded && message.channelId) {
        const channel = deps.state.world.channels.get(message.channelId);
        if (channel) openActions(channel);
      }
      if (returnAfterDelete) openList(selectedId);
      sendQueuedStep();
    },
  };
}
