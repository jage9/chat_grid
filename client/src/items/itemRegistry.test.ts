import { afterEach, describe, expect, it } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { createItemPropertyPresentation } from './itemPropertyPresentation';
import { applyServerItemUiDefinitions, getEditableItemPropertyKeys, getInspectItemPropertyKeys, itemPropertyLabel } from './itemRegistry';
import projection from './fixtures/item-fields.json';

describe('server item fields', () => {
  afterEach(() => applyServerItemUiDefinitions(undefined));

  it('uses the projected order and displays despite conflicting local values and visibility metadata', () => {
    applyServerItemUiDefinitions({ itemTypes: [{
      type: 'widget', editableProperties: ['title', 'width'],
      propertyMetadata: { width: { valueType: 'number', visibleWhen: { enabled: true } } },
    }] });
    const item: WorldItem = {
      id: 'item', type: 'widget', title: 'Old', x: 0, y: 0, z: 0,
      version: 1, createdAt: 1, updatedAt: 1, createdBy: 'owner', updatedBy: 'owner',
      params: { width: 99, enabled: false, unprojected: 'private' }, capabilities: [], occupiedOffsets: [],
      ...projection,
    };
    expect(getEditableItemPropertyKeys(item)).toEqual(['width', 'title', 'copyMode']);
    expect(getInspectItemPropertyKeys(item)).toEqual(['type', 'width', 'title']);
    const presentation = createItemPropertyPresentation();
    expect(presentation.getItemPropertyValue(item, 'title')).toBe('Canonical');
    expect(presentation.getItemPropertyValue(item, 'width')).toBe('3');
    expect(presentation.getItemPropertyValue(item, 'copyMode')).toBe('Default');
    expect(getEditableItemPropertyKeys({ ...item, editorFields: [] })).toEqual([]);
    expect(getInspectItemPropertyKeys({ ...item, inspectFields: [] })).toEqual([]);
    expect(getEditableItemPropertyKeys({ ...item, editorFields: undefined })).toEqual([]);
  });

  it('reads each property label from its own item and type, not another type', () => {
    applyServerItemUiDefinitions({ itemTypes: [
      { type: 'widget', propertyMetadata: { enabled: { valueType: 'boolean', label: 'On' } } },
      { type: 'radio_station', propertyMetadata: { enabled: { valueType: 'boolean', label: 'Power', tooltip: 'Plays the station.' } } },
    ] });
    const item = (type: string, extra: Partial<WorldItem> = {}): WorldItem => ({
      id: type, type, title: type, x: 0, y: 0, z: 0,
      version: 1, createdAt: 1, updatedAt: 1, createdBy: 'owner', updatedBy: 'owner',
      params: { enabled: true }, capabilities: [], occupiedOffsets: [], ...extra,
    } as WorldItem);
    const radio = item('radio_station');
    expect(itemPropertyLabel(item('widget'), 'enabled')).toBe('On');
    expect(itemPropertyLabel(radio, 'enabled')).toBe('Power');
    // An item's own field metadata wins over its type's.
    const lamp = item('widget', { editorFields: [{ id: 'enabled', value: true, metadata: { valueType: 'boolean', label: 'Glow' } }] });
    expect(itemPropertyLabel(lamp, 'enabled')).toBe('Glow');
    // Without metadata the key reads as words.
    expect(itemPropertyLabel(radio, 'emitVolume')).toBe('emit volume');
    expect(itemPropertyLabel(undefined, 'enabled')).toBe('enabled');
  });
});
