import { expect, it } from 'vitest';
import { EnvironmentProfiles } from './environmentProfiles';
import { builderFieldsSchema, builderProjectionSchema } from '../state/builderCatalog';
import { platformUpsertSchema, regionUpsertSchema } from '../network/protocol';

const effects = [{ effect: 'reverb' as const, value: 50, amount: 50, bypass: false }];

it('keeps configured profile identities stable between committed updates and clears replaced worlds', () => {
  const profiles = new EnvironmentProfiles();
  profiles.reset([{ id: 'ground', effects }], [{ id: 'room', effects: [] }]);
  expect(profiles.get('region:room')).toBeUndefined();
  const profile = profiles.get('platform:ground');
  profiles.set('platform', 'ground', effects);
  expect(profiles.get('platform:ground')).toBe(profile);
  profiles.set('platform', 'ground', [{ ...effects[0], value: 60 }]);
  expect(profiles.get('platform:ground')?.revision).not.toBe(profile?.revision);
  profiles.remove('platform', 'ground');
  expect(profiles.get('platform:ground')).toBeUndefined();
  profiles.reset([], []);
});

it('decodes generic effects controls and profile fields for both world containers', () => {
  const field = { id: 'any-effect-control', label: 'Environmental effects', tooltip: 'Edit effects.', valueType: 'effects', value: 1, displayValue: '1 effects' };
  expect(builderFieldsSchema.parse([field])).toEqual([field]);
  const editor = builderProjectionSchema.parse({ revision: 'current', fields: [field] });
  const shared = { id: 'space', name: 'Space', startX: 0, startY: 0, endX: 4, endY: 4, effects, environmentPriority: 7, editor };
  expect(platformUpsertSchema.parse({ type: 'platform_upsert', platform: { ...shared, z: 0 } }).platform.effects).toEqual(effects);
  expect(regionUpsertSchema.parse({ type: 'region_upsert', region: { ...shared, startZ: 0, endZ: 0 } }).region.environmentPriority).toBe(7);
});
