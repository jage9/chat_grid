import { EnvironmentProfiles } from '../audio/environmentProfiles';
import { expect, it, vi } from 'vitest';
import { createInitialState, type Incline } from '../state/gameState';
import { createOnMessageHandler } from './messageHandlers';
import { incomingMessageSchema } from './protocol';
import fixture from '../input/inclineAuthoring.fixture.json';

it('keeps inclines current, speaks climb refusals and routes authoring replies with the read-only row intact', async () => {
  const stairs = { id: 'stairs', ...fixture.draft } as Incline;
  const state = createInitialState();
  state.world.upsert('inclines', { ...stairs, id: 'stale' });
  const element = { classList: { add: vi.fn(), remove: vi.fn() }, focus: vi.fn() };
  const handleInclineAuthoringResult = vi.fn();
  const handleInclineActionResult = vi.fn();
  const updateStatus = vi.fn();
  const setMovementPolicy = vi.fn();
  const provided = { environmentProfiles: new EnvironmentProfiles(), state, updateStatus, setMovementPolicy, handleInclineAuthoringResult, handleInclineActionResult, getWorldGridSize: () => 41,
    peerManager: {},
    dom: { connectButton: element, disconnectButton: element, focusGridButton: element, canvas: element, instructions: element } };
  const handle = createOnMessageHandler(new Proxy(provided, {
    get: (target, key, receiver) => Reflect.has(target, key) ? Reflect.get(target, key, receiver) : vi.fn(),
  }) as unknown as Parameters<typeof createOnMessageHandler>[0]);
  const receive = (packet: object) => handle(incomingMessageSchema.parse(packet));

  await receive({ type: 'welcome', id: 'self', users: [], inclines: [stairs],
    worldConfig: { gridSize: 41, floors: [], movementPolicy: { walkMs: 200, climbUpMs: 700, climbDownMs: 300 } },
    player: { id: 'self', nickname: 'Builder', x: 0, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' } });
  expect(setMovementPolicy).toHaveBeenLastCalledWith({ walkMs: 200, climbUpMs: 700, climbDownMs: 300 });
  await receive({ type: 'movement_policy', walkMs: 1000, climbUpMs: 100, climbDownMs: 800 });
  expect(setMovementPolicy).toHaveBeenLastCalledWith(expect.objectContaining({ walkMs: 1000, climbUpMs: 100, climbDownMs: 800 }));
  expect([...state.world.inclines.values()]).toEqual([stairs]);
  const descent = { ...stairs, name: 'East stairs', heightChangeTenths: -5 };
  await receive({ type: 'incline_upsert', incline: descent });
  expect(state.world.inclines.get('stairs')).toEqual(descent);
  await receive({ type: 'incline_remove', inclineId: 'stairs' });
  expect(state.world.inclines.size).toBe(0);
  state.world.upsert('inclines', { ...stairs, id: 'gone' });
  await receive({ type: 'world_restored', items: [], structures: [], ambiances: [], regions: [], inclines: [stairs] });
  expect([...state.world.inclines.values()]).toEqual([stairs]);
  await receive({ type: 'climb_refused', message: 'Ladder is closed to entry from this end.' });
  expect(updateStatus).toHaveBeenLastCalledWith('Ladder is closed to entry from this end.');

  await receive({ type: 'incline_authoring_result', action: 'inspect', requestId: 'incline-1', ok: true, message: '',
    inclineId: 'stairs', revision: 'r1', ...fixture });
  expect(handleInclineAuthoringResult.mock.lastCall![0]).toMatchObject({ inclineId: 'stairs', draft: fixture.draft,
    fields: expect.arrayContaining([expect.objectContaining({ id: 'endPoint', valueType: 'readonly', displayValue: '10, 0, 5' })]) });
  await receive({ type: 'incline_action_result', ok: false, action: 'delete', message: 'Alex is on Stairs.', inclineId: 'stairs', requestId: 'incline-2' });
  expect(handleInclineActionResult.mock.lastCall![0]).toMatchObject({ ok: false, message: 'Alex is on Stairs.', inclineId: 'stairs' });
});

it('rejects a zero height change in a grid incline', () => {
  const { draft } = fixture;
  const parsed = incomingMessageSchema.safeParse({ type: 'incline_upsert', incline: { ...draft, id: 'stairs', heightChangeTenths: 0 } });
  expect(parsed.success).toBe(false);
});

it.each(['both', 'start', 'end', 'none'] as const)('keeps grid entry ends %s', entryEnds => {
  const parsed = incomingMessageSchema.parse({
    type: 'incline_upsert', incline: { ...fixture.draft, id: 'stairs', entryEnds },
  });
  expect(parsed).toMatchObject({ incline: { entryEnds } });
  expect(incomingMessageSchema.safeParse({
    type: 'incline_upsert', incline: { ...fixture.draft, id: 'stairs', entryEnds: 'lower' },
  }).success).toBe(false);
});

it('accepts a zero horizontal length vertical incline from the grid', () => {
  const { draft } = fixture;
  const parsed = incomingMessageSchema.parse({
    type: 'incline_upsert', incline: { ...draft, id: 'ladder', length: 0, heightChangeTenths: 100 },
  });
  expect(parsed).toMatchObject({ type: 'incline_upsert', incline: { length: 0, heightChangeTenths: 100 } });
});


it('keeps the grid step count and fractional horizontal step length', () => {
  const parsed = incomingMessageSchema.parse({
    type: 'incline_upsert',
    incline: { ...fixture.draft, id: 'stairs', length: 10, stepLengthTenths: 5 },
  });
  if (parsed.type !== 'incline_upsert') throw new Error('Wrong packet');
  expect(parsed.incline).toMatchObject({ length: 10, stepLengthTenths: 5 });
  expect(incomingMessageSchema.safeParse({
    type: 'incline_upsert', incline: { ...fixture.draft, id: 'stairs', stepLengthTenths: 101 },
  }).success).toBe(false);
});
