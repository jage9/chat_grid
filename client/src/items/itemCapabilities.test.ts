import { ItemSelection } from './itemSelection';
import { InterfaceState } from '../state/interfaceState';
import { afterEach, describe, expect, it, vi } from 'vitest';
import fixture from './fixtures/composed-switch.json';
import { createItemPropertyEditor } from './itemPropertyEditor';
import { createItemPropertyPresentation } from './itemPropertyPresentation';
import {
  applyServerItemUiDefinitions, getEditableItemPropertyKeys, getItemPropertyMetadata,
  getItemPropertyOptionValues, itemPropertyLabel,
} from './itemRegistry';
import { incomingMessageSchema } from '../network/protocol';
import type { WorldItem } from '../state/gameState';

afterEach(() => { applyServerItemUiDefinitions(undefined); });

describe('composed item capabilities through normal property controls', () => {
  it('keeps the old draft revision after a switch action, then preserves and retries rejected text', () => {
    applyServerItemUiDefinitions({ itemTypes: [fixture.definition] });
    const item: WorldItem = {
      id: fixture.itemId, type: 'widget', x: 20, y: 20, z: 0,
      createdBy: 'builder', updatedBy: 'builder', createdAt: 1, updatedAt: 1,
      capabilities: ['editable', 'carryable', 'deletable', 'usable'], carrierId: null,
      occupiedOffsets: [{ x: 0, y: 0 }], ...structuredClone(fixture.initial),
    };
    const ui = new InterfaceState();
    ui.mode = 'itemProperties';
    const selection = new ItemSelection(); selection.openProperties(item.id, getEditableItemPropertyKeys(item));
    const state = {
      ui, selection,
      world: { items: new Map([[item.id, item]]) },
    };
    const signalingSend = vi.fn();
    const updateStatus = vi.fn();
    const sfxUiCancel = vi.fn();
    const editor = createItemPropertyEditor({
      selection,
      state, signalingSend, updateStatus, sfxUiCancel, sfxUiBlip: vi.fn(),
      ...createItemPropertyPresentation(), getItemPropertyMetadata,
      getItemPropertyOptionValues, itemPropertyLabel, openOptionSelector: vi.fn(),
      applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });

    expect(state.selection.itemPropertyKeys).toContain('enabled');
    expect(state.selection.itemPropertyKeys).not.toContain('emitVolume');
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    expect(state.ui.mode).toBe('itemPropertyEdit');
    state.ui.nicknameInput = fixture.draft.value;
    Object.assign(item, structuredClone(fixture.afterAction));
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual(fixture.draft);

    const denied = incomingMessageSchema.parse({
      ...fixture.denied, requestId: signalingSend.mock.lastCall![0].requestId,
    });
    if (denied.type !== 'item_action_result') throw new Error('Expected an item action result.');
    updateStatus.mockClear();
    expect(editor.handleActionResult(denied)).toBe(true);
    expect(updateStatus).toHaveBeenCalledExactlyOnceWith(fixture.denied.message);
    expect(item.params.enabled).toBe(false);
    expect(sfxUiCancel).toHaveBeenCalledOnce();

    expect(state.ui.mode).toBe('itemPropertyEdit');
    expect(state.ui.nicknameInput).toBe(fixture.draft.value);
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual(fixture.retry);
    Object.assign(item, structuredClone(fixture.afterRetry));
    const accepted = incomingMessageSchema.parse({
      ...fixture.accepted, requestId: signalingSend.mock.lastCall![0].requestId,
    });
    if (accepted.type !== 'item_action_result') throw new Error('Expected an item action result.');
    updateStatus.mockClear();
    editor.handleActionResult(accepted);
    expect(updateStatus.mock.calls).toEqual([[fixture.draft.value]]);
    expect(item.params.enabled).toBe(false);
  });
});

it('offers only presets whose base type the grid also offers', async () => {
  const { getItemPresets } = await import('./itemRegistry');
  applyServerItemUiDefinitions({
    itemTypes: [{ type: 'widget', label: 'widget' }],
    itemPresets: [
      { id: 'coin', label: 'Coin', tooltip: 'Flip it.', type: 'widget' },
      { id: 'ghost', label: 'Ghost', tooltip: 'Gone.', type: 'retired' },
    ],
  });
  expect(getItemPresets().map(preset => preset.id)).toEqual(['coin']);
});
