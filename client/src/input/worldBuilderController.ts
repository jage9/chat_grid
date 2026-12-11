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
import { createDraftEntityBuilderController, elevatorBuilder, inclineBuilder, travelatorBuilder } from './draftEntityBuilderController';
import { createPlatformBuilderController } from './platformBuilderController';
import { createAmbianceBuilderController } from './ambianceBuilderController';
import type { AmbianceType } from '../state/gameState';
import type { EffectEditorLease } from './effectEditor';

type MenuEntry<T extends string = string> = { id: T; label: string; tooltip?: string };

export type WorldBuilderDeps = {
  openEffects?: (id: string, back: () => void) => void | (() => void);
  openEnvironmentEffects?: (target: 'platform' | 'region' | 'elevator' | 'elevator_outside' | 'elevator_stops', id: string, back: () => void) => EffectEditorLease;
  editDoors?: (wall: WallStructure, back: () => void, doorId?: string) => void | (() => void);
  state: GameState;
  send: (message: OutgoingMessage) => void;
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

const supportedRoots = new Set(['wall', 'ambiance', 'region', 'checkpoints', 'travelator', 'incline', 'elevator', 'platform', 'sounds', 'worldIssues']);
/** Route World Builder categories to their owning authoring controllers. */
export function createWorldBuilderController(deps: WorldBuilderDeps) {
  const navigation = createMenuCursor();
  const issueNavigation = createMenuCursor();
  let issueLines: string[] = [];
  const issueReadout = createWorldReadouts({ send: deps.send, context: () => `${deps.state.ui.mode}:${deps.state.player.id}` });
  // The nearest-first order for every builder list. It is refreshed when World Builder or a
  // category opens and after builder edits, never on movement; the newest request wins.
  const orderReadout = createWorldReadouts({ send: deps.send, context: () => deps.state.player.id ?? '' });
  const elevatorStops = new Map<string, string>();
  function refreshOrder(): void {
    // Lists re-sort on their next key and keep the selected entity.
    orderReadout.request('landmarks', result => setBuilderOrder(result.entries.map(entry => entry.id)));
  }
  let activeCategory: string | null = null;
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
  const travelators = createDraftEntityBuilderController(childDeps, open, travelatorBuilder);
  const inclines = createDraftEntityBuilderController(childDeps, open, inclineBuilder);
  const elevators = createDraftEntityBuilderController(childDeps, open, elevatorBuilder);
  const draftBuilders = [travelators, inclines, elevators];
  const platformBuilderController = createPlatformBuilderController(childDeps, open);
  const ambianceBuilderController = createAmbianceBuilderController({
    ...childDeps,
    onBackToRoot: () => open(),
  });

  function issueEntries() { return issueLines.map((label, index) => ({ id: `${index}:${label}`, label })); }

  function rootActions() {
    return (deps.state.session.builderCatalog.root ?? []).filter(entry => supportedRoots.has(entry.id));
  }

  /** Close an editor immediately when a pushed builder projection revokes its category. */
  function reconcileAccess(): void {
    const mode = deps.state.ui.mode;
    if (activeCategory && builderCategoryPresent(deps.state.session.builderCatalog, activeCategory)) {
      if (activeCategory === 'checkpoints') checkpointController.reconcileAccess();
      if (activeCategory === 'platform') platformBuilderController.reconcileWorld();
      if (activeCategory === 'region') regionBuilderController.reconcileWorld();
      return;
    }
    if (!activeCategory && (mode !== 'worldBuilder' || rootActions().length)) return;
    const closedPrompt = closeOwnedPrompt?.();
    closeOwnedPrompt = undefined;
    switch (activeCategory) {
      case 'wall':
        walls.reset();
        deps.closeBuilderDoorSettings?.();
        break;
      case 'ambiance': ambianceBuilderController.reset(); break;
      case 'region': regionBuilderController.reset(); break;
      case 'travelator': travelators.reset(); break;
      case 'incline': inclines.reset(); break;
      case 'elevator': elevators.reset(); break;
      case 'platform': platformBuilderController.reset(); break;
      case 'checkpoints': checkpointController.reset(); break;
    }
    activeCategory = null;
    if (!closedPrompt && !mode.startsWith('worldBuilder') && !mode.startsWith('checkpoint')
      && mode !== 'doorSettings' && mode !== 'doorSettingsEdit') return;
    deps.state.ui.mode = 'normal';
    deps.updateStatus('World Builder access changed.');
    deps.cancel();
  }

  function open(): void {
    activeCategory = null;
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
    } else if (control.type === 'cancel') {
      onCancel();
      deps.cancel();
    }
  }

  function handleRoot(code: string, key: string): void {
    navigation.reconcile(rootActions());
    handleList(code, key, rootActions(), (entry) => {
      activeCategory = entry;
      if (entry === 'worldIssues') {
        issueLines = [];
        issueNavigation.reset();
        deps.state.ui.mode = 'worldBuilderIssues';
        issueReadout.request('worldIssues', result => {
          issueLines = result.issues?.length ? result.issues : [result.text];
          issueNavigation.open(issueEntries());
          deps.announceMenuEntry(rootActions().find(row => row.id === entry)!.label, issueLines[0]);
        });
        return;
      }
      if (entry === 'checkpoints') { checkpointController.open(); return; }
      if (entry === 'sounds') {
        openSoundPicker({ title: 'Sound library', purpose: 'manage', onCancel: () => {
          activeCategory = null;
          closeOwnedPrompt = undefined;
          deps.announceMenuEntry('World Builder', rootActions()[navigation.index].label);
        } });
        return;
      }
      refreshOrder();
      openStructureList(entry);
    }, 'World Builder', () => { deps.state.ui.mode = 'normal'; });
  }

  /** Open one structure kind's list, optionally on one of its entities. */
  function openStructureList(kind: string, focusId?: string): void {
    if (kind === 'travelator') travelators.openList(focusId);
    else if (kind === 'incline') inclines.openList(focusId);
    else if (kind === 'elevator') elevators.openList(focusId);
    else if (kind === 'platform') platformBuilderController.openList(focusId);
    else if (kind === 'region') regionBuilderController.openList(focusId ?? null);
    else if (kind === 'ambiance') ambianceBuilderController.openList(focusId ?? null);
    else if (kind === 'wall') walls.openList(focusId);
  }

  /** Whether a landmark is still in the world; a door is checked on its wall. */
  function landmarkExists(kind: string, id: string, parent: string): boolean {
    const world = deps.state.world;
    const collections: Record<string, { has(id: string): boolean }> = {
      platform: world.platforms, region: world.regions, ambiance: world.ambiances, wall: world.structures,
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
    if (!landmarkExists(kind, id, parent)) return 'missing';
    activeCategory = category;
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
    openStructureList(kind, id);
    // Choose it in its list: the same inspect and screens as pressing Enter there.
    const lists: Record<string, (code: string, key: string) => void> = {
      wall: walls.handleWallList, region: regionBuilderController.handleList, ambiance: ambianceBuilderController.handleList,
      platform: platformBuilderController.handleList, travelator: travelators.handleList, incline: inclines.handleList,
      elevator: elevators.handleList,
    };
    lists[kind]?.('Enter', 'Enter');
    return 'opened';
  }

  return {
    setPresets(_next: StructurePreset[]) {
      activeCategory = null;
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
    handleRoot,
    /**
     * Refresh the order after a builder entity changes while World Builder is open. An
     * elevator's own upserts also carry its car's movement, so only a change of stops counts.
     */
    noteWorldChange(type: string, elevator?: { id: string; stops: unknown }): void {
      if (!/^(structure|ambiance|region|platform|travelator|incline|elevator)_(upsert|remove)$/.test(type)) return;
      if (elevator) {
        const stops = JSON.stringify(elevator.stops);
        if (elevatorStops.get(elevator.id) === stops) return;
        elevatorStops.set(elevator.id, stops);
      }
      if (deps.state.ui.mode.startsWith('worldBuilder')) refreshOrder();
    },
    handleReadoutResult: (result: Parameters<typeof issueReadout.handle>[0]) => {
      issueReadout.handle(result);
      orderReadout.handle(result);
    },
    handleIssues(code: string, key: string) {
      if (code === 'Escape') {
        issueReadout.reset();
        orderReadout.reset();
        activeCategory = null;
        deps.state.ui.mode = 'worldBuilder';
        navigation.reconcile(rootActions(), 'worldIssues');
        deps.announceMenuEntry('World Builder', rootActions()[navigation.index].label);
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
