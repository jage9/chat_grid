import { describe, expect, it, vi } from 'vitest';
import {
  adjustPropertyValue,
  applyNumericPropertyKey,
  announcePropertyValue,
  describePropertyHelp,
  getPropertyOptions,
  validateNumericPropertyInput,
  validateTextPropertyInput,
} from './propertyControls';

describe('shared property controls', () => {
  it('counts text constraints in Unicode code points like the server and shared input', () => {
    expect(validateTextPropertyInput('Name', '🎵🎹', { minLength: 2, maxLength: 2 })).toEqual({ ok: true, value: '🎵🎹' });
    expect(validateTextPropertyInput('Name', '🎵🎹🥁', { maxLength: 2 }).ok).toBe(false);
  });
  it('recovers invalid numeric text, updates the cursor, and reports the clamped value once', () => {
    const state = { nicknameInput: 'invalid', cursorPos: 2 };
    const feedback = {
      setReplaceTextOnNextType: vi.fn(),
      updateStatus: vi.fn(),
      cue: vi.fn(),
    };
    const metadata = { valueType: 'number', range: { min: 0, max: 1, step: 0.05 } };
    expect(applyNumericPropertyKey('PageUp', state, metadata, feedback, 0.95)).toMatchObject({
      value: 1, hitBoundary: true,
    });
    expect(state).toEqual({ nicknameInput: '1', cursorPos: 1 });
    expect(feedback.setReplaceTextOnNextType).toHaveBeenCalledWith(false);
    expect(feedback.updateStatus.mock.calls).toEqual([['1']]);
    expect(feedback.cue).toHaveBeenCalledWith(false);
    expect(applyNumericPropertyKey('ArrowLeft', state, metadata, feedback)).toBeNull();
    expect(feedback.updateStatus).toHaveBeenCalledTimes(1);
  });

  it('announces the display value of a selected setting', () => {
    const spoken: string[] = [];
    const announce = (value: string) => spoken.push(value);
    announcePropertyValue(announce, 'positive', { options: [{ id: 'positive', label: 'North' }] });
    announcePropertyValue(announce, 0.1 + 0.2, { range: { min: 0, max: 1, step: 0.05 } });
    announcePropertyValue(announce, false);
    announcePropertyValue(announce, 'Studio, upstairs');
    expect(spoken).toEqual(['North', '0.3', 'off', 'Studio, upstairs']);
  });

  it('normalizes and cycles labeled options', () => {
    const metadata = {
      valueType: 'list',
      options: [{ id: 'brick', label: 'Brick' }, { id: 'curtain', label: 'Curtain' }],
    };
    expect(getPropertyOptions(metadata)).toHaveLength(2);
    expect(adjustPropertyValue('ArrowRight', 'brick', metadata)).toEqual({
      value: 'curtain',
      displayValue: 'Curtain',
      hitBoundary: false,
    });
  });

  it('steps, clamps, and validates numeric metadata consistently', () => {
    const metadata = {
      valueType: 'number',
      range: { min: 0, max: 1, step: 0.05, anchor: 0 },
    };
    expect(adjustPropertyValue('ArrowRight', 0.5, metadata)?.value).toBe(0.55);
    expect(adjustPropertyValue('PageUp', 0.95, metadata)).toEqual({
      value: 1,
      displayValue: '1',
      hitBoundary: true,
    });
    expect(validateNumericPropertyInput('Volume', '0.53', metadata, false)).toEqual({
      ok: true,
      value: 0.55,
    });
  });

  it('combines descriptive help with global type and option details', () => {
    const help = describePropertyHelp('Type', {
      valueType: 'list',
      tooltip: 'Choose a wall preset.',
      options: ['Brick', 'Curtain'],
    }, true);
    expect(help).toBe('Choose a wall preset. Type: list. Options: Brick, Curtain. Editable.');
  });
});

describe('choice help', () => {
  const metadata = { valueType: 'list', tooltip: 'How the door opens.', options: [
    { id: 'swing', label: 'Swing', tooltip: 'Opens on hinges.' },
    { id: 'slide', label: 'Slide', tooltip: 'Slides aside.' },
    { id: 'none', label: 'None' },
  ] };
  it('reads only the current choice when it explains itself', () => {
    expect(describePropertyHelp('Opening', metadata, true, 'swing')).toBe('Opens on hinges.');
    expect(describePropertyHelp('Opening', metadata, true, 'slide')).toBe('Slides aside.');
    // A projected row's own value counts as the current choice.
    const projected = { ...metadata, value: 'slide' };
    expect(describePropertyHelp('Opening', projected, true)).toBe('Slides aside.');
  });
  it('keeps general help for a choice without its own help, and for other fields', () => {
    expect(describePropertyHelp('Opening', metadata, true, 'none')).toBe(
      'How the door opens. Type: list. Options: Swing, Slide, None. Editable.');
    expect(describePropertyHelp('Speed', { valueType: 'number', tooltip: 'Squares per second.', range: { min: 1, max: 20, step: 1 } }, true, 5))
      .toBe('Squares per second. Type: number. Range: 1 to 20 step 1. Editable.');
  });
});
