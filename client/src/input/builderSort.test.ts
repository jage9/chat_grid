import { afterEach, describe, expect, it } from 'vitest';
import { compareBuilderEntities, setBuilderOrder } from './builderSort';

describe('builder list order', () => {
  afterEach(() => setBuilderOrder([]));
  const sorted = (ids: string[]) => ids.map(id => ({ id })).sort(compareBuilderEntities).map(entity => entity.id);

  it('follows the latest nearest-first readout, with unknown entities last by id', () => {
    setBuilderOrder(['far', 'near']);
    expect(sorted(['near', 'new-b', 'far', 'new-a'])).toEqual(['far', 'near', 'new-a', 'new-b']);
    // Reopening after moving replaces the order.
    setBuilderOrder(['near', 'far']);
    expect(sorted(['far', 'near'])).toEqual(['near', 'far']);
  });
});
