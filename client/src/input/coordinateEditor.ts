import type { GameMode } from '../state/gameState';
import type { MobileTextEntry } from './mobileController';
import { createMenuSession } from './menuSession';
import { parseCoordinateTuple, coordinateMetadata } from './coordinateControls';
import { parseFieldInput } from './fieldRegistry';
import { adjustPropertyValue, applyNumericPropertyKey, describePropertyHelp, formatPropertyRow, type PropertyControlMetadata } from './propertyControls';

export type CoordinateEditorRequest = {
  title: string; value: string; metadata?: PropertyControlMetadata;
  onSubmit: (value: string, complete: (ok: boolean, message: string) => void) => void;
  onClose: (saved: boolean) => void;
};
type Row = { id: string; label: string; tooltip: string };

/** Both entry methods edit one local transaction; Save alone requests world mutation. */
export function createCoordinateEditor(deps: {
  state: { mode: GameMode; nicknameInput: string; cursorPos: number };
  status: (message: string) => void; blip: () => void; cancel: () => void;
  focus: () => void; setReplaceTextOnNextType: (value: boolean) => void;
  applyTextInputEdit: (code: string, key: string, limit: number, ctrl?: boolean, replace?: boolean) => void;
}) {
  let values: number[] = [0, 0, 0];
  let editing: string | null = null;
  let pending = false;
  let submission = 0;
  const axes = ['X', 'Y', 'Z'];
  const metadata = (): PropertyControlMetadata => ({ ...coordinateMetadata('Edit this signed coordinate. Save applies the complete destination together.', menu.request?.metadata), valueType: 'coordinate' });
  const rows = (): Row[] => [
    { id: 'complete', label: `Complete coordinates: ${values.join(', ')}`, tooltip: 'Enter all three signed coordinates as X, Y, Z. This updates the same draft as the individual axes.' },
    ...axes.map((axis, index) => ({ id: axis, label: formatPropertyRow(axis, values[index]), tooltip: describePropertyHelp(axis, metadata(), true) })),
    { id: 'save', label: 'Save coordinates', tooltip: 'Submit the complete draft. The grid checks current permissions, revision and destination rules.' },
  ];
  const menu = createMenuSession<CoordinateEditorRequest, Row>({ rows, title: request => request.title,
    enter: () => { deps.state.mode = 'coordinateEditor'; },
    announce: (title, label) => deps.status(`${title}. ${label}`), status: deps.status, blip: deps.blip });
  function clear() { submission += 1; menu.take(); editing = null; pending = false; deps.setReplaceTextOnNextType(false); }
  function finish(saved: boolean) { const owner = menu.request; clear(); owner?.onClose(saved); deps.focus(); }
  const limit = () => editing === 'complete' ? metadata().maxLength ?? 100
    : Math.max(String(metadata().range!.min).length, String(metadata().range!.max).length) + 1;
  return {
    open(request: CoordinateEditorRequest): void {
      const parsed = parseCoordinateTuple(request.title, request.value, request.metadata);
      if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
      submission += 1; values = parsed.axes; editing = null; pending = false; menu.open(request, 'complete'); deps.focus();
    },
    isActive(owner: CoordinateEditorRequest): boolean { return menu.request === owner; },
    close(owner: CoordinateEditorRequest): void { if (menu.request === owner) clear(); },
    reset: clear,
    handleInput(code: string, key: string, ctrlKey = false): void {
      const owner = menu.request;
      if (!owner) return;
      if (code === 'Escape') {
        if (editing !== null) { const selected = editing; editing = null; deps.setReplaceTextOnNextType(false); menu.open(owner, selected); deps.focus(); }
        else finish(false);
        deps.cancel(); return;
      }
      if (pending) return;
      if (editing !== null) {
        if (code === 'Enter') {
          if (editing === 'complete') {
            const parsed = parseCoordinateTuple(owner.title, deps.state.nicknameInput, metadata());
            if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
            values = parsed.axes;
          } else {
            const parsed = parseFieldInput(editing, deps.state.nicknameInput, metadata());
            if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
            values[axes.indexOf(editing)] = Number(parsed.value);
          }
          const accepted = editing === 'complete' ? values.join(', ') : String(values[axes.indexOf(editing)]);
          const selected = editing; editing = null; deps.setReplaceTextOnNextType(false);
          menu.open(owner, selected, { announce: false }); deps.status(accepted); deps.blip(); deps.focus();
        } else if (editing === 'complete' || !applyNumericPropertyKey(code, deps.state, metadata(), {
          setReplaceTextOnNextType: deps.setReplaceTextOnNextType, updateStatus: deps.status, cue: ok => ok ? deps.blip() : deps.cancel(),
        })) deps.applyTextInputEdit(code, key, limit(), ctrlKey, true);
        return;
      }
      const selected = menu.selected();
      if (selected && axes.includes(selected.id)) {
        const axis = axes.indexOf(selected.id);
        const adjustment = adjustPropertyValue(code, values[axis], { ...metadata(), valueType: 'number' });
        if (adjustment) { values[axis] = Number(adjustment.value); deps.status(adjustment.displayValue); adjustment.hitBoundary ? deps.cancel() : deps.blip(); return; }
      }
      const result = menu.handle(code, key);
      if (result.type !== 'select') return;
      const row = menu.selected();
      if (!row) return;
      if (row.id === 'save') {
        pending = true;
        const currentSubmission = ++submission;
        owner.onSubmit(values.join(', '), (ok, message) => {
          if (menu.request !== owner || submission !== currentSubmission) return;
          submission += 1;
          pending = false; if (ok) finish(true); deps.status(message); deps.focus();
        });
      } else {
        editing = row.id; deps.state.mode = 'coordinateAxisEdit';
        deps.state.nicknameInput = editing === 'complete' ? values.join(', ') : String(values[axes.indexOf(editing)]);
        deps.state.cursorPos = deps.state.nicknameInput.length; deps.setReplaceTextOnNextType(true);
        deps.status(`Edit ${editing === 'complete' ? 'complete coordinates' : editing}: ${deps.state.nicknameInput}`); deps.focus();
      }
    },
    getTextEntry(): MobileTextEntry | null {
      return menu.request && editing !== null ? { label: `${menu.request.title} ${editing === 'complete' ? 'X, Y, Z' : editing}`,
        value: deps.state.nicknameInput, maxLength: limit(), inputMode: 'text', submitLabel: 'Accept draft' } : null;
    },
  };
}
