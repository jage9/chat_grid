import type { GameMode } from '../state/gameState';
import type { MobileTextEntry } from './mobileController';
import { handleMenuRowKey } from './listController';
import { parseCoordinate, coordinateMetadata } from './coordinateControls';
import { adjustPropertyValue, applyNumericPropertyKey, describePropertyHelp, formatPropertyRow } from './propertyControls';

export type CoordinateEditorRequest = {
  title: string; value: string;
  onSubmit: (value: string, complete: (ok: boolean, message: string) => void) => void;
  onClose: (saved: boolean) => void;
};

/** Edit signed axes as one transaction; only Save submits authoritative mutation. */
export function createCoordinateEditor(deps: {
  state: { mode: GameMode; nicknameInput: string; cursorPos: number };
  status: (message: string) => void; blip: () => void; cancel: () => void;
  focus: () => void; setReplaceTextOnNextType: (value: boolean) => void;
  applyTextInputEdit: (code: string, key: string, limit: number, ctrl?: boolean, replace?: boolean) => void;
}) {
  let request: CoordinateEditorRequest | null = null;
  let values = [0, 0, 0];
  let index = 0;
  let pending = false;
  const labels = ['X', 'Y', 'Z'];
  const metadata = coordinateMetadata('Set this signed world coordinate. Save applies all three axes together.');
  const rows = () => [...labels.map((label, axis) => ({ id: label, label: formatPropertyRow(label, values[axis]), tooltip: describePropertyHelp(label, metadata, true) })),
    { id: 'save', label: 'Save coordinates', tooltip: 'Submit X, Y and Z together. The grid checks the current destination and permissions.' }];
  function announce() { deps.status(`${request?.title}. ${rows()[index].label}`); deps.focus(); }
  function close(saved: boolean) {
    const completed = request; request = null; pending = false;
    deps.setReplaceTextOnNextType(false);
    completed?.onClose(saved);
    deps.focus();
  }
  return {
    open(next: CoordinateEditorRequest): void {
      const parts = next.value.split(',').map(value => value.trim());
      if (parts.length !== 3 || parts.some(value => !parseCoordinate('Coordinate', value).ok)) {
        deps.status('Coordinates must contain X, Y and Z integers.'); deps.cancel(); return;
      }
      request = next; values = parts.map(Number); index = 0; pending = false;
      deps.state.mode = 'coordinateEditor'; announce();
    },
    isActive(owner: CoordinateEditorRequest): boolean { return request === owner; },
    close(owner: CoordinateEditorRequest): void {
      if (request === owner) { request = null; pending = false; deps.setReplaceTextOnNextType(false); }
    },
    reset(): void { request = null; pending = false; deps.setReplaceTextOnNextType(false); },
    handleInput(code: string, key: string, ctrlKey = false): void {
      if (!request) return;
      if (code === 'Escape') {
        if (deps.state.mode === 'coordinateAxisEdit') {
          deps.state.mode = 'coordinateEditor'; deps.setReplaceTextOnNextType(false); announce();
        } else close(false);
        deps.cancel(); return;
      }
      if (pending) return;
      if (deps.state.mode === 'coordinateAxisEdit') {
        if (code === 'Enter') {
          const parsed = parseCoordinate(labels[index], deps.state.nicknameInput);
          if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
          values[index] = parsed.value; deps.state.mode = 'coordinateEditor';
          deps.setReplaceTextOnNextType(false); deps.status(String(parsed.value)); deps.blip(); deps.focus();
        } else if (!applyNumericPropertyKey(code, deps.state, metadata, {
          setReplaceTextOnNextType: deps.setReplaceTextOnNextType, updateStatus: deps.status,
          cue: ok => ok ? deps.blip() : deps.cancel(),
        })) deps.applyTextInputEdit(code, key, 8, ctrlKey, true);
        return;
      }
      if (index < 3) {
        const adjustment = adjustPropertyValue(code, values[index], metadata);
        if (adjustment) { values[index] = Number(adjustment.value); deps.status(adjustment.displayValue); adjustment.hitBoundary ? deps.cancel() : deps.blip(); return; }
      }
      const control = handleMenuRowKey(code, key, rows(), index, {
        label: row => row.label, tooltip: row => row.tooltip, updateStatus: deps.status, blip: deps.blip,
      });
      if (control.type === 'move') index = control.index;
      if (control.type !== 'select') return;
      if (index < 3) {
        deps.state.nicknameInput = String(values[index]); deps.state.cursorPos = deps.state.nicknameInput.length;
        deps.setReplaceTextOnNextType(true); deps.state.mode = 'coordinateAxisEdit';
        deps.status(`Edit ${labels[index]}: ${values[index]}`); deps.focus();
      } else {
        const owner = request; pending = true;
        owner.onSubmit(values.join(', '), (ok, message) => {
          if (request !== owner) return;
          pending = false;
          if (ok) close(true);
          deps.status(message);
          if (!ok) deps.focus();
        });
      }
    },
    getTextEntry(): MobileTextEntry | null {
      return request && deps.state.mode === 'coordinateAxisEdit' ? {
        label: `${request.title} ${labels[index]}`, value: deps.state.nicknameInput,
        maxLength: 8, inputMode: 'text', submitLabel: 'Set coordinate',
      } : null;
    },
  };
}
