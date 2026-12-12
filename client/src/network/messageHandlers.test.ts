import { ItemSelection } from '../items/itemSelection';
import { createItemPropertyEditor } from '../items/itemPropertyEditor';
import { incomingMessageSchema, type IncomingMessage } from './protocol';
import readouts from '../state/fixtures/worldReadouts.json';
import accessCases from '../input/commandAccess.fixture.json';
import movementSounds from '../audio/movementSounds.fixture.json';
import voiceAcoustics from '../state/fixtures/voiceAcoustics.json';
import transientAcoustics from '../state/fixtures/transientAcoustics.json';
import { EnvironmentProfiles } from '../audio/environmentProfiles';
import { runGridCommand } from '../input/mainModeCommands';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type WallStructure, type WorldItem } from '../state/gameState';
import { createOnMessageHandler } from './messageHandlers';
import { bindSessionMenuAccess } from '../input/sessionMenuAccess';
import { createInteractionBehavior } from '../items/types/interactionBehavior';
import { ItemBehaviorRegistry } from '../items/types/behaviorRegistry';
import { createElevatorControls, createElevatorMessages } from '../elevators/elevatorControls';
import { itemBehaviorPlugin as pianoPlugin } from '../items/types/piano/plugin';
import type { ItemBehaviorDeps } from '../items/types/runtimeShared';
import { createOptionSelector } from '../input/optionSelector';
import destinations from '../elevators/destinations.fixture.json';

function setupRemoteMovement(overrides: Partial<Parameters<typeof createOnMessageHandler>[0]> & Pick<Parameters<typeof createItemPropertyEditor>[0], 'formatItemPropertyEcho'> = {}) {
  const state = Object.assign(createInitialState(), { selection: new ItemSelection() });
  state.player.identify('self');
  state.player.applyPosition({ ...state.player.snapshot, acousticZoneId: 'elevator:car-1' });
  state.world.upsert('peers', {
    id: 'peer-1',
    nickname: 'Other user',
    x: 4,
    y: 4,
    z: 0,
    facingDeg: 0,
    acousticZoneId: 'floor:0',
  });
  const playWorldSound = vi.fn();
  const playSample = vi.fn();
  const updateStatus = vi.fn();
  const pushChatMessage = vi.fn();
  const audioUiConfirm = vi.fn();
  const audioUiCancel = vi.fn();
  const announceMenuEntry = vi.fn();
  const choices = createOptionSelector({ state: state.ui, announceMenuEntry, updateStatus,
    blip: vi.fn(), cancel: audioUiCancel });
  const refreshAudioSubscriptions = overrides.refreshAudioSubscriptions ?? vi.fn();
  const registry = new ItemBehaviorRegistry({
    state, updateStatus, signalingSend: vi.fn(),
    audio: { sfxUiBlip: audioUiConfirm, sfxUiCancel: audioUiCancel, registerSpatialUpdater: () => () => {} },
    refreshItemAudio: () => refreshAudioSubscriptions(true),
  } as unknown as ItemBehaviorDeps, [pianoPlugin]);
  const elevatorSend = vi.fn();
  const elevatorControls = createElevatorControls({ state, choose: choices.open, closeChoice: choices.close,
    refreshChoice: choices.refresh, send: elevatorSend, updateStatus });
  state.world.subscribe(change => { if (change.kind === 'replace' || change.collection === 'elevators') elevatorControls.reconcile(); });
  const handleElevatorMessage = createElevatorMessages({ state, controls: elevatorControls, updateStatus, pushChatMessage,
    cancel: audioUiCancel, refreshAudio: () => Promise.resolve(refreshAudioSubscriptions(true)) });
  bindSessionMenuAccess(state.session, state.ui, reason => { updateStatus(reason); audioUiCancel(); });
  const handleLocalPosition = vi.fn();
  const handleMovementLanding = vi.fn();
  const handleLocationArrival = vi.fn();
  const propertySend = vi.fn();
  const propertyEditor = createItemPropertyEditor({
    selection: state.selection, state, signalingSend: propertySend,
    formatItemPropertyEcho: overrides.formatItemPropertyEcho,
    getItemPropertyValue: (item, key) => key === 'title' ? item.title : String(item.params[key]),
    itemPropertyLabel: (_item, key) => key, isItemPropertyEditable: () => true,
    getItemPropertyOptionValues: () => undefined, openOptionSelector: vi.fn(),
    describeItemPropertyHelp: () => '', getItemPropertyMetadata: () => ({ valueType: 'number', range: { min: 0, max: 100, step: 5 } }),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    updateStatus, sfxUiCancel: audioUiCancel, sfxUiBlip: vi.fn(),
  });
  state.world.subscribe(change => {
    if (change.kind === 'replace') { state.selection.reset(); propertyEditor.reset(); }
    else if (change.collection === 'items') {
      if (change.current) propertyEditor.handleItemChange(change.previous, change.current);
      propertyEditor.reconcile();
    }
  });
  const peerManager = {
    ensurePeer: vi.fn(),
    setPeerNickname: vi.fn(),
  };
  const provided = {
    environmentProfiles: undefined,
    playLocalWorldSound: undefined,
    refreshAudioSubscriptions,
    handleItemBehaviorIncomingMessage: (message: IncomingMessage) => registry.onIncomingMessage(message),
    handleElevatorMessage,
    handleItemActionResultStatus: (message: Extract<IncomingMessage, { type: 'item_action_result' }>) =>
      propertyEditor.handleActionResult(message) || registry.onActionResultStatus(message),
    handleLocalPosition,
    handleMovementLanding,
    handleLocationArrival,
    state,
    peerManager,
    playWorldSound,
    playSample,
    resolveIncomingSoundUrl: (url: string) => url,
    PRIVATE_SOUND_URL: '/sounds/private.ogg',
    updateStatus,
    pushChatMessage,
    audioUiConfirm,
    audioUiCancel,
    getItemById: (id: string) => state.world.items.get(id),
    ...overrides,
  };
  const deps = new Proxy(provided, {
    get(target, property, receiver) {
      return Reflect.has(target, property) ? Reflect.get(target, property, receiver) : vi.fn();
    },
  }) as unknown as Parameters<typeof createOnMessageHandler>[0];

  return {
    handleLocalPosition,
    handleMovementLanding,
    handleLocationArrival,
    deps,
    handler: createOnMessageHandler(deps),
    playWorldSound,
    playSample,
    updateStatus,
    pushChatMessage,
    audioUiConfirm,
    audioUiCancel,
    propertyEditor, propertySend,
    announceMenuEntry,
    state,
    peerManager,
    registry,
    elevatorControls, elevatorSend,
  };
}

