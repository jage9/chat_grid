import { expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createCoordinateEditor, type CoordinateEditorRequest } from './coordinateEditor';

function setup() {
  const state = createInitialState();
  const status = vi.fn(); const submit = vi.fn(); const close = vi.fn();
  const replace = vi.fn();
  const controller = createCoordinateEditor({ state, status, blip: vi.fn(), cancel: vi.fn(), focus: vi.fn(),
    setReplaceTextOnNextType: replace, applyTextInputEdit: vi.fn(), });
  const request: CoordinateEditorRequest = { title: 'Destination', value: '1, 2, 0', onSubmit: submit, onClose: close };
  controller.open(request);
  const key = (code: string) => controller.handleInput(code, code);
  return { state, status, submit, close, controller, request, key, replace };
}

it('offers labeled signed axes, relative steps and help, then submits all axes together', () => {
  const test = setup();
  expect(test.status).toHaveBeenLastCalledWith('Destination. X: 1');
  test.key('ArrowLeft'); expect(test.status).toHaveBeenLastCalledWith('0');
  test.key('ArrowLeft'); expect(test.status).toHaveBeenLastCalledWith('-1');
  test.key('Space'); expect(test.status.mock.lastCall?.[0]).toContain('Save applies all three axes together');
  test.key('ArrowDown'); test.key('Enter');
  expect(test.controller.getTextEntry()?.label).toBe('Destination Y');
  test.state.nicknameInput = '+9'; test.key('Enter');
  expect(test.status).toHaveBeenLastCalledWith('9');
  expect(test.submit).not.toHaveBeenCalled();
  test.key('ArrowDown'); test.key('ArrowDown'); test.key('Enter');
  expect(test.submit.mock.lastCall?.[0]).toBe('-1, 9, 0');
  test.submit.mock.lastCall?.[1](true, '-1, 9, 0');
  expect(test.close).toHaveBeenCalledWith(true);
});

it('clears direct-entry replacement state when its owning screen closes or resets', () => {
  const test = setup();
  test.key('Enter');
  expect(test.replace).toHaveBeenLastCalledWith(true);
  test.controller.close(test.request);
  expect(test.controller.isActive(test.request)).toBe(false);
  expect(test.replace).toHaveBeenLastCalledWith(false);
  test.controller.open(test.request);
  test.key('Enter');
  test.controller.reset();
  expect(test.controller.getTextEntry()).toBeNull();
  expect(test.replace).toHaveBeenLastCalledWith(false);
});

it('keeps a rejected draft editable and ignores completion after cancellation', () => {
  const test = setup();
  test.key('ArrowRight');
  for (let n = 0; n < 3; n++) test.key('ArrowDown');
  test.key('Enter');
  const complete = test.submit.mock.lastCall?.[1];
  complete(false, 'The start square must be on a platform.');
  expect(test.close).not.toHaveBeenCalled();
  expect(test.status).toHaveBeenLastCalledWith('The start square must be on a platform.');
  test.key('Enter'); expect(test.submit).toHaveBeenCalledTimes(2);
  test.key('Escape');
  complete(true, 'Old response');
  expect(test.close).toHaveBeenCalledTimes(1);
  expect(test.close).toHaveBeenCalledWith(false);
  expect(test.status).not.toHaveBeenLastCalledWith('Old response');
});

it('rejects partial, decimal and out-of-range direct input without losing the axis', () => {
  const test = setup(); test.key('Enter');
  for (const value of ['', '-', '1.2', '1e3', '1000001']) {
    test.state.nicknameInput = value; test.key('Enter');
    expect(test.state.mode).toBe('coordinateAxisEdit');
  }
  test.state.nicknameInput = '-1000000'; test.key('Enter');
  expect(test.state.mode).toBe('coordinateEditor');
  expect(test.status).toHaveBeenLastCalledWith('-1000000');
});
