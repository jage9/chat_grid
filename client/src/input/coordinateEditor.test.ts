import { expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createCoordinateEditor, type CoordinateEditorRequest } from './coordinateEditor';
import { applyTextInput, shouldReplaceCurrentText } from './textInput';

function setup(metadata?: CoordinateEditorRequest['metadata']) {
  const state = createInitialState().ui, status = vi.fn(), submit = vi.fn(), close = vi.fn();
  let replaceOnType = false;
  const replace = vi.fn((value: boolean) => { replaceOnType = value; });
  const focus = vi.fn();
  const controller = createCoordinateEditor({
    state, status, focus, blip: vi.fn(), cancel: vi.fn(), setReplaceTextOnNextType: replace,
    applyTextInputEdit: (code, key, limit, _ctrl, allowReplace) => {
      const replacement = shouldReplaceCurrentText(code, key, Boolean(allowReplace && replaceOnType));
      replaceOnType = replacement.replaceTextOnNextType;
      const result = applyTextInput(key, replacement.shouldReplace ? '' : state.nicknameInput,
        replacement.shouldReplace ? 0 : state.cursorPos, limit);
      state.nicknameInput = result.newString;
      state.cursorPos = result.newCursorPos;
    },
  });
  const request: CoordinateEditorRequest = { title: 'Destination', value: '1, 2, 0', metadata, onSubmit: submit, onClose: close };
  controller.open(request);
  const key = (code: string, value = code) => controller.handleInput(code, value);
  const enter = (text: string) => { key('Enter'); state.nicknameInput = text; key('Enter'); };
  return { state, status, submit, close, focus, replace, controller, request, key, enter };
}

it('switches complete direct entry and individual axes without losing the shared draft', () => {
  const test = setup();
  test.enter('-12, +5, 40');
  expect(test.submit).not.toHaveBeenCalled();
  test.key('KeyX', 'x'); test.key('ArrowRight');
  expect(test.status).toHaveBeenLastCalledWith('-11');
  test.key('KeyC', 'c'); test.key('Enter');
  expect(test.state.nicknameInput).toBe('-11, 5, 40');
  expect(test.controller.getTextEntry()).toMatchObject({ label: 'Destination X, Y, Z', maxLength: 100, inputMode: 'text' });
  test.key('Escape'); test.key('KeyS', 's'); test.key('Enter');
  expect(test.submit.mock.lastCall?.[0]).toBe('-11, 5, 40');
  test.submit.mock.lastCall?.[1](true, '-11, 5, 40');
  expect(test.close).toHaveBeenCalledWith(true);
});

it.each(['1, 2', '1, 2, 3, 4', '1, 2, 3junk', '1, , 0', '1, 2, 1.5', '1, 2, 1000001'])('rejects the complete input %s without truncating or accepting a partial tuple', raw => {
  const test = setup(); test.enter(raw);
  expect(test.state.mode).toBe('coordinateAxisEdit');
  expect(test.state.nicknameInput).toBe(raw);
  expect(test.submit).not.toHaveBeenCalled();
});

it('uses the projected bounds for both complete entry and axis entry/adjustments', () => {
  const test = setup({ range: { min: -20, max: 20, step: 1 }, maxLength: 50 });
  test.enter('21, 0, 0'); expect(test.state.mode).toBe('coordinateAxisEdit');
  test.key('Escape'); test.key('KeyX', 'x'); test.enter('-20');
  test.key('ArrowLeft'); expect(test.status).toHaveBeenLastCalledWith('-20');
  test.key('KeyC', 'c'); test.key('Enter'); expect(test.state.nicknameInput).toBe('-20, 2, 0');
  expect(test.controller.getTextEntry()?.maxLength).toBe(50);
});

it('steps a typed signed axis and folds it into the complete draft through the shared controls', () => {
  const h = setup({ range: { min: -20, max: 20, step: 1 }, maxLength: 50 });
  h.key('KeyX', 'x'); h.key('Space', ' ');
  expect(h.status.mock.lastCall?.[0]).toContain('Range: -20 to 20 step 1.');
  h.key('Enter');
  h.key('Minus', '-'); h.key('Digit3', '3');
  expect(h.controller.getTextEntry()).toMatchObject({ label: 'Destination X', value: '-3' });
  h.status.mockClear();
  h.key('ArrowUp');
  expect(h.status.mock.calls).toEqual([['-2']]);
  expect(h.controller.getTextEntry()?.value).toBe('-2');
  h.focus.mockClear();
  h.key('Enter');
  expect(h.focus).toHaveBeenCalledOnce();
  expect(h.submit).not.toHaveBeenCalled();
  h.key('KeyC', 'c'); h.key('Enter');
  expect(h.controller.getTextEntry()?.value).toBe('-2, 2, 0');
});

it('retains rejected drafts and ignores previous submissions after retry or cancellation', () => {
  const test = setup(); test.enter('-3, 4, 40'); test.key('KeyS', 's'); test.key('Enter');
  const first = test.submit.mock.lastCall![1]; first(false, 'Destination changed.');
  test.key('Enter'); const second = test.submit.mock.lastCall![1];
  first(true, 'Old acceptance'); expect(test.close).not.toHaveBeenCalled();
  second(false, 'No platform.'); test.key('Escape'); second(true, 'Old acceptance');
  expect(test.close.mock.calls).toEqual([[false]]);
  expect(test.status).not.toHaveBeenLastCalledWith('Old acceptance');
});

it('invalidates outstanding completion even when the same request object is reopened', () => {
  const test = setup(); test.key('KeyS', 's'); test.key('Enter');
  const old = test.submit.mock.lastCall![1]; test.controller.open(test.request); old(true, 'Old');
  expect(test.close).not.toHaveBeenCalled(); expect(test.controller.isActive(test.request)).toBe(true);
  test.controller.reset(); expect(test.replace).toHaveBeenLastCalledWith(false);
});

it('uses shared coordinate limits when optional projected range is undefined', () => {
  const test = setup({ valueType: 'coordinates', range: undefined, maxLength: 100 });
  test.enter('1000001, 0, 0'); expect(test.state.mode).toBe('coordinateAxisEdit');
  test.state.nicknameInput = '-1000000, 0, 1000000'; test.key('Enter');
  test.key('KeyX', 'x'); test.key('Enter'); expect(test.controller.getTextEntry()?.maxLength).toBeGreaterThanOrEqual(8);
  test.state.nicknameInput = '-1000001'; test.key('Enter'); expect(test.state.mode).toBe('coordinateAxisEdit');
});
