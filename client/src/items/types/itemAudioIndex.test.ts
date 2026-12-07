import { expect, it } from 'vitest';
import { ItemAudioIndex } from './itemAudioIndex';

it('checks bounded fallbacks and includes supported cells across negative bucket boundaries', () => {
  const index = new ItemAudioIndex<string>();
  index.update('wide', [{ owner: 'emit', bounds: { minX: -2000, minY: -8, maxX: 5000, maxY: 8 } }]);
  index.update('local', [{ owner: 'station', bounds: { minX: -33, minY: -2, maxX: -32, maxY: 2 } }]);
  expect(index.query({ x: -33, y: 0 })).toEqual(new Map([['station', new Set(['local'])], ['emit', new Set(['wide'])]]));
  expect(index.query({ x: -32, y: 8 })).toEqual(new Map([['emit', new Set(['wide'])]]));
  expect(index.query({ x: -32, y: 9 }).size).toBe(0);
  expect(index.update('wide', [{ owner: 'cabin', bounds: { minX: 32, minY: 0, maxX: 32, maxY: 0 } }]))
    .toEqual(new Set(['emit']));
  expect(index.query({ x: -44, y: 0 }).size).toBe(0);
  expect(index.query({ x: 32, y: 0 })).toEqual(new Map([['cabin', new Set(['wide'])]]));
  index.clear();
  expect(index.query({ x: 32, y: 0 }).size).toBe(0);
});
