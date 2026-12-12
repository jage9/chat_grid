import { createWallBuilderController } from './wallBuilderController';
import { setBuilderOrder } from './builderSort';
import { createWorldReadouts } from './worldReadouts';
import type { IncomingMessage } from '../network/protocol';
import { builderCategoryPresent } from './builderDefinitions';
import { createMenuCursor } from './menuCursor';
import type { GameState, StructurePreset, WallStructure } from '../state/gameState';
import type { OutgoingMessage } from '../network/protocol';
import type { OptionSelectorRequest } from './optionSelector';
import type { SoundPickerRequest } from './soundLibraryController';
import type { ConfirmationRequest } from './confirmationController';
import { createCheckpointController } from './checkpointController';
import { createRegionBuilderController } from './regionBuilderController';
import { createChannelBuilderController } from './channelBuilderController';
import { createDraftEntityBuilderController, elevatorBuilder, inclineBuilder, travelatorBuilder } from './draftEntityBuilderController';
import { createPlatformBuilderController } from './platformBuilderController';
import { createAmbianceBuilderController } from './ambianceBuilderController';
import type { AmbianceType } from '../state/gameState';
import type { EffectEditorLease } from './effectEditor';
import { dispatchContextAction, type InteractionExecutor } from './contextActionDispatcher';
import type { BuilderField } from '../state/builderCatalog';

type ActionResult = Extract<IncomingMessage, { type: 'context_action_result' }>;
type EditorOwner = { reset(): void; reconcile?: () => void };
type StructureEditor = EditorOwner & { openList(id?: string): void; enter(): void };

export type WorldBuilderDeps = {
  openEffects?: (id: string, back: () => void) => void | (() => void);
  openEnvironmentEffects?: (target: 'platform' | 'region' | 'elevator' | 'elevator_outside' | 'elevator_stops', id: string, back: () => void) => EffectEditorLease;
  editDoors?: (wall: WallStructure, back: () => void, doorId?: string) => void | (() => void);
  state: GameState;
  send: (message: OutgoingMessage) => void;
  runContextAction?: (targetId: string, executor: InteractionExecutor, onResult?: (result: ActionResult) => void) => void;
  updateStatus: (message: string) => void;
  announceMenuEntry: (menu: string, option: string) => void;
  blip: () => void;
  confirm: () => void;
  cancel: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, allowReplaceOnNextType?: boolean) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
  openOptionSelector: (request: OptionSelectorRequest) => void;
  openConfirmation: (request: ConfirmationRequest) => void;
  closeOptionSelector?: (request: OptionSelectorRequest) => boolean;
  closeConfirmation?: (request: ConfirmationRequest) => boolean;
  closeBuilderDoorSettings?: () => void;
  openSoundPicker?: (request: SoundPickerRequest) => boolean;
  closeSoundPicker?: (request: SoundPickerRequest) => boolean;
};

