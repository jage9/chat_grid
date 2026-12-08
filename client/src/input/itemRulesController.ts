import type { ItemRulesAuthoringResult, OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import type { MobileTextEntry } from './mobileController';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import {
  adjustPropertyValue, announcePropertyAdjustment, describePropertyHelp, formatPropertyRow, formatPropertyValue,
  type PropertyControlMetadata,
} from './propertyControls';

type Value = string | number | boolean;
type Field = PropertyControlMetadata & { id: string; label?: string; default?: Value; visibleWhen?: Record<string, Value> };
type Kind = NonNullable<ItemRulesAuthoringResult['kinds']>[number];
type Role = Kind['role'];
type Part = { kind: string; args: Record<string, Value>; negate?: boolean };
type Draft = { id: string; enabled: boolean; when: Part; conditions: Part[]; actions: Part[]; cooldownMs: number };
type VariableDraft = { name: string; valueType: string; initial: string; options: string };
type Section = 'conditions' | 'actions';
type Screen =
  | { kind: 'list' }
  | { kind: 'ruleMenu'; ruleId: string }
  | { kind: 'rule' }
  | { kind: 'part'; section: Section | 'when'; index: number }
  | { kind: 'variables' }
  | { kind: 'variable'; index: number };
type Row = {
  id: string; label: string; tooltip?: string;
  field?: Field; value?: Value; set?: (value: Value) => void;
  activate?: () => void;
};
type State = { mode: GameMode; nicknameInput: string; cursorPos: number };

const COOLDOWN_FIELD: Field = {
  id: 'cooldownMs', label: 'Cooldown', valueType: 'number', range: { min: 0, max: 3_600_000, step: 500 },
  tooltip: 'Milliseconds before this rule can run again. 0 means no cooldown.',
};
const ENABLED_FIELD: Field = { id: 'enabled', label: 'Enabled', valueType: 'boolean', tooltip: 'Whether this rule runs.' };
const NOT_FIELD: Field = { id: 'negate', label: 'Not', valueType: 'boolean', tooltip: 'Continue when this condition does not hold.' };
const VARIABLE_FIELDS: Field[] = [
  { id: 'name', label: 'Name', valueType: 'text', maxLength: 32, tooltip: 'Starts with a letter; letters, digits or underscores. Rules read it as {var:name}.' },
  { id: 'valueType', label: 'Type', valueType: 'list', options: ['number', 'text', 'boolean', 'list'], tooltip: 'What kind of value the variable holds.' },
  { id: 'initial', label: 'Starting value', valueType: 'text', maxLength: 80, tooltip: 'The value before any rule changes it, and after Reset.' },
  { id: 'options', label: 'Options', valueType: 'text', maxLength: 1000, tooltip: 'Choices separated by commas. Put a choice that contains a comma in double quotes.', visibleWhen: { valueType: 'list' } },
];

/** Quote a choice that contains a comma or quote, matching the grid's choice lists. */
function joinChoice(choice: string): string {
  return /[",]/.test(choice) ? `"${choice.replaceAll('"', '""')}"` : choice;
}

function visible(field: Field, values: Record<string, Value | undefined>): boolean {
  return Object.entries(field.visibleWhen ?? {}).every(([key, expected]) =>
    typeof expected === 'string' && expected.startsWith('!') ? String(values[key]) !== expected.slice(1) : values[key] === expected);
}

let sequence = 0;

/** Edit, test and watch one item's rules through the grid's item_rules_authoring projection. */
export function createItemRulesController(deps: {
  state: State;
  send: (packet: OutgoingMessage) => void;
  status: (message: string) => void;
  blip: () => void;
  cue: (ok: boolean) => void;
  back: () => void;
  focusGrid: () => void;
  applyTextInputEdit: (code: string, key: string, maxLength: number, ctrlKey?: boolean, replace?: boolean) => void;
  setReplaceTextOnNextType: (replace: boolean) => void;
}) {
  let itemId: string | null = null;
  let projection: ItemRulesAuthoringResult | null = null;
  let pending: string | null = null;
  let screen: Screen = { kind: 'list' };
  let draft: Draft | null = null;
  let variables: VariableDraft[] = [];
  let dirty = false;
  let discardArmed = false;
  let editing = false;
  const cursor = createMenuCursor();
  const fieldEditor = createFieldEditorSession({
    state: deps.state, status: deps.status, cue: deps.cue, text: deps.applyTextInputEdit, setReplace: deps.setReplaceTextOnNextType,
    enter: () => { editing = true; deps.state.mode = 'itemRulesEdit'; },
  });

  const kinds = (role: Role) => (projection?.kinds ?? []).filter(kind => kind.role === role);
  const kindOf = (name: string) => projection?.kinds?.find(kind => kind.kind === name);
  const fieldsOf = (kind: Kind | undefined) => (kind?.fields ?? []) as Field[];

  function newPart(role: Role): Part {
    const kind = kinds(role)[0];
    return { kind: kind?.kind ?? '', args: Object.fromEntries(fieldsOf(kind).map(field => [field.id, field.default ?? ''])) };
  }
  function describePart(part: Part): string {
    const kind = kindOf(part.kind);
    const values = fieldsOf(kind).filter(field => visible(field, part.args))
      .map(field => formatPropertyValue(part.args[field.id] ?? '', field)).filter(text => text !== '');
    return [`${part.negate ? 'not ' : ''}${kind?.label ?? part.kind}`, ...values].join(', ');
  }

  function request(action: string, fields: Record<string, unknown> = {}) {
    if (!itemId) return;
    pending = `item-rules-${++sequence}`;
    deps.send({ type: 'item_rules_authoring', action, requestId: pending, itemId, ...fields } as OutgoingMessage);
  }
  function change(action: string, fields: Record<string, unknown> = {}) {
    request(action, { expectedRevision: projection?.revision ?? undefined, ...fields });
  }

  function go(next: Screen, selectedId?: string) {
    screen = next; discardArmed = false;
    cursor.open(rows(), selectedId);
    const row = rows()[cursor.index];
    deps.status(`${title()}. ${row ? label(row) : ''}`.trim());
  }
  function title(): string {
    switch (screen.kind) {
      case 'list': return 'Rules';
      case 'ruleMenu': return 'Rule';
      case 'rule': return 'Edit rule';
      case 'part': return screen.section === 'when' ? 'Trigger' : screen.section === 'conditions' ? 'Condition' : 'Action';
      case 'variables': return 'Variables';
      case 'variable': return 'Variable';
    }
  }
  function label(row: Row): string {
    return row.field ? formatPropertyRow(row.label, formatPropertyValue(row.value ?? '', row.field), ', ') : row.label;
  }

  function editRule(rule?: Record<string, unknown>) {
    const source = rule as Partial<Draft> | undefined;
    draft = source
      ? structuredClone({ ...source, conditions: source.conditions ?? [], actions: source.actions ?? [] } as Draft)
      : { id: `rule-${Date.now().toString(36)}`, enabled: true, when: newPart('trigger'), conditions: [], actions: [], cooldownMs: 0 };
    for (const part of [draft.when, ...draft.conditions, ...draft.actions]) part.args ??= {};
    dirty = !source;
    go({ kind: 'rule' });
  }

  function rows(): Row[] {
    const p = projection;
    if (!p) return [];
    switch (screen.kind) {
      case 'list': return [
        { id: 'watch', label: `Watch rule traces, ${p.watching ? 'on' : 'off'}`, tooltip: 'Hear each rule step privately when this item\'s rules run.',
          activate: () => request('watch', { watch: !p.watching }) },
        { id: 'add', label: 'Add rule', tooltip: 'Start a new rule.', activate: () => editRule() },
        ...(p.rules ?? []).map((rule, index) => ({
          id: rule.id, label: `${index + 1}. ${rule.enabled ? '' : 'Off. '}${rule.summary}`,
          tooltip: 'Edit, test, move or delete this rule.', activate: () => go({ kind: 'ruleMenu', ruleId: rule.id }),
        })),
        { id: 'variables', label: `Variables, ${p.variables?.length ?? 0}`, tooltip: 'Declare typed values rules can read and change.',
          activate: () => {
            variables = (p.variables ?? []).map(({ declaration }) => ({
              name: String(declaration.name), valueType: String(declaration.valueType), initial: String(declaration.initial ?? ''),
              options: Array.isArray(declaration.options) ? declaration.options.map(option => joinChoice(String(option))).join(', ') : '',
            }));
            dirty = false; go({ kind: 'variables' });
          } },
      ];
      case 'ruleMenu': {
        const ruleId = screen.ruleId;
        const rule = p.rules?.find(entry => entry.id === ruleId);
        if (!rule) return [];
        return [
          { id: 'edit', label: 'Edit', activate: () => editRule(rule.rule) },
          { id: 'test', label: 'Test', tooltip: 'Run this rule now as you, skipping cooldown and chance. Its actions happen for real.',
            activate: () => request('test', { ruleId }) },
          { id: 'up', label: 'Move up', activate: () => change('move', { ruleId, direction: 'up' }) },
          { id: 'down', label: 'Move down', activate: () => change('move', { ruleId, direction: 'down' }) },
          { id: 'delete', label: 'Delete', tooltip: 'Press Enter twice to delete.', activate: () => {
            if (!discardArmed) { discardArmed = true; deps.status('Press Enter again to delete this rule.'); return; }
            change('delete', { ruleId });
          } },
        ];
      }
      case 'rule': {
        const d = draft!;
        const partRows = (section: Section, prefix: string) => d[section].map((part, index) => ({
          id: `${section}-${index}`, label: `${prefix} ${describePart(part)}`, tooltip: kindOf(part.kind)?.help,
          activate: () => go({ kind: 'part', section, index }),
        }));
        return [
          { id: 'enabled', label: 'Enabled', field: ENABLED_FIELD, value: d.enabled, set: value => { d.enabled = Boolean(value); } },
          { id: 'when', label: `When: ${describePart(d.when)}`, tooltip: kindOf(d.when.kind)?.help, activate: () => go({ kind: 'part', section: 'when', index: 0 }) },
          ...partRows('conditions', 'If'),
          { id: 'add-condition', label: 'Add condition', activate: () => { d.conditions.push(newPart('condition')); dirty = true; go({ kind: 'part', section: 'conditions', index: d.conditions.length - 1 }); } },
          ...partRows('actions', 'Then'),
          { id: 'add-action', label: 'Add action', activate: () => { d.actions.push(newPart('action')); dirty = true; go({ kind: 'part', section: 'actions', index: d.actions.length - 1 }); } },
          { id: 'cooldownMs', label: 'Cooldown', field: COOLDOWN_FIELD, value: d.cooldownMs, set: value => { d.cooldownMs = Number(value); } },
          { id: 'save', label: 'Save rule', activate: () => change('save', { rule: d }) },
        ];
      }
      case 'part': {
        const { section, index } = screen;
        const d = draft!;
        const part = section === 'when' ? d.when : d[section][index];
        if (!part) return [];
        const role: Role = section === 'when' ? 'trigger' : section === 'conditions' ? 'condition' : 'action';
        const kindField: Field = { id: 'kind', label: 'Kind', valueType: 'list', tooltip: 'What this part does.',
          options: kinds(role).map(kind => ({ id: kind.kind, label: kind.label, tooltip: kind.help })) };
        const result: Row[] = [{ id: 'kind', label: 'Kind', field: kindField, value: part.kind, set: value => {
          Object.assign(part, newPart(role), { kind: String(value) });
          part.args = Object.fromEntries(fieldsOf(kindOf(part.kind)).map(field => [field.id, field.default ?? '']));
        } }];
        if (section === 'conditions') result.push({ id: 'negate', label: 'Not', field: NOT_FIELD, value: Boolean(part.negate), set: value => { part.negate = Boolean(value); } });
        for (const field of fieldsOf(kindOf(part.kind)).filter(field => visible(field, part.args))) {
          result.push({ id: `arg-${field.id}`, label: field.label ?? field.id, field, value: part.args[field.id], set: value => { part.args[field.id] = value; } });
        }
        if (section !== 'when') {
          const list = d[section];
          const move = (delta: number) => () => {
            const target = index + delta;
            if (target < 0 || target >= list.length) { deps.status('It cannot move further.'); deps.cue(false); return; }
            list.splice(target, 0, ...list.splice(index, 1)); dirty = true;
            screen = { kind: 'part', section, index: target }; deps.status(`Moved to ${target + 1}.`); deps.cue(true);
          };
          result.push(
            { id: 'up', label: 'Move up', activate: move(-1) },
            { id: 'down', label: 'Move down', activate: move(1) },
            { id: 'remove', label: 'Remove', activate: () => { list.splice(index, 1); dirty = true; go({ kind: 'rule' }); } },
          );
        }
        return result;
      }
      case 'variables': return [
        ...variables.map((variable, index) => ({
          id: `var-${index}`, label: `${variable.name || 'unnamed'}, ${variable.valueType}, starts at ${variable.initial || 'default'}${
            p.variables?.[index] && p.variables[index].declaration.name === variable.name ? `, now ${formatPropertyValue(p.variables[index].value as Value)}` : ''}`,
          activate: () => go({ kind: 'variable', index }),
        })),
        { id: 'add', label: 'Add variable', activate: () => {
          variables.push({ name: `var${variables.length + 1}`, valueType: 'number', initial: '0', options: '' }); dirty = true;
          go({ kind: 'variable', index: variables.length - 1 });
        } },
        { id: 'save', label: 'Save variables', activate: () => change('variables', { variables: variables.map(variable => ({
          name: variable.name, valueType: variable.valueType, ...(variable.initial !== '' ? { initial: variable.initial } : {}),
          ...(variable.valueType === 'list' ? { options: variable.options } : {}),
        })) }) },
        { id: 'reset', label: 'Reset values and memory', tooltip: 'Return every variable to its starting value and forget who has triggered once-per-person rules.',
          activate: () => request('reset') },
      ];
      case 'variable': {
        const variable = variables[screen.index];
        if (!variable) return [];
        const values = variable as unknown as Record<string, Value>;
        return [
          ...VARIABLE_FIELDS.filter(field => visible(field, values)).map(field => ({
            id: field.id, label: field.label!, field, value: values[field.id], set: (value: Value) => { values[field.id] = String(value); },
          })),
          { id: 'remove', label: 'Remove', activate: () => { variables.splice((screen as { index: number }).index, 1); dirty = true; go({ kind: 'variables' }); } },
        ];
      }
    }
  }

  function backOut() {
    if (screen.kind === 'part') { go({ kind: 'rule' }, screen.section === 'when' ? 'when' : `${screen.section}-${screen.index}`); return; }
    if (screen.kind === 'variable') { go({ kind: 'variables' }, `var-${screen.index}`); return; }
    if ((screen.kind === 'rule' || screen.kind === 'variables') && dirty && !discardArmed) {
      discardArmed = true; deps.status('Unsaved changes. Press Escape again to discard them.'); deps.cue(false); return;
    }
    if (screen.kind !== 'list') {
      const selected = screen.kind === 'variables' ? 'variables'
        : screen.kind === 'ruleMenu' ? screen.ruleId
          : projection?.rules?.some(rule => rule.id === draft?.id) ? draft?.id : 'add';
      draft = null; dirty = false; go({ kind: 'list' }, selected); return;
    }
    close();
  }

  function close() {
    if (projection?.watching) request('watch', { watch: false });
    reset(); deps.back(); deps.focusGrid();
  }

  function reset() {
    fieldEditor.reset(); cursor.reset();
    itemId = null; projection = null; pending = null; draft = null; variables = []; dirty = false; discardArmed = false;
    screen = { kind: 'list' };
    if (editing) { deps.state.nicknameInput = ''; deps.state.cursorPos = 0; }
    editing = false;
  }

  function finishEdit() {
    fieldEditor.reset(); editing = false;
    deps.state.nicknameInput = ''; deps.state.cursorPos = 0; deps.state.mode = 'itemRules';
    deps.focusGrid();
  }

  return {
    open(id: string) {
      reset(); itemId = id; deps.state.mode = 'itemRules';
      deps.status('Loading rules...');
      request('inspect');
    },
    reset,
    get itemId() { return itemId; },
    result(message: ItemRulesAuthoringResult) {
      if (message.itemId !== itemId || message.requestId !== pending) return;
      pending = null;
      if (!message.rules) { reset(); deps.back(); deps.status(message.message || 'Rules are no longer available.'); deps.cue(false); return; }
      projection = message;
      if (!message.ok) { deps.status(message.message ?? 'Request refused.'); deps.cue(false); return; }
      if (message.trace) { deps.status(message.trace.join(' ') || 'Nothing happened.'); deps.cue(true); return; }
      if (['save', 'delete', 'variables'].includes(message.action)) {
        const selected = message.action === 'variables' ? 'variables' : draft?.id;
        draft = null; dirty = false;
        go({ kind: 'list' }, selected);
        deps.cue(true); return;
      }
      if (message.action === 'inspect' && screen.kind === 'list' && cursor.index === 0) { go({ kind: 'list' }, 'add'); return; }
      cursor.reconcile(rows());
      const row = rows()[cursor.index];
      deps.status(message.action === 'reset' ? 'Values and memory reset.' : row ? label(row) : 'Rules');
      deps.cue(true);
    },
    handleInput(code: string, key: string, ctrlKey = false) {
      if (editing) { fieldEditor.handle(code, key, ctrlKey); return; }
      if (code === 'Escape') { backOut(); return; }
      if (!projection || pending) return;
      const list = rows();
      const row = list[cursor.index];
      if (row?.field && row.set && ['ArrowLeft', 'ArrowRight', 'PageUp', 'PageDown'].includes(code)) {
        const adjusted = adjustPropertyValue(code, row.value, row.field);
        if (!adjusted) return;
        row.set(adjusted.value); dirty = true; discardArmed = false;
        announcePropertyAdjustment({ updateStatus: deps.status, cue: deps.cue }, adjusted.displayValue);
        return;
      }
      const control = cursor.handle(code, key, list, {
        label, tooltip: entry => entry.field ? describePropertyHelp(entry.label, entry.field, true) : entry.tooltip,
        updateStatus: deps.status, blip: deps.blip,
      });
      if (control.type !== 'select' || !row) return;
      if (row.activate) { row.activate(); return; }
      if (row.field && row.set && ['text', 'sound', 'number'].includes(row.field.valueType ?? '')) {
        const field = row.field, set = row.set;
        fieldEditor.open({
          id: row.id, label: row.label, value: row.value ?? '', metadata: () => field, active: () => itemId !== null,
          submit: value => { set(value); dirty = true; discardArmed = false; return true; },
          submitted: () => { finishEdit(); deps.status(label({ ...row, value: rows().find(entry => entry.id === row.id)?.value })); deps.cue(true); },
          cancel: () => { finishEdit(); deps.status(label(row)); },
        });
        deps.blip();
      }
    },
    getTextEntry: (): MobileTextEntry | null => editing ? fieldEditor.getTextEntry() : null,
  };
}
