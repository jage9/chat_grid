import { describe, expect, it, vi } from 'vitest';
import { CanvasRenderer } from './canvasRenderer';
import { createInitialState, type WorldItem } from '../state/gameState';

vi.mock('../items/types/behaviorRegistry', async importOriginal => {
  const { liftGeometry } = await import('../items/types/testLiftGeometry');
  return { ...await importOriginal<typeof import('../items/types/behaviorRegistry')>(),
    getItemGeometryHooks: (type: string) => type === 'lift' ? liftGeometry : undefined };
});

describe('canvas item selection', () => {
  it('maps a pointer to the drawn cell for the grid to resolve its items', () => {
    const canvas = { width: 410, height: 410, getContext: vi.fn(() => ({})),
      getBoundingClientRect: () => ({ left: 50, top: 20, width: 820, height: 820 }) } as unknown as HTMLCanvasElement;
    const renderer = new CanvasRenderer(canvas);
    expect(renderer.cellAtPointer(100, 800)).toEqual([2, 1]);
    expect(renderer.cellAtPointer(49, 800)).toBeNull();
  });
});

it('draws a package footprint only on its served stops alongside ordinary bounded items', () => {
  const context = {
    fillStyle: '', clearRect: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(),
    beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(), fillRect: vi.fn(),
  };
  const canvas = { width: 410, height: 410, getContext: () => context } as unknown as HTMLCanvasElement;
  const state = createInitialState();
  const car: WorldItem = {
    id: 'car', type: 'lift', title: 'Elevator', x: 4, y: 7, z: 0, endZ: 40,
    createdBy: 'owner', updatedBy: 'owner', createdAt: 0, updatedAt: 0, version: 1,
    capabilities: [], params: { floorZs: [0, 40] }, occupiedOffsets: [{ x: 0, y: 0 }],
  };
  state.world.upsert('items', car);
  state.world.upsert('items', { ...car, id: 'widget', type: 'widget', x: 7, params: {} });
  const renderer = new CanvasRenderer(canvas);

  state.player.applyPosition({ ...state.player.snapshot, z: 20 });
  renderer.draw(state);
  expect(context.fillRect).not.toHaveBeenCalledWith(40, 330, 10, 10);
  expect(context.fillRect).toHaveBeenCalledWith(70, 330, 10, 10);
  context.fillRect.mockClear();
  state.player.applyPosition({ ...state.player.snapshot, z: 40 });
  renderer.draw(state);
  expect(context.fillRect).toHaveBeenCalledWith(40, 330, 10, 10);
});

describe('incline rendering', () => {
  it.each([[10, 10, 10], [-1, 1, -5]])('draws the vertical segment on occupied floor %i', (z, length, heightChangeTenths) => {
    const painted: Array<{ color: string; box: number[] }> = [];
    const context = {
      fillStyle: '', clearRect: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(),
      beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
      fillRect: (...box: number[]) => painted.push({ color: context.fillStyle, box }),
    };
    const canvas = { width: 410, height: 410, getContext: () => context } as unknown as HTMLCanvasElement;
    const state = createInitialState();
    state.player.applyPosition({ ...state.player.snapshot, z: z });
    state.world.upsert('inclines', { id: 'ladder', name: 'Ladder', startX: 5, startY: 5, startZ: 0,
      direction: 'east', length, stepLengthTenths: 0, heightChangeTenths, travelTimeMs: 1000 });
    new CanvasRenderer(canvas).draw(state);
    expect(painted.filter(entry => entry.color === '#a16207')).toEqual([
      { color: '#a16207', box: [50, 350, 10, 10] },
    ]);
  });

  it.each([
    ['east', 1, 5, 1055, 2000, 1050, 2000, 10, 1],
    ['west', 1, 5, 945, 2000, 941, 2000, 10, 1],
    ['north', 1, 5, 1000, 2055, 1000, 2050, 1, 10],
    ['south', 1, 5, 1000, 1945, 1000, 1941, 1, 10],
    ['east', -1, -1, 1005, 2000, 1001, 2000, 10, 1],
    ['west', -1, -1, 995, 2000, 990, 2000, 10, 1],
    ['north', -1, -1, 1000, 2005, 1000, 2001, 1, 10],
    ['south', -1, -1, 1000, 1995, 1000, 1990, 1, 10],
    ['east', -1, 0, 1000, 2000, 1000, 2000, 1, 1],
    ['east', -3, -1, 1002, 2000, 1001, 2000, 3, 1],
  ] as const)('draws the %s incline at %i tenths per square on floor %i and keeps the rider in the viewport', (direction, heightChangeTenths, z, x, y, startX, startY, width, depth) => {
    const painted: Array<{ color: string; box: number[] }> = [];
    const context = {
      fillStyle: '', clearRect: vi.fn(), save: vi.fn(), restore: vi.fn(), translate: vi.fn(),
      beginPath: vi.fn(), moveTo: vi.fn(), lineTo: vi.fn(), stroke: vi.fn(), fillText: vi.fn(),
      fillRect: (...box: number[]) => painted.push({ color: context.fillStyle, box }),
    };
    const canvas = { width: 410, height: 410, getContext: () => context,
      getBoundingClientRect: () => ({ left: 0, top: 0, width: 410, height: 410 }) } as unknown as HTMLCanvasElement;
    const state = createInitialState();
    state.player.applyPosition({ ...state.player.snapshot, x, y, z });
    state.world.upsert('inclines', { id: 'ramp', name: 'Long ramp', startX: 1000, startY: 2000, startZ: 0,
      direction, length: 1000, heightChangeTenths, travelTimeMs: 200 });
    const renderer = new CanvasRenderer(canvas);
    renderer.draw(state);
    expect(painted.filter(entry => entry.color === '#a16207')).toEqual([
      { color: '#a16207', box: [startX * 10, 410 - (startY + depth) * 10, width * 10, depth * 10] },
    ]);
    expect(renderer.cellAtPointer((x - startX) * 10 + 5, 405 - (y - startY) * 10)).toEqual([x, y]);
  });
});
