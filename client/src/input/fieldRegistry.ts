import { getPropertyOptions, parsePropertyNumber, validateNumericPropertyInput, validateTextPropertyInput, type PropertyControlMetadata } from './propertyControls';

export type FieldValue = string | number | boolean;
export type FieldParseResult = { ok: true; value: FieldValue } | { ok: false; message: string };
export type FieldHandler = {
  editor: 'text' | 'number' | 'protected' | 'options' | 'coordinates' | 'sound' | 'effects' | 'stops' | 'action' | 'readonly';
  parse: (label: string, raw: string, metadata: PropertyControlMetadata) => FieldParseResult;
};

/** Central field semantics; specialized pickers retain their domain callbacks. */
export class FieldRegistry {
  private readonly handlers = new Map<string, FieldHandler>();

  register(type: string, handler: FieldHandler): this {
    if (!type || this.handlers.has(type)) throw new Error(`Duplicate or empty field type: ${type}`);
    this.handlers.set(type, handler);
    return this;
  }

  resolve(metadata: PropertyControlMetadata): FieldHandler {
    const handler = this.handlers.get(metadata.valueType ?? 'text');
    if (!handler) throw new Error(`Unsupported field type: ${metadata.valueType}`);
    return handler;
  }
}

const text: FieldHandler = { editor: 'text', parse: validateTextPropertyInput };
const numeric = (integer: boolean): FieldHandler => ({
  editor: 'number',
  parse(label, raw, metadata) {
    if (integer && !/^[+-]?\d+$/.test(raw.trim())) return { ok: false, message: `${label} must be an integer.` };
    return validateNumericPropertyInput(label, raw, metadata, integer);
  },
});
const specialized = (editor: FieldHandler['editor']): FieldHandler => ({
  editor, parse: label => ({ ok: false, message: `${label} requires its ${editor} control.` }),
});
const options: FieldHandler = {
  editor: 'options',
  parse(label, raw, metadata) {
    const choices = getPropertyOptions(metadata);
    const selected = choices.find(option => option.id.toLowerCase() === raw.trim().toLowerCase());
    return selected ? { ok: true, value: selected.id } : { ok: false, message: `${label} must be one of: ${choices.map(option => option.label).join(', ')}.` };
  },
};

export const fieldRegistry = new FieldRegistry()
  .register('text', text).register('protected', { ...text, editor: 'protected' })
  .register('integer', numeric(true)).register('coordinate', numeric(true)).register('decimal', numeric(false))
  .register('number', { editor: 'number', parse: (label, raw, metadata) => numeric((metadata.range?.step ?? 1) >= 1).parse(label, raw, metadata) })
  .register('boolean', { editor: 'options', parse: (label, raw) => {
    if (/^(true|on|yes|1)$/i.test(raw.trim())) return { ok: true, value: true };
    if (/^(false|off|no|0)$/i.test(raw.trim())) return { ok: true, value: false };
    return { ok: false, message: `${label} must be on or off.` };
  } })
  .register('list', options).register('enumeration', options)
  .register('coordinates', specialized('coordinates')).register('sound', specialized('sound')).register('effects', specialized('effects')).register('stops', specialized('stops'))
  .register('readonly', specialized('readonly')).register('action', specialized('action'));

/** Parse a projected field using the registered shared editor semantics. */
export function parseFieldInput(label: string, raw: string, metadata: PropertyControlMetadata, policy: { numericAuthority?: 'server'; numericEntry?: 'stepped' } = {}): FieldParseResult {
  if (policy.numericAuthority === 'server' && fieldRegistry.resolve(metadata).editor === 'number') return parsePropertyNumber(label, raw);
  if (policy.numericEntry === 'stepped' && metadata.valueType === 'number') return validateNumericPropertyInput(label, raw, metadata, false);
  return fieldRegistry.resolve(metadata).parse(label, raw, metadata);
}
