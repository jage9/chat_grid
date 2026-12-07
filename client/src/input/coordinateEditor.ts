import type { GameMode } from '../state/interfaceState';
import { createMenuSession } from './menuSession';
import { parseCoordinateTuple, coordinateMetadata } from './coordinateControls';
import { parseFieldInput } from './fieldRegistry';
import { adjustPropertyValue, applyNumericPropertyKey, describePropertyHelp, formatPropertyRow, type PropertyControlMetadata } from './propertyControls';
import { createTextEditorSession } from './textEditorSession';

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
  const text = createTextEditorSession({ state: deps.state, setReplace: deps.setReplaceTextOnNextType, text: deps.applyTextInputEdit });
  function clear() { submission += 1; menu.take(); editing = null; pending = false; text.reset(); }
  function finish(saved: boolean) { const owner = menu.request; clear(); owner?.onClose(saved); deps.focus(); }
  const limit = () => editing === 'complete' ? metadata().maxLength ?? 100
    : Math.max(String(metadata().range!.min).length, String(metadata().range!.max).length) + 1;

  function openText(owner: CoordinateEditorRequest, selected: string): void {
    const complete = selected === 'complete';
    const axisIndex = axes.indexOf(selected);
    const draft = complete ? values.join(', ') : String(values[axisIndex]);
    editing = selected;
    deps.state.mode = 'coordinateAxisEdit';
    function returnToMenu(announce: boolean): void {
      editing = null;
      text.reset();
      menu.open(owner, selected, { announce });
      deps.focus();
    }
    text.open({
      value: draft, replace: true, allowReplace: true,
      presentation: () => ({
        label: `${owner.title} ${complete ? 'X, Y, Z' : selected}`,
        maxLength: limit(), inputMode: 'text', submitLabel: 'Accept draft',
      }),
      submit: raw => {
        if (complete) {
          const parsed = parseCoordinateTuple(owner.title, raw, metadata());
          if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
          values = parsed.axes;
        } else {
          const parsed = parseFieldInput(selected, raw, metadata());
          if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
          values[axisIndex] = Number(parsed.value);
        }
        returnToMenu(false);
        deps.status(complete ? values.join(', ') : String(values[axisIndex]));
        deps.blip();
      },
      cancel: () => { returnToMenu(true); deps.cancel(); },
    });
    deps.status(`Edit ${complete ? 'complete coordinates' : selected}: ${draft}`);
    deps.focus();
  }

  return {
    open(request: CoordinateEditorRequest): void {
      const parsed = parseCoordinateTuple(request.title, request.value, request.metadata);
      if (!parsed.ok) { deps.status(parsed.message); deps.cancel(); return; }
      clear(); values = parsed.axes; menu.open(request, 'complete'); deps.focus();
    },
    isActive(owner: CoordinateEditorRequest): boolean { return menu.request === owner; },
    close(owner: CoordinateEditorRequest): void { if (menu.request === owner) clear(); },
    reset: clear,
    handleInput(code: string, key: string, ctrlKey = false): void {
      const owner = menu.request;
      if (!owner) return;
      if (editing !== null) {
        if (editing !== 'complete' && applyNumericPropertyKey(code, deps.state, metadata(), {
          setReplaceTextOnNextType: deps.setReplaceTextOnNextType, updateStatus: deps.status, cue: ok => ok ? deps.blip() : deps.cancel(),
        }, values[axes.indexOf(editing)])) return;
        text.handle({ code, key, ctrlKey });
        return;
      }
      if (code === 'Escape') { finish(false); deps.cancel(); return; }
      if (pending) return;
      const selected = menu.selected();
      if (selected && axes.includes(selected.id)) {
        const axis = axes.indexOf(selected.id);
        const adjustment = adjustPropertyValue(code, values[axis], metadata());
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
          pending = false;
          if (ok) finish(true);
          else deps.focus();
          deps.status(message);
        });
      } else openText(owner, row.id);
    },
    getTextEntry: text.getTextEntry,
  };
}