/** Route World Builder categories to their owning authoring controllers. */
export function createWorldBuilderController(deps: WorldBuilderDeps) {
  const navigation = createMenuCursor();
  const issueNavigation = createMenuCursor();
  let issueLines: string[] = [];
  // The nearest-first order for every builder list. It is refreshed when World Builder or a
  // category opens and after builder edits, never on movement; the newest request wins.
  const orderReadout = createWorldReadouts({ send: deps.send, context: () => deps.state.player.id ?? '' });
  const elevatorStops = new Map<string, string>();
  function refreshOrder(): void {
    // Lists re-sort on their next key and keep the selected entity.
    orderReadout.request('landmarks', result => setBuilderOrder(result.entries.map(entry => entry.id)));
  }
  let activeCategory: string | null = null;
  let activeEditor: EditorOwner | undefined;
  let closeOwnedPrompt: (() => boolean) | undefined;
  function openOptionSelector(request: OptionSelectorRequest): void {
    deps.openOptionSelector(request);
    closeOwnedPrompt = () => deps.closeOptionSelector?.(request) ?? false;
  }
  function openConfirmation(request: ConfirmationRequest): void {
    deps.openConfirmation(request);
    closeOwnedPrompt = () => deps.closeConfirmation?.(request) ?? false;
  }
  function openSoundPicker(request: SoundPickerRequest): boolean {
    if (!deps.openSoundPicker || !deps.state.session.serverCapabilities.includes('sound_library')) return false;
    if (!deps.openSoundPicker(request)) return false;
    closeOwnedPrompt = () => deps.closeSoundPicker?.(request) ?? false;
    return true;
  }
  const openEnvironmentEffects: WorldBuilderDeps['openEnvironmentEffects'] = deps.openEnvironmentEffects
    ? (target, id, back) => {
      const editor = deps.openEnvironmentEffects!(target, id, back);
      let released = false;
      const lease = Object.assign(() => {
        if (released) return;
        released = true;
        editor();
      }, { isActive: () => !released && editor.isActive() });
      closeOwnedPrompt = () => {
        if (!lease.isActive()) return false;
        lease();
        return true;
      };
      return lease;
    } : undefined;
  const childDeps = { ...deps, openOptionSelector, openConfirmation, openSoundPicker, openEnvironmentEffects };
  const walls = createWallBuilderController(childDeps, open);
  const checkpointController = createCheckpointController(childDeps, open);
  const regionBuilderController = createRegionBuilderController(childDeps, open);
  const channelBuilderController = createChannelBuilderController(childDeps, open);
  const travelators = createDraftEntityBuilderController(childDeps, open, travelatorBuilder);
  const inclines = createDraftEntityBuilderController(childDeps, open, inclineBuilder);
  const elevators = createDraftEntityBuilderController(childDeps, open, elevatorBuilder);
  const draftBuilders = [travelators, inclines, elevators];
  const platformBuilderController = createPlatformBuilderController(childDeps, open);
  const ambianceBuilderController = createAmbianceBuilderController({
    ...childDeps,
    onBackToRoot: () => open(),
  });

  const structures = new Map<string, StructureEditor>();
  structures.set('wall', {
    openList: walls.openList, enter: () => walls.handleWallList('Enter', 'Enter'),
    reset: () => { walls.reset(); deps.closeBuilderDoorSettings?.(); },
  });
  structures.set('ambiance', {
    openList: id => ambianceBuilderController.openList(id ?? null),
    enter: () => ambianceBuilderController.handleList('Enter', 'Enter'), reset: ambianceBuilderController.reset,
  });
  structures.set('region', {
    openList: id => regionBuilderController.openList(id ?? null),
    enter: () => regionBuilderController.handleList('Enter', 'Enter'),
    reset: regionBuilderController.reset, reconcile: regionBuilderController.reconcileWorld,
  });
  structures.set('channel', {
    openList: id => channelBuilderController.openList(id ?? null),
    enter: () => channelBuilderController.handleList('Enter', 'Enter'),
    reset: channelBuilderController.reset, reconcile: channelBuilderController.reconcileWorld,
  });
  structures.set('platform', {
    openList: platformBuilderController.openList, enter: () => platformBuilderController.handleList('Enter', 'Enter'),
    reset: platformBuilderController.reset, reconcile: platformBuilderController.reconcileWorld,
  });
  for (const [kind, editor] of [['travelator', travelators], ['incline', inclines], ['elevator', elevators]] as const) {
    structures.set(kind, { openList: editor.openList, enter: () => editor.handleList('Enter', 'Enter'), reset: editor.reset });
  }

  function issueEntries() { return issueLines.map((label, index) => ({ id: `${index}:${label}`, label })); }

  function rootActions() {
    return deps.state.session.builderCatalog.root ?? [];
  }

  /** Close an editor immediately when a pushed builder projection revokes its category. */
  function reconcileAccess(): void {
    const mode = deps.state.ui.mode;
    if (activeCategory && builderCategoryPresent(deps.state.session.builderCatalog, activeCategory)) {
      activeEditor?.reconcile?.();
      return;
    }
    if (!activeCategory && (mode !== 'worldBuilder' || rootActions().length)) return;
    const closedPrompt = closeOwnedPrompt?.();
    closeOwnedPrompt = undefined;
    activeEditor?.reset();
    activeEditor = undefined;
    activeCategory = null;
    if (!closedPrompt && !mode.startsWith('worldBuilder') && !mode.startsWith('checkpoint')
      && mode !== 'doorSettings' && mode !== 'doorSettingsEdit') return;
    deps.state.ui.mode = 'normal';
    deps.updateStatus('World Builder access changed.');
    deps.cancel();
  }

  function open(): void {
    activeCategory = null;
    activeEditor = undefined;
    closeOwnedPrompt = undefined;
    walls.reset();
    ambianceBuilderController.reset();
    if (!rootActions().length) {
      deps.updateStatus('World Builder permission required.');
      deps.cancel();
      return;
    }
    navigation.open(rootActions());
    deps.state.ui.mode = 'worldBuilder';
    refreshOrder();
    deps.announceMenuEntry('World Builder', rootActions()[navigation.index].label);
  }

  function unsupportedAction(): void {
    deps.updateStatus('This World Builder action needs a newer web app.');
    deps.cancel();
  }

  function runRootAdapter(row: BuilderField, adapter: string, data: Record<string, string>): boolean {
    if (adapter === 'builder.entity-list') {
      const editor = structures.get(data.kind);
      if (!editor) return false;
      activeCategory = row.id;
      activeEditor = editor;
      refreshOrder();
      editor.openList();
      return true;
    }
    if (adapter === 'builder.checkpoints') {
      activeCategory = row.id;
      activeEditor = { reset: checkpointController.reset, reconcile: checkpointController.reconcileAccess };
      checkpointController.open();
      return true;
    }
    if (adapter !== 'builder.sounds') return false;
    const opened = openSoundPicker({ title: 'Sound library', purpose: 'manage', onCancel: () => {
      activeCategory = null;
      closeOwnedPrompt = undefined;
      const selected = rootActions()[navigation.index];
      if (selected) deps.announceMenuEntry('World Builder', selected.label);
    } });
    if (opened) activeCategory = row.id;
    return opened;
  }

  function presentRootResult(row: BuilderField, result: ActionResult): void {
    if (!rootActions().some(action => action.id === row.id)) return;
    if (result.next && !runRootAdapter(row, result.next.adapter, result.next.data ?? {})) {
      unsupportedAction();
      return;
    }
    if (!result.readout) return;
    activeCategory = row.id;
    issueLines = result.readout.lines;
    issueNavigation.open(issueEntries());
    deps.state.ui.mode = 'worldBuilderIssues';
    deps.announceMenuEntry(result.readout.title, issueLines[0] ?? '');
  }

  function handleRoot(code: string, key: string): void {
    const rows = rootActions();
    const control = navigation.handle(code, key, rows, {
      label: row => row.label, tooltip: row => row.tooltip,
      updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'cancel') {
      deps.state.ui.mode = 'normal';
      deps.cancel();
      return;
    }
    if (control.type !== 'select') return;
    const row = rows[navigation.index];
    if (!row) return;
    dispatchContextAction(row.executor, {
      client: (adapter, data) => runRootAdapter(row, adapter, data),
      interaction: executor => {
        if (deps.runContextAction) deps.runContextAction(row.id, executor, result => presentRootResult(row, result));
        else unsupportedAction();
      },
      unsupported: unsupportedAction,
    });
  }

  /** Whether a landmark is still in the world; a door is checked on its wall. */
  function landmarkExists(kind: string, id: string, parent: string): boolean {
    const world = deps.state.world;
    const collections: Record<string, { has(id: string): boolean }> = {
      platform: world.platforms, region: world.regions, channel: world.channels, ambiance: world.ambiances, wall: world.structures,
      travelator: world.travelators, incline: world.inclines, elevator: world.elevators,
    };
    if (kind === 'door') return world.structures.get(parent)?.doors?.some(door => door.id === id) ?? false;
    return collections[kind]?.has(id) ?? false;
  }

  /**
   * Open one landmark's own editor, the way choosing it in its World Builder list does, with a
   * fresh nearest-first order behind it. A door opens its settings from its wall's door list.
   * Access and existence are rechecked now, so a stale entry never lands on Add or a neighbour.
   */
  function editLandmark(kind: string, id: string, parent = ''): 'opened' | 'denied' | 'missing' {
    const category = kind === 'door' ? 'wall' : kind;
    if (!rootActions().some(row => row.id === category)) return 'denied';
    const editor = structures.get(category);
    if (!editor || !landmarkExists(kind, id, parent)) return 'missing';
    activeCategory = category;
    activeEditor = editor;
    closeOwnedPrompt = undefined;
    walls.reset();
    ambianceBuilderController.reset();
    navigation.open(rootActions());
    navigation.reconcile(rootActions(), category);
    deps.state.ui.mode = 'worldBuilder';
    refreshOrder();
    if (kind === 'door') {
      walls.openList(parent);
      deps.editDoors?.(deps.state.world.structures.get(parent)!, () => walls.openList(parent), id);
      return 'opened';
    }
    editor.openList(id);
    editor.enter();
    return 'opened';
  }

  return {
    setPresets(_next: StructurePreset[]) {
      activeCategory = null;
      activeEditor = undefined;
      closeOwnedPrompt = undefined;
      platformBuilderController.reset();
      checkpointController.reset();
      walls.reset();
    },
    getEditingPropertyLabel: walls.getEditingPropertyLabel,
    getWallTextEntry: walls.getTextEntry,
    getEditingWallMaxLength: walls.getEditingMaxLength,
    setAmbianceTypes(next: AmbianceType[]) {
      ambianceBuilderController.setTypes(next);
    },
    open,
    editLandmark,
    openOptionSelector,
    openConfirmation,
    reconcileAccess,
    hasActions: () => rootActions().length > 0,
    get selectedRootId() { return navigation.selectedId; },
    handleRoot,
    /**
     * Refresh the order after a builder entity changes while World Builder is open. An
     * elevator's own upserts also carry its car's movement, so only a change of stops counts.
     */
    noteWorldChange(type: string, elevator?: { id: string; stops: unknown }): void {
      if (!/^(structure|ambiance|region|channel|platform|travelator|incline|elevator)_(upsert|remove)$/.test(type)) return;
      if (elevator) {
        const stops = JSON.stringify(elevator.stops);
        if (elevatorStops.get(elevator.id) === stops) return;
        elevatorStops.set(elevator.id, stops);
      }
      if (deps.state.ui.mode.startsWith('worldBuilder')) refreshOrder();
    },
    handleReadoutResult: orderReadout.handle,
    handleIssues(code: string, key: string) {
      if (code === 'Escape') {
        const category = activeCategory;
        activeCategory = null;
        deps.state.ui.mode = 'worldBuilder';
        navigation.reconcile(rootActions(), category ?? undefined);
        const row = rootActions()[navigation.index];
        if (row) deps.announceMenuEntry('World Builder', row.label);
        deps.cancel();
        return;
      }
      issueNavigation.handle(code, key, issueEntries(), {
        label: row => row.label, tooltip: row => row.label, updateStatus: deps.updateStatus, blip: deps.blip,
      });
    },
    handleCheckpointInput: checkpointController.handleInput,
    handleCheckpointResult: checkpointController.result,
    getCheckpointTextEntry: checkpointController.getTextEntry,
    getEditingCheckpointMaxLength: checkpointController.getEditingMaxLength,
    resetCheckpoints: checkpointController.reset,
    handlePreset: walls.handlePreset,
    handleDirection: walls.handleDirection,
    handleWallList: walls.handleWallList,
    reconcileWalls: walls.reconcileWalls,
    handleAuthoringResult(message: Extract<IncomingMessage, { type: 'builder_authoring_result' }>): boolean {
      return walls.handleAuthoringResult(message) || ambianceBuilderController.handleAuthoringResult(message);
    },
    reconcileAmbiances: ambianceBuilderController.reconcileWorld,
    reconcileRegions: regionBuilderController.reconcileWorld,
    reconcileChannels: channelBuilderController.reconcileWorld,
    handleChannelList: channelBuilderController.handleList,
    handleChannelActions: channelBuilderController.handleActions,
    handleChannelEdit: channelBuilderController.handleEdit,
    getChannelTextEntry: channelBuilderController.getTextEntry,
    getEditingChannelMaxLength: channelBuilderController.getEditingMaxLength,
    handleChannelActionResult: channelBuilderController.handleActionResult,
    handleWallActions: walls.handleWallActions,
    handlePropertyList: walls.handlePropertyList,
    handlePropertyEdit: walls.handlePropertyEdit,
    handleRegionList: regionBuilderController.handleList,
    travelators,
    inclines,
    elevators,
    /** The travelator, incline or elevator builder whose text editor owns this mode, if any. */
    draftTextEditor: (mode: GameMode) => draftBuilders.find((builder) => builder.ownsTextEntry(mode)),
    resetDraftEditors: () => { for (const builder of draftBuilders) builder.reset(); },
    reconcileDraftEditors: () => { for (const builder of draftBuilders) builder.reconcileWorld(); },
    handlePlatformList: platformBuilderController.handleList,
    handlePlatformActions: platformBuilderController.handleActions,
    handlePlatformEdit: platformBuilderController.handleEdit,
    handlePlatformActionResult: platformBuilderController.handleActionResult,
    resetPlatformEditor: platformBuilderController.reset,
    reconcilePlatforms: platformBuilderController.reconcileWorld,
    getEditingPlatformMaxLength: platformBuilderController.getEditingMaxLength,
    getPlatformTextEntry: platformBuilderController.getTextEntry,
    handleRegionActions: regionBuilderController.handleActions,
    handleRegionEdit: regionBuilderController.handleEdit,
    getRegionTextEntry: regionBuilderController.getTextEntry,
    getEditingRegionMaxLength: regionBuilderController.getEditingMaxLength,
    handleRegionActionResult: regionBuilderController.handleActionResult,
    handleAmbianceList: ambianceBuilderController.handleList,
    handleAmbianceActions: ambianceBuilderController.handleActions,
    handleAmbianceEdit: ambianceBuilderController.handleEdit,
    getEditingAmbiancePropertyLabel: ambianceBuilderController.getEditingPropertyLabel,
    getAmbianceTextEntry: ambianceBuilderController.getTextEntry,
    getEditingAmbianceMaxLength: ambianceBuilderController.getEditingMaxLength,
    handleActionResult: walls.handleActionResult,
    handleAmbianceActionResult(message: {
      ok: boolean;
      action: 'add' | 'resize' | 'slide' | 'update' | 'delete';
      message: string;
      ambianceId?: string | null;
      requestId?: string;
    }) {
      ambianceBuilderController.handleActionResult(message);
    },
  };
}
import type { GameMode } from '../state/interfaceState';
