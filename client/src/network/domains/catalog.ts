/** Catalog wire schemas and decoder policies. */
import { z } from 'zod';

export const itemControlType = z.enum(['boolean', 'text', 'number', 'list', 'sound', 'effects', 'coordinates']);

// Future controls may have a different options/range shape. Remove just those
// fields before validating the rest of the welcome packet as usual.
export function omitUnknownItemControls(input: unknown): unknown {
  if (!input || typeof input !== 'object' || !('propertyMetadata' in input)) return input;
  const metadata = input.propertyMetadata;
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return input;
  const unknown = new Set(Object.entries(metadata)
    .filter(([, field]) => field && typeof field.valueType === 'string'
      && field.valueType.length > 0 && !itemControlType.safeParse(field.valueType).success)
    .map(([key]) => key));
  if (!unknown.size) return input;
  return {
    ...input,
    ...('editableProperties' in input && Array.isArray(input.editableProperties)
      ? { editableProperties: input.editableProperties.filter(key => !unknown.has(key)) } : {}),
    propertyMetadata: Object.fromEntries(Object.entries(metadata).filter(([key]) => !unknown.has(key))),
  };
}
