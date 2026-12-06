import { describe, expect, it } from 'vitest';
import { FieldRegistry, fieldRegistry, parseFieldInput } from './fieldRegistry';

describe('shared projected field handlers', () => {
  it('parses signed integer axes and enforces geometry-projected bounds', () => {
    const metadata = { valueType: 'coordinate', range: { min: -5, max: 10, step: 1 } };
    expect(parseFieldInput('X', '-3', metadata)).toEqual({ ok: true, value: -3 });
    for (const value of ['', '-', '1.2', '11', '1e2']) expect(parseFieldInput('X', value, metadata).ok).toBe(false);
  });
  it('keeps specialized controls delegated and calculated values read only', () => {
    for (const valueType of ['sound', 'effects', 'coordinates', 'readonly', 'action']) {
      expect(fieldRegistry.resolve({ valueType }).editor).toBe(valueType);
      expect(parseFieldInput('Field', 'value', { valueType }).ok).toBe(false);
    }
  });
  it('supports numeric server normalization without changing typed values', () => {
    const metadata = { valueType: 'number', range: { min: 0, max: 1, step: 0.01 } };
    expect(parseFieldInput('Speed', '0.123', metadata, { numericAuthority: 'server' })).toEqual({ ok: true, value: 0.123 });
    expect(parseFieldInput('Speed', '0.123', metadata)).toEqual({ ok: true, value: 0.12 });
  });
  it('validates choices and rejects ambiguous registrations', () => {
    expect(parseFieldInput('Surface', 'WOOD', { valueType: 'list', options: [{ id: 'wood', label: 'Wood' }] })).toEqual({ ok: true, value: 'wood' });
    const registry = new FieldRegistry().register('text', fieldRegistry.resolve({ valueType: 'text' }));
    expect(() => registry.register('text', fieldRegistry.resolve({ valueType: 'text' }))).toThrow('Duplicate');
    expect(() => registry.resolve({ valueType: 'unknown' })).toThrow('Unsupported');
  });
});