it('passes the complete voice acoustic snapshot to the voice presentation', async () => {
  const setVoiceAcoustics = vi.fn();
  const { handler } = setupRemoteMovement({ setVoiceAcoustics });
  const packet = incomingMessageSchema.parse(voiceAcoustics.curtain);
  await handler(packet);
  expect(setVoiceAcoustics).toHaveBeenCalledWith(packet);
});

it('passes continuous world acoustic deltas through the normal protocol handler', async () => {
  const setWorldAcoustics = vi.fn();
  const { handler } = setupRemoteMovement({ setWorldAcoustics });
  const packet = incomingMessageSchema.parse({ type: 'world_acoustics', reset: true, removedIds: [], upserts: [{
    id: 'item:radio:emit', x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 0, lowpassHz: 800, barriers: [],
  }] });
  await handler(packet);
  expect(setWorldAcoustics).toHaveBeenCalledWith(packet);
});

it('routes the server zero-transmission fixture and claim denials through normal controls', async () => {
  const playWorldSound = vi.fn();
  const handleWorldSoundInterest = vi.fn();
  const { handler } = setupRemoteMovement({ playWorldSound, handleWorldSoundInterest });
  const packet = incomingMessageSchema.parse(transientAcoustics);
  await handler(packet);
  expect(playWorldSound).toHaveBeenCalledWith(transientAcoustics.sound, packet);
  const denied = incomingMessageSchema.parse({ type: 'world_sound_interest_result', playbackId: 'one', action: 'begin', accepted: false });
  await handler(denied);
  expect(handleWorldSoundInterest).toHaveBeenCalledWith(denied);
});

it('updates environment profiles by committed identity and preserves actor-local environment metadata', async () => {
  const environmentProfiles = new EnvironmentProfiles();
  const playLocalWorldSound = vi.fn();
  const { handler } = setupRemoteMovement({ environmentProfiles, playLocalWorldSound });
  const effects = [{ effect: 'reverb', value: 50, amount: 50, bypass: false }];
  await handler(incomingMessageSchema.parse({ type: 'region_upsert', region: { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 0, startY: 0, endX: 5, endY: 5, effects, environmentPriority: 3 } }));
  expect(environmentProfiles.get('region:room')?.effects).toEqual(effects);
  const feedback = incomingMessageSchema.parse({ ...movementSounds.step, sourceEnvironmentId: 'region:room', listenerEnvironmentId: 'region:room' });
  await handler(feedback);
  expect(playLocalWorldSound).toHaveBeenCalledWith(movementSounds.step.sound, expect.objectContaining({ sourceEnvironmentId: 'region:room', listenerEnvironmentId: 'region:room' }));
  await handler(incomingMessageSchema.parse({ type: 'region_remove', regionId: 'room' }));
  expect(environmentProfiles.get('region:room')).toBeUndefined();
});

it('refreshes active sound references against the new library while stationary', async () => {
  let url = '/original.ogg';
  const active: string[] = [];
  const { handler } = setupRemoteMovement({
    setSoundLibrary: sounds => { url = sounds[0].url!; },
    refreshAudioSubscriptions: async () => { active.push(url); },
  });
  await handler(incomingMessageSchema.parse({ type: 'sound_library_update', sounds: [
    { id: 'rain', name: 'Rain', source: 'builtin', kind: 'recording', url: '/replacement.ogg' },
  ] }));
  expect(active).toEqual(['/replacement.ogg']);
});

it('preloads the grid chosen footstep recordings only once the world snapshot arrives', async () => {
  const preloadFootsteps = vi.fn();
  const setSoundLibrary = vi.fn();
  const element = { classList: { add: vi.fn(), remove: vi.fn() }, focus: vi.fn() };
  const { handler } = setupRemoteMovement({
    preloadFootsteps,
    setSoundLibrary,
    getWorldGridSize: () => 41,
    dom: {
      connectButton: element, disconnectButton: element, focusGridButton: element,
      canvas: element, instructions: element,
    } as unknown as Parameters<typeof createOnMessageHandler>[0]['dom'],
  });
  const welcome = {
    type: 'welcome',
    id: 'self',
    player: { id: 'self', nickname: 'Walker', x: 2, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' },
    users: [],
    worldConfig: {
      gridSize: 41,
      floors: [{ id: 'ground', name: 'Ground floor', z: 0 }],
      soundLibrary: [{ id: 'rain', name: 'Rain', source: 'builtin', kind: 'recording', url: '/sounds/rain.ogg' }],
      footstepSets: [
        { id: 'default', title: 'Default', urls: ['/sounds/steps/default/step-1.ogg'] },
        { id: 'bridge', title: 'Bridge', urls: ['/sounds/steps/bridge/step-1.ogg'] },
      ],
    },
  };
  await handler(incomingMessageSchema.parse({ ...welcome, preflight: true }));
  expect(preloadFootsteps).not.toHaveBeenCalled();
  expect(setSoundLibrary).not.toHaveBeenCalled();
  await handler(incomingMessageSchema.parse(welcome));
  expect(preloadFootsteps).toHaveBeenCalledExactlyOnceWith([
    '/sounds/steps/default/step-1.ogg',
    '/sounds/steps/bridge/step-1.ogg',
  ]);
  expect(setSoundLibrary).toHaveBeenCalledExactlyOnceWith(welcome.worldConfig.soundLibrary);
});

it.each([readouts.crossElevationItems[0], { id: 'radio', x: 0, y: 0, z: 0, description: readouts.westAndBelow }])(
  'speaks the located item across elevations using the grid result even without a cached item', async ({ id, x, y, z, description }) => {
    const { deps, updateStatus, audioUiCancel } = setupRemoteMovement();
    const playLocateToneAt = vi.fn();
    const handler = createOnMessageHandler({ ...deps, playLocateToneAt, updateStatus, audioUiCancel });
    await handler(incomingMessageSchema.parse({ type: 'locate_result', kind: 'item', target: { id, x, y, z, description } }));
    expect(playLocateToneAt).toHaveBeenCalledWith(expect.objectContaining({ x, y, z }));
    expect(updateStatus).toHaveBeenCalledWith(description);
    expect(audioUiCancel).not.toHaveBeenCalled();
  });

it('locates a user on the precise step while keeping the grid description', async () => {
  const playLocateToneAt = vi.fn();
  const { handler, updateStatus } = setupRemoteMovement({ playLocateToneAt });
  await handler(incomingMessageSchema.parse({ type: 'locate_result', kind: 'user', target: {
    id: 'walker', x: 5, y: 10, z: 0, position: { x: 5.5, y: 10, z: 0.5 }, description: 'Walker, uphill',
  } }));
  expect(playLocateToneAt).toHaveBeenCalledExactlyOnceWith({ x: 5.5, y: 10, z: 0.5 });
  expect(updateStatus).toHaveBeenCalledWith('Walker, uphill');
});

it('leaves gameplay and world state untouched by version preflight', async () => {
  const { handler, state } = setupRemoteMovement();
  const peers = new Map(state.world.peers);
  await handler(incomingMessageSchema.parse({
    type: 'welcome', preflight: true, id: 'joining', users: [],
    player: { id: 'joining', nickname: 'Joining', x: 9, y: 8, z: 40, facingDeg: 90, acousticZoneId: 'floor:40' },
    serverInfo: { instanceId: 'grid', serverVersion: '0.2.5' },
  }));
  expect(state.session.running).toBe(false);
  expect(state.player.id).toBe('self');
  expect(state.world.peers).toEqual(peers);
});

it('uses live grants for direct commands and dismisses an add menu when eligibility changes', async () => {
  const { handler, state, updateStatus } = setupRemoteMovement();
  const run = vi.fn();
  const denied = vi.fn();
  const add = () => runGridCommand(state.session.commandAccess, 'addItem', run, denied);
  add();
  expect(denied).toHaveBeenCalledOnce();
  await handler(incomingMessageSchema.parse({ type: 'command_access', commandAccess: accessCases.granted }));
  add();
  expect(run).toHaveBeenCalledOnce();
  state.ui.mode = 'addItem';
  await handler(incomingMessageSchema.parse({ type: 'command_access', commandAccess: accessCases.atQuota }));
  expect(state.ui.mode).toBe('normal');
  expect(updateStatus).toHaveBeenCalledExactlyOnceWith(accessCases.atQuota.addItem);
  add();
  expect(denied).toHaveBeenLastCalledWith(accessCases.atQuota.addItem);
  await handler(incomingMessageSchema.parse({ type: 'auth_permissions', voiceSendAllowed: false, role: 'guest', commandAccess: accessCases.revoked }));
  add();
  expect(denied).toHaveBeenLastCalledWith(accessCases.revoked.addItem);
  expect(run).toHaveBeenCalledOnce();
});

it('updates pushed door choices quietly before any menu is opened', async () => {
  const test = setupRemoteMovement();
  const target = { structureId: 'wall', doorId: 'door', revision: 2, direction: 'north',
    label: 'Studio, north', discoveryLabel: 'Door north (Studio)', secondaryLabel: 'Unlock Studio, north' };
  const elevator = { elevatorId: 'car', label: 'Lift', secondaryLabel: 'Status of Lift' };
  await test.handler({ type: 'door_actions', targets: [target], elevators: [elevator] });
  expect(test.state.session.doorActions).toEqual([target]);
  expect(test.state.session.elevatorActions).toEqual([elevator]);
  await test.handler({ type: 'door_actions', targets: [], elevators: [] });
  expect(test.state.session.doorActions).toEqual([]);
  expect(test.state.session.elevatorActions).toEqual([]);
  expect(test.updateStatus).not.toHaveBeenCalled();
});

it('dispatches a replaced session without treating it as ordinary chat or a reconnect status', async () => {
  const handleSessionReplaced = vi.fn();
  const handler = createOnMessageHandler({ handleSessionReplaced } as unknown as Parameters<typeof createOnMessageHandler>[0]);
  const packet = incomingMessageSchema.parse({ type: 'session_replaced', message: 'You were signed out because this account logged in elsewhere.' });
  await handler(packet);
  expect(handleSessionReplaced).toHaveBeenCalledExactlyOnceWith(packet);
});

describe('other elevator passengers', () => {
  it('presents server notices once and does not infer a duplicate from movement', async () => {
    const { handler, pushChatMessage } = setupRemoteMovement();
    const position = { type: 'update_position' as const, id: 'peer-1', x: 4, y: 4, z: 40, facingDeg: 0 as const };
    await handler({ ...position, acousticZoneId: 'elevator:car-1' });
    const notice = { type: 'elevator_passenger', elevatorId: 'car-1', playerId: 'peer-1', event: 'entered', message: 'Other user entered West lift.' };
    await handler(incomingMessageSchema.parse(notice));
    await handler({ ...position, z: 0, acousticZoneId: 'floor:0' });
    await handler(incomingMessageSchema.parse({ ...notice, event: 'left', message: 'Other user left West lift.' }));
    expect(pushChatMessage.mock.calls).toEqual([['Other user entered West lift.'], ['Other user left West lift.']]);
  });
});

describe('carried items', () => {
  it('move with their carrier from its position, endpoints included', async () => {
    const { handler, state } = setupRemoteMovement();
    const base = { type: 'widget', title: 'Box', z: 0, version: 1, createdAt: 1, updatedAt: 1, createdBy: 'o', updatedBy: 'o',
      params: {}, capabilities: [], occupiedOffsets: [] };
    state.world.upsert('items', { ...base, id: 'held', x: 1, y: 1, endX: 2, carrierId: 'peer-1' } as WorldItem);
    state.world.upsert('items', { ...base, id: 'mine', x: 1, y: 1, carrierId: 'self' } as WorldItem);
    state.world.upsert('items', { ...base, id: 'ground', x: 1, y: 1 } as WorldItem);
    await handler({ type: 'update_position', id: 'peer-1', x: 4, y: 5, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' });
    expect(state.world.items.get('held')).toMatchObject({ x: 4, y: 5, endX: 5 });
    expect(state.world.items.get('mine')).toMatchObject({ x: 1, y: 1 });
    expect(state.world.items.get('ground')).toMatchObject({ x: 1, y: 1 });
    await handler({ type: 'update_position', id: 'self', x: 7, y: 7, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' });
    expect(state.world.items.get('mine')).toMatchObject({ x: 7, y: 7 });
  });
});

describe('travelator position audio', () => {
  it('renders the shared server recordings with centered actor feedback and spatial peer output', async () => {
    const { handler, playSample, playWorldSound } = setupRemoteMovement();
    await handler(incomingMessageSchema.parse({ ...movementSounds.step, playbackId: 'actor-step', acousticAdmission: 'denied' }));
    expect(playSample).toHaveBeenCalledWith(movementSounds.step.sound, movementSounds.step.gain);
    await handler(incomingMessageSchema.parse({...movementSounds.entrance,actorId:'peer-1'}));
    expect(playWorldSound).toHaveBeenCalledWith(movementSounds.entrance.sound,expect.objectContaining({x:3,gain:movementSounds.entrance.gain}));
  });
  it('presents a confirmed walking landing once and ignores unmarked corrections', async () => {
    const { handler, handleMovementLanding, state } = setupRemoteMovement();
    const previous = { x: state.player.x, y: state.player.y, z: state.player.z };
    const packet = { type: 'update_position', id: 'self', x: previous.x + 1,
      y: previous.y, z: previous.z, facingDeg: 0, acousticZoneId: 'floor:0' };
    await handler(incomingMessageSchema.parse(packet));
    expect(handleMovementLanding).not.toHaveBeenCalled();
    const accepted = { ...packet, x: previous.x + 2, movement: 'walk' };
    await handler(incomingMessageSchema.parse(accepted));
    await handler(incomingMessageSchema.parse(accepted));
    expect(handleMovementLanding).toHaveBeenCalledExactlyOnceWith('walk');
  });

  it('presents an automatic local landing only after canonical state changes', async () => {
    const { handler, handleMovementLanding, state } = setupRemoteMovement();
    state.player.applyPosition({ ...state.player.snapshot, x: 3 });
    state.player.applyPosition({ ...state.player.snapshot, y: 4 });
    state.player.applyPosition({ ...state.player.snapshot, acousticZoneId: 'floor:0' });
    const packet = incomingMessageSchema.parse({ type: 'update_position', id: 'self', x: 4, y: 4, z: 0,
      facingDeg: 0, acousticZoneId: 'floor:0', travelatorId: 'belt', ridingTravelatorId: 'belt', movement: 'travelator' });
    handleMovementLanding.mockImplementation(() => {
      expect(state.player.x).toBe(4);
      expect(state.player.ridingTravelatorId).toBe('belt');
    });
    await handler(packet);
    await handler(packet);
    expect(handleMovementLanding).toHaveBeenCalledExactlyOnceWith('travelator');
  });

  it('renders a step and both discovery cues from their respective grid events', async () => {
    const { handler, handleMovementLanding, handleLocationArrival, state } = setupRemoteMovement();
    state.player.applyPosition({ ...state.player.snapshot, x: 0 });
    const position = { type: 'update_position', id: 'self', x: 1, y: 1, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' };
    await handler(incomingMessageSchema.parse({ ...position, movement: 'walk' }));
    expect(handleLocationArrival).not.toHaveBeenCalled();
    await handler(incomingMessageSchema.parse(readouts.arrival));
    await handler(incomingMessageSchema.parse(position));
    expect(handleMovementLanding).toHaveBeenCalledExactlyOnceWith('walk');
    expect(handleLocationArrival).toHaveBeenCalledExactlyOnceWith(readouts.arrival);
  });

  it('presents the canonical arrival only at its matching position and cabin', async () => {
    const { handler, handleLocationArrival, state } = setupRemoteMovement();
    await handler(incomingMessageSchema.parse(readouts.arrival));
    expect(handleLocationArrival).not.toHaveBeenCalled();
    state.player.applyPosition({ ...state.player.snapshot, x: 1 }); state.player.applyPosition({ ...state.player.snapshot, y: 1 }); state.player.applyPosition({ ...state.player.snapshot, z: 0 });
    state.player.applyPosition({ ...state.player.snapshot, acousticZoneId: 'floor:0' });
    await handler(incomingMessageSchema.parse(readouts.arrival));
    expect(handleLocationArrival).toHaveBeenCalledExactlyOnceWith(readouts.arrival);
    state.player.applyPosition({ ...state.player.snapshot, acousticZoneId: 'elevator:car' });
    await handler(incomingMessageSchema.parse(readouts.arrival));
    expect(handleLocationArrival).toHaveBeenCalledOnce();
  });

  it('retains canonical peer boarding changes even without movement', async () => {
    const { handler, state, playWorldSound } = setupRemoteMovement();
    const packet = { type: 'update_position', id: 'peer-1', x: 4, y: 4, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' };
    await handler(incomingMessageSchema.parse({ ...packet, ridingTravelatorId: 'belt' }));
    expect(state.world.peers.get('peer-1')?.ridingTravelatorId).toBe('belt');
    await handler(incomingMessageSchema.parse({ ...packet, ridingTravelatorId: null }));
    expect(state.world.peers.get('peer-1')?.ridingTravelatorId).toBeNull();
    expect(playWorldSound).not.toHaveBeenCalled();
  });

  it('plays the platform footstep for a manual step between two belt-driven moves', async () => {
    const { handler, playWorldSound, state } = setupRemoteMovement();
    state.world.upsert('travelators', { id: 'belt', name: 'Bridge belt', startX: 3, startY: 4, endX: 9, endY: 4, floorZ: 0 });
    const position = { type: 'update_position', id: 'peer-1', y: 4, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' };
    await handler(incomingMessageSchema.parse({ ...position, x: 5, travelatorId: 'belt' }));
    await handler(incomingMessageSchema.parse({ ...position, x: 6, travelatorId: 'belt' }));
    await handler(incomingMessageSchema.parse({ ...position, x: 5, movement: 'walk' }));
    await handler(incomingMessageSchema.parse({type:'world_sound',sound:'/sounds/steps/bridge/plank.ogg',actorId:'peer-1',gain:0.7,x:5,y:4,z:0,acousticZoneId:'floor:0'}));
    await handler(incomingMessageSchema.parse({ ...position, x: 6, travelatorId: 'belt' }));
    expect(playWorldSound).toHaveBeenCalledTimes(1);
    expect(playWorldSound).toHaveBeenCalledWith('/sounds/steps/bridge/plank.ogg', expect.objectContaining({ x: 5, y: 4 }));
  });

  it('updates a carried peer without generating a walking footstep', async () => {
    const { handler, playWorldSound, state } = setupRemoteMovement();
    await handler(incomingMessageSchema.parse({
      type: 'update_position', id: 'peer-1', x: 5, y: 4, z: 0, facingDeg: 0,
      acousticZoneId: 'floor:0', travelatorId: 'belt',
    }));
    expect(state.world.peers.get('peer-1')?.x).toBe(5);
    expect(playWorldSound).not.toHaveBeenCalled();
  });
});

describe('elevator landing doors', () => {
  function setup() {
    const test = setupRemoteMovement();
    test.state.player.applyPosition({ ...test.state.player.snapshot, x: 1 });
    test.state.player.applyPosition({ ...test.state.player.snapshot, y: 1 });
    test.state.player.occupyElevator('car');
    const wall: WallStructure = {
      id: 'wall', title: 'Wall', startZ: 0, endZ: 0, orientation: 'horizontal', startX: 0, startY: 2, length: 3,
      movementBlocked: true, soundTransmission: 0, occlusionLowpassHz: 500, preset: 'brick', contactSound: '',
      doors: [{
        id: 'door', title: 'Door', offset: 1, z: 0, revision: 1, hasPin: false, isLocked: false, isOpen: false,
        unlockMode: 'none', keypadSides: 'both', pinRequiredFor: 'unlock', unlockTimeoutSeconds: 10,
      }],
    };
    test.state.world.upsert('structures', wall);
    return test;
  }

  it('leaves discovery to the server while reading normal exit results', async () => {
    const { handler, updateStatus, pushChatMessage } = setup();
    await handler({ type: 'elevator_status', elevatorId: 'car', event: 'exited', z: 0 });
    expect(updateStatus).not.toHaveBeenCalled();
    await handler({ type: 'elevator_result', elevatorId: 'car', ok: true, message: 'You exit Elevator at Ground.' });
    expect(pushChatMessage).toHaveBeenLastCalledWith('You exit Elevator at Ground.');
    await handler({ type: 'elevator_result', elevatorId: 'car', ok: true, message: 'The Elevator door is opening.' });
    expect(pushChatMessage).toHaveBeenLastCalledWith('The Elevator door is opening.');
  });

  it('keeps the canonical unexpected-exit message intact', async () => {
    const { handler, updateStatus, pushChatMessage } = setup();
    await handler({ type: 'elevator_status', elevatorId: 'car', event: 'exited', z: 0, message: 'Elevator stopped unexpectedly.' });
    expect(updateStatus).toHaveBeenLastCalledWith('Elevator stopped unexpectedly.');
    expect(pushChatMessage).not.toHaveBeenCalled();
  });

  it.each(['entered', 'moving', 'arrived'] as const)('does not announce landing doors while %s', async (event) => {
    const { handler, updateStatus, pushChatMessage } = setup();
    await handler({ type: 'elevator_status', elevatorId: 'car', event, z: 0 });
    expect(updateStatus).not.toHaveBeenCalled();
    expect(pushChatMessage).not.toHaveBeenCalled();
  });

  it('discards a pending landing after the player changes squares', async () => {
    const { handler, state, pushChatMessage } = setup();
    await handler({ type: 'elevator_status', elevatorId: 'car', event: 'exited', z: 0 });
    state.player.applyPosition({ ...state.player.snapshot, x: 4 });
    await handler({ type: 'elevator_result', elevatorId: 'car', ok: true, message: 'You exit Elevator.' });
    expect(pushChatMessage).toHaveBeenLastCalledWith('You exit Elevator.');
  });
});

it('adds one role promotion to history and plays the grid-requested notification once', async () => {
  const { handler, pushChatMessage, playSample } = setupRemoteMovement({
    SYSTEM_SOUND_URLS: { notify: '/sounds/notify.ogg', logon: '', logout: '' },
  });
  const message = 'River was promoted to editor.';
  await handler(incomingMessageSchema.parse({ type: 'chat_message', system: true, sound: 'notify', message }));
  expect(pushChatMessage.mock.calls).toEqual([[message, 'system']]);
  expect(playSample.mock.calls).toEqual([['/sounds/notify.ogg', 1]]);
});

describe('private message announcements', () => {
  it.each(['incoming', 'outgoing'] as const)('adds one labeled history line and private cue for %s delivery', async (direction) => {
    const { handler, pushChatMessage, playSample } = setupRemoteMovement();
    await handler(incomingMessageSchema.parse({ type: 'private_message', direction, peerNickname: 'Alex', message: 'secret' }));
    expect(pushChatMessage.mock.calls).toEqual([[`Private ${direction === 'incoming' ? 'from' : 'to'} Alex: secret`, 'private']]);
    expect(playSample.mock.calls).toEqual([['/sounds/private.ogg', 1]]);
  });
});

it.each([
  [{ type: 'chat_message', senderNickname: 'Alex', message: 'hello' }, 'Alex: hello', 'public'],
  [{ type: 'chat_message', action: true, message: 'Alex waves.' }, 'Alex waves.', 'public'],
  [{ type: 'chat_message', system: true, message: 'World saved.' }, 'World saved.', 'system'],
] as const)('routes structured chat categories to the shared announcement entry', async (packet, text, category) => {
  const { handler, pushChatMessage } = setupRemoteMovement();
  await handler(incomingMessageSchema.parse(packet));
  expect(pushChatMessage.mock.calls).toEqual([[text, category]]);
});

describe('remote account identity', () => {
  it('learns newly joining accounts and preserves identity across ordinary movement', async () => {
    const { handler, state } = setupRemoteMovement();
    const position = { type: 'update_position' as const, id: 'new-session', x: 3, y: 3, z: 0, facingDeg: 0 as const, acousticZoneId: 'floor:0' };
    await handler(incomingMessageSchema.parse({ ...position, userId: 'speaker-account' }));
    expect(state.world.peers.get('new-session')?.userId).toBe('speaker-account');
    await handler(incomingMessageSchema.parse({ ...position, x: 4 }));
    expect(state.world.peers.get('new-session')?.userId).toBe('speaker-account');
    await handler(incomingMessageSchema.parse({ ...position, id: 'placeholder' }));
    expect(state.world.peers.get('placeholder')?.userId).toBeNull();
    await handler(incomingMessageSchema.parse({ ...position, id: 'placeholder', userId: 'late-account' }));
    expect(state.world.peers.get('placeholder')?.userId).toBe('late-account');
  });
});

describe('ordinary interaction routing', () => {
  it('opens a server view without a generic chat or locate cue', async () => {
    const { state, updateStatus, pushChatMessage, deps } = setupRemoteMovement();
    const behavior = createInteractionBehavior({state,updateStatus,signalingSend:vi.fn(),audio:{sfxUiBlip:vi.fn(),sfxUiCancel:vi.fn()},confirm:vi.fn(),closeConfirmation:vi.fn(),applyTextInputEdit:vi.fn(),setReplaceTextOnNextType:vi.fn()} as unknown as ItemBehaviorDeps);
    const playLocateToneAt=vi.fn();
    const handler=createOnMessageHandler({...deps,handleItemBehaviorIncomingMessage:message=>behavior.onIncomingMessage?.(message)??false,playLocateToneAt});
    await handler(incomingMessageSchema.parse({type:'item_interaction_result',sessionKind:'interaction',ok:true,itemId:'any-kind',view:{id:'choices',kind:'list',title:'Choices',rows:[{id:'one',label:'First',tooltip:'Help',action:{id:'select'}}]}}));
    expect(state.ui.mode).toBe('itemInteraction');
    expect(updateStatus).toHaveBeenLastCalledWith('Choices. First.', false);
    expect(pushChatMessage).not.toHaveBeenCalled();
    expect(playLocateToneAt).not.toHaveBeenCalled();
  });
});

describe('item property update announcements', () => {
  it('replaces the authored world after a restore and drops stale selection', async () => {
    const { handler, state } = setupRemoteMovement();
    state.ui.mode = 'itemProperties';
    state.selection.openProperties('gone', []);
    state.selection.setPropertyKeys(['title']);
    state.player.occupyElevator('gone');
    state.world.upsert('regions', { id: 'gone', name: 'Removed', startZ: 0, endZ: 0, startX: 0, startY: 0, endX: 0, endY: 0 });
    await handler(incomingMessageSchema.parse({ type: 'world_restored', items: [], structures: [], ambiances: [], regions: [{ id: 'new', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 }] }));
    expect([...state.world.regions.keys()]).toEqual(['new']);
    expect(state.selection.selectedItemId).toBeNull();
    expect(state.selection.itemPropertyKeys).toEqual([]);
    expect(state.player.elevatorId).toBeNull();
    expect(state.ui.mode).toBe('normal');
    expect(state.world.peers.has('peer-1')).toBe(true);
  });

  function selectedItem(): WorldItem {
    return {
      id: 'radio', type: 'radio_station', title: 'Studio radio',
      x: 0, y: 0, z: 0, createdBy: 'self', updatedBy: 'self',
      createdAt: 1, updatedAt: 1, version: 1,
      capabilities: [], carrierId: null, occupiedOffsets: [{ x: 0, y: 0 }],
      params: { volume: 50 },
    };
  }

  it('announces only the changed selected value and ignores unrelated property updates', async () => {
    const { handler, updateStatus, state } = setupRemoteMovement();
    const item = selectedItem();
    state.world.upsert('items', item);
    state.selection.openProperties(item.id, []);
    state.ui.mode = 'itemProperties';
    state.selection.setPropertyKeys(['volume']);

    await handler({ type: 'item_upsert', item: { ...item, title: 'Renamed radio', version: 2 } });
    expect(updateStatus).not.toHaveBeenCalled();
    await handler({ type: 'item_upsert', item: { ...item, version: 3, params: { volume: 55 } } });
    expect(updateStatus.mock.calls).toEqual([['55']]);
  });

  it('honors local arrow feedback suppression when the server confirms a changed value', async () => {
    const { handler, updateStatus, state, propertyEditor, propertySend } = setupRemoteMovement();
    const item = selectedItem();
    state.world.upsert('items', item);
    state.selection.openProperties(item.id, []);
    state.ui.mode = 'itemProperties';
    state.selection.setPropertyKeys(['volume']);
    propertyEditor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');

    await handler({ type: 'item_upsert', item: { ...item, version: 2, params: { volume: 55 } } });
    expect(updateStatus).not.toHaveBeenCalled();
    expect(state.world.items.get(item.id)?.params.volume).toBe(55);
    await handler({ type: 'item_action_result', action: 'update', ok: true, message: 'Updated.', itemId: item.id, requestId: propertySend.mock.lastCall![0].requestId, acceptedField: { id: 'volume', value: 55, displayValue: '55' } });
    expect(updateStatus.mock.calls).toEqual([['55']]);
  });
});

describe('item action results', () => {
  it('silently retires an open choice on connection reset without duplicate denial feedback', () => {
    const { state, updateStatus, audioUiCancel } = setupRemoteMovement();
    state.session.setCommandAccess({ addItem: true }); state.ui.mode = 'addItem';
    state.session.reset();
    expect(state.ui.mode).toBe('normal'); expect(updateStatus).not.toHaveBeenCalled();
    expect(audioUiCancel).not.toHaveBeenCalled();
  });
  it('retires a removed selected item before its old edit reply can restore feedback', async () => {
    const { handler, state, propertyEditor, propertySend, updateStatus } = setupRemoteMovement();
    const item: WorldItem = { id: 'radio', type: 'radio_station', title: 'Radio', x: 0, y: 0, z: 0,
      createdBy: 'self', updatedBy: 'self', createdAt: 0, updatedAt: 0, version: 1,
      capabilities: [], occupiedOffsets: [], params: { volume: 50 } };
    state.world.upsert('items', item);
    state.selection.openProperties(item.id, ['volume']); state.ui.mode = 'itemProperties';
    propertyEditor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    const requestId = propertySend.mock.lastCall![0].requestId;
    await handler({ type: 'item_remove', itemId: item.id });
    expect(state.selection.selectedItemId).toBeNull(); expect(state.selection.itemPropertyKeys).toEqual([]);
    expect(state.ui.mode).toBe('normal');
    expect(updateStatus.mock.calls).toEqual([['Item no longer exists.']]);
    await handler({ type: 'item_action_result', action: 'update', ok: true, itemId: item.id, requestId, message: 'Old reply.' });
    expect(updateStatus.mock.calls).toEqual([['Item no longer exists.']]);
  });
  it('announces success once through the usual message flow and stays in normal mode', async () => {
    const { handler, pushChatMessage, audioUiConfirm, audioUiCancel, state } = setupRemoteMovement();
    const message = 'You duplicated Piano (piano) here.';

    await handler({ type: 'item_action_result', action: 'duplicate', ok: true, itemId: 'copy', message });

    expect(pushChatMessage).toHaveBeenCalledOnce();
    expect(pushChatMessage).toHaveBeenCalledWith(message);
    expect(audioUiConfirm).toHaveBeenCalledOnce();
    expect(audioUiCancel).not.toHaveBeenCalled();
    expect(state.ui.mode).toBe('normal');
    expect(state.selection.selectedItemId).toBeNull();
  });

  it('announces duplication failure through the usual error flow', async () => {
    const { handler, pushChatMessage, audioUiConfirm, audioUiCancel, state } = setupRemoteMovement();
    const message = 'You already own the maximum of 500 items.';

    await handler({ type: 'item_action_result', action: 'duplicate', ok: false, message });

    expect(pushChatMessage).toHaveBeenCalledOnce();
    expect(pushChatMessage).toHaveBeenCalledWith(message);
    expect(audioUiCancel).toHaveBeenCalledOnce();
    expect(audioUiConfirm).not.toHaveBeenCalled();
    expect(state.ui.mode).toBe('normal');
  });

  it('plays local pickup feedback and records the result without a second cue', async () => {
    const { handler, playSample, pushChatMessage, audioUiConfirm, audioUiCancel } = setupRemoteMovement();
    const sound = '/sounds/item_pickup.ogg';
    await handler(incomingMessageSchema.parse({
      type: 'world_sound', sound, x: 0, y: 0, z: 0, acousticZoneId: 'floor:0', actorId: 'self', localFeedback: true,
    }));
    await handler({ type: 'item_action_result', action: 'pickup', ok: true, itemId: 'widget', message: 'Picked up widget.' });

    expect(playSample).toHaveBeenCalledExactlyOnceWith(sound, 1);
    expect(pushChatMessage).toHaveBeenCalledExactlyOnceWith('Picked up widget.');
    expect(audioUiConfirm).not.toHaveBeenCalled();
    expect(audioUiCancel).not.toHaveBeenCalled();
  });
});

describe('local facing announcements', () => {
  it('notifies presentation of local authoritative movement while leaving peer movement separate', async () => {
    const { handler, handleLocalPosition } = setupRemoteMovement();
    const position = { type: 'update_position' as const, id: 'peer-1', x: 4, y: 4, z: 0, facingDeg: 0 as const, acousticZoneId: 'floor:0' };
    await handler(position);
    expect(handleLocalPosition).not.toHaveBeenCalled();
    await handler({ ...position, id: 'self' });
    expect(handleLocalPosition).toHaveBeenCalledOnce();
    expect(handleLocalPosition).toHaveBeenCalledWith({ ...position, id: 'self' });
  });

  it('updates listener position for every confirmed local xyz movement', async () => {
    const { handler, state } = setupRemoteMovement();
    await handler({
      type: 'update_position', id: 'self', x: 9, y: 13, z: 25,
      facingDeg: 0, acousticZoneId: 'cabin:1',
    });
    expect(state.player).toMatchObject({ x: 9, y: 13, z: 25, acousticZoneId: 'cabin:1' });
  });

  it('announces the grid label for a confirmed local facing change', async () => {
    const { handler, state, updateStatus } = setupRemoteMovement();
    state.session.facingLabels = { 90: 'sunrise' };

    await handler({
      type: 'update_position',
      id: 'self',
      x: 4,
      y: 4,
      z: 0,
      facingDeg: 90,
      acousticZoneId: 'elevator:car-1',
    });

    expect(updateStatus).toHaveBeenCalledWith('sunrise');
  });

  it('does not announce unchanged local facing or remote facing updates', async () => {
    const { handler, updateStatus } = setupRemoteMovement();

    await handler({
      type: 'update_position',
      id: 'self',
      x: 4,
      y: 4,
      z: 0,
      facingDeg: 0,
      acousticZoneId: 'elevator:car-1',
    });
    await handler({
      type: 'update_position',
      id: 'peer-1',
      x: 4,
      y: 4,
      z: 0,
      facingDeg: 90,
      acousticZoneId: 'floor:0',
      movement: 'walk',
    });

    expect(updateStatus).not.toHaveBeenCalled();
  });
});

describe('remote movement audio', () => {
  it('displays the exact canonical nickname supplied by the grid', async () => {
    const { handler, state, updateStatus, audioUiConfirm } = setupRemoteMovement();
    await handler({ type: 'update_nickname', id: 'peer-1', nickname: '<É> 👩‍💻' });
    expect(state.world.peers.get('peer-1')?.nickname).toBe('<É> 👩‍💻');
    await handler({ type: 'nickname_result', accepted: true, requestedNickname: ' <É> ', effectiveNickname: '<É>' });
    expect(state.player.nickname).toBe('<É>');
    expect(updateStatus).toHaveBeenCalledExactlyOnceWith('<É>');
    expect(audioUiConfirm).toHaveBeenCalledOnce();
  });

  it('routes footsteps with the authoritative peer acoustic zone', async () => {
    const { handler, playWorldSound } = setupRemoteMovement();

    await handler({
      type: 'update_position',
      id: 'peer-1',
      x: 5,
      y: 4,
      z: 0,
      facingDeg: 90,
      acousticZoneId: 'floor:0',
      movement: 'walk',
    });

    expect(playWorldSound).not.toHaveBeenCalled();
    await handler(incomingMessageSchema.parse({type:'world_sound',sound:'/sounds/steps/custom/one.ogg',actorId:'peer-1',gain:0.7,x:5,y:4,z:0,acousticZoneId:'floor:0'}));
    expect(playWorldSound).toHaveBeenCalledWith('/sounds/steps/custom/one.ogg',expect.objectContaining({acousticZoneId:'floor:0'}));
  });

  it('does not play a footstep for a facing-only presence update', async () => {
    const { handler, playWorldSound } = setupRemoteMovement();

    await handler({
      type: 'update_position',
      id: 'peer-1',
      x: 4,
      y: 4,
      z: 0,
      facingDeg: 135,
      acousticZoneId: 'floor:0',
    });

    expect(playWorldSound).not.toHaveBeenCalled();
  });
});

describe('item target message routing', () => {
  it('passes the grid-resolved broad widget source without recomputing its acoustic placement', async () => {
    const state = createInitialState();
    state.player.applyPosition({ ...state.player.snapshot, x: 9 });
    state.player.applyPosition({ ...state.player.snapshot, y: 5 });
    state.player.applyPosition({ ...state.player.snapshot, z: 2 });
    const widget: WorldItem = {
      id: 'wide-widget', type: 'widget', title: 'Widget', x: 2, y: 3, z: 0, endX: 7, endY: 6, endZ: 4,
      createdBy: 'owner', updatedBy: 'owner', createdAt: 0, updatedAt: 0, version: 1,
      params: { emitRange: 6 }, capabilities: [], occupiedOffsets: [{ x: 0, y: 0 }],
    };
    state.world.upsert('items', widget);
    const playWorldSound = vi.fn();
    const handler = createOnMessageHandler({
      state, playWorldSound, resolveIncomingSoundUrl: (url: string) => url,
    } as unknown as Parameters<typeof createOnMessageHandler>[0]);
    const packet = { type: 'item_use_sound' as const, itemId: widget.id, sound: '/sounds/widget.ogg', x: 2, y: 3, z: 0, acousticZoneId: 'floor:0', range: 6,
      playbackId: 'use', acousticAdmission: 'accepted' as const, acousticPlan: { id: 'sound:use', x: 7, y: 5, z: 2, acousticZoneId: 'floor:2', gain: 1, lowpassHz: 20000, barriers: [] } };
    await handler(packet);
    expect(playWorldSound).toHaveBeenLastCalledWith(packet.sound, packet);
    state.player.applyPosition({ ...state.player.snapshot, x: 4 });
    await handler(packet);
    expect(playWorldSound).toHaveBeenLastCalledWith(packet.sound, packet);
  });

  it('preserves elevator landing and cabin cue positions instead of moving them to the listener floor', async () => {
    const state = createInitialState();
    state.player.applyPosition({ ...state.player.snapshot, z: 40 });
    state.player.applyPosition({ ...state.player.snapshot, acousticZoneId: 'floor:40' });
    const elevator: WorldItem = {
      id: 'car', type: 'elevator', title: 'Elevator', x: 4, y: 4, z: 0,
      createdBy: 'owner', updatedBy: 'owner', createdAt: 0, updatedAt: 0, version: 1,
      params: { floorZs: [0, 20, 40], currentZ: 0 }, capabilities: [], occupiedOffsets: [{ x: 0, y: 0 }],
    };
    state.world.upsert('items', elevator);
    const playWorldSound = vi.fn();
    const handler = createOnMessageHandler({
      state, playWorldSound, resolveIncomingSoundUrl: (url: string) => url,
    } as unknown as Parameters<typeof createOnMessageHandler>[0]);
    for (const acousticZoneId of ['floor:0', 'elevator:car']) {
      const packet = {
        type: 'item_use_sound' as const, itemId: 'car', sound: '/sounds/elevator_up.ogg',
        x: 4, y: 4, z: 0, acousticZoneId, range: 15,
      };
      await handler(packet);
      expect(playWorldSound).toHaveBeenLastCalledWith(packet.sound, packet);
    }
  });

});

it('validates and forwards each fresh LiveKit token to the voice connection', async () => {
  const connectToLiveKit = vi.fn();
  const handler = createOnMessageHandler({
    connectToLiveKit,
  } as unknown as Parameters<typeof createOnMessageHandler>[0]);

  for (const token of ['initial-token', 'fresh-token']) {
    await handler(incomingMessageSchema.parse({ type: 'livekit_token', url: 'wss://voice.test', token }));
  }

  expect(connectToLiveKit.mock.calls).toEqual([
    ['wss://voice.test', 'initial-token'],
    ['wss://voice.test', 'fresh-token'],
  ]);
});

it('reports an unavailable LiveKit service without attempting a room connection', async () => {
  const pushChatMessage = vi.fn();
  const audioUiCancel = vi.fn();
  const connectToLiveKit = vi.fn();
  const handler = createOnMessageHandler({ pushChatMessage, audioUiCancel, connectToLiveKit } as unknown as Parameters<typeof createOnMessageHandler>[0]);
  await handler(incomingMessageSchema.parse({
    type: 'livekit_unavailable',
    message: 'Voice is unavailable on this grid.',
  }));
  expect(pushChatMessage).toHaveBeenCalledExactlyOnceWith('Voice is unavailable on this grid.');
  expect(audioUiCancel).toHaveBeenCalledOnce();
  expect(connectToLiveKit).not.toHaveBeenCalled();
});


it('applies a moving cabin height without boarding an outside listener', async () => {
  const { handler, state, deps } = setupRemoteMovement();
  state.player.occupyElevator(null);
  await handler(incomingMessageSchema.parse({ type: 'elevator_upsert', elevator: {
    id: 'car', stops: [{ id: 'low', x: 10, y: 10, z: 0 }, { id: 'high', x: 10, y: 10, z: 40 }], landingStopId: 'low',
    live: { state: 'moving', targetStopId: 'high' } } }));
  await handler(incomingMessageSchema.parse({ type: 'elevator_position', elevatorId: 'car', x: 14, y: 10, z: 38 }));
  const car = state.world.elevators.get('car')!;
  expect(car.live?.travelZ).toBe(38);
  expect(car.live?.travelX).toBe(14);
  expect(car.landingStopId).toBe('low');
  expect(state.player.elevatorId).toBeNull();
  expect(deps.refreshAudioSubscriptions).not.toHaveBeenCalled();
});

it('routes elevator boarding, arrival, the stop chooser and exit', async () => {
  const { handler, state, deps, elevatorControls, announceMenuEntry, updateStatus } = setupRemoteMovement();
  const stops = [{ id: 'ground', z: 0 }, { id: 'studio', z: 20 }, { id: 'forty', z: 40 }, { id: 'sixty', z: 60 }]
    .map(stop => ({ ...stop, x: 4, y: 4 }));
  const upsert = (controls: typeof destinations.parked) => handler(incomingMessageSchema.parse({ type: 'elevator_upsert',
    elevator: { id: 'car', name: 'Car', stops, landingStopId: 'studio', live: { state: 'door_open', doorOpen: true, controls } } }));
  await upsert(destinations.parked);
  await handler(incomingMessageSchema.parse({ type: 'elevator_status', elevatorId: 'car', event: 'entered', z: 20 }));
  expect(state.player.elevatorId).toBe('car');
  expect(state.ui.mode).toBe('optionSelect');
  expect(announceMenuEntry).toHaveBeenCalledOnce();
  expect(deps.refreshAudioSubscriptions).toHaveBeenCalledExactlyOnceWith(true);
  await upsert(destinations.arrived);
  expect(updateStatus).not.toHaveBeenCalled();
  const arrival = 'Car arrives at open air, 40.';
  await handler(incomingMessageSchema.parse({ type: 'elevator_status', elevatorId: 'car', event: 'arrived', z: 40, message: arrival }));
  expect(updateStatus).toHaveBeenCalledExactlyOnceWith(arrival);
  expect(announceMenuEntry).toHaveBeenCalledOnce();
  expect(state.ui.mode).toBe('optionSelect');
  vi.mocked(deps.refreshAudioSubscriptions).mockClear();
  await handler(incomingMessageSchema.parse({ type: 'elevator_status', elevatorId: 'car', event: 'exited', z: 20 }));
  expect(state.player.elevatorId).toBeNull();
  expect(state.ui.mode).toBe('normal');
  expect(deps.refreshAudioSubscriptions).toHaveBeenCalledExactlyOnceWith(true);
  elevatorControls.open();
  expect(announceMenuEntry).toHaveBeenCalledOnce();
});

it('lets the registered piano claim its use feedback before the generic locate cue', async () => {
  const playLocateToneAt = vi.fn();
  const { handler, state, audioUiConfirm, updateStatus } = setupRemoteMovement({ playLocateToneAt });
  state.world.upsert('items', {
    id: 'piano', type: 'piano', title: 'Piano', x: 4, y: 4, z: 0,
    createdBy: 'self', updatedBy: 'self', createdAt: 1, updatedAt: 1, version: 1,
    capabilities: [], occupiedOffsets: [{ x: 0, y: 0 }], params: {},
  });
  await handler({ type: 'item_action_result', itemId: 'piano', action: 'use', ok: true, message: 'Playing piano.' });
  expect(updateStatus).toHaveBeenCalledExactlyOnceWith('Playing piano.');
  expect(audioUiConfirm).toHaveBeenCalledOnce();
  expect(playLocateToneAt).not.toHaveBeenCalled();
});

it('plays the locate cue on use only when the item has no use sound of its own', async () => {
  const playLocateToneAt = vi.fn();
  const { handler, state } = setupRemoteMovement({ playLocateToneAt });
  const widget = (id: string, useSound: string, carrierId?: string) => state.world.upsert('items', {
    id, type: 'widget', title: id, x: 2, y: 3, z: 0,
    createdBy: 'self', updatedBy: 'self', createdAt: 1, updatedAt: 1, version: 1,
    capabilities: [], occupiedOffsets: [{ x: 0, y: 0 }], params: { useSound }, carrierId,
  });
  widget('coin', 'sounds/coin.ogg');
  widget('plain', '');
  await handler({ type: 'item_action_result', itemId: 'coin', action: 'use', ok: true, message: '' });
  expect(playLocateToneAt).not.toHaveBeenCalled();
  await handler({ type: 'item_action_result', itemId: 'plain', action: 'use', ok: true, message: '' });
  expect(playLocateToneAt).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ x: 2, y: 3, z: 0 }));
  widget('held', '', 'self');
  await handler({ type: 'item_action_result', itemId: 'held', action: 'use', ok: true, message: '' });
  expect(playLocateToneAt).toHaveBeenLastCalledWith('self');
});
