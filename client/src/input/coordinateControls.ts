import { validateNumericPropertyInput, type PropertyControlMetadata } from './propertyControls';

/** Shared signed coordinate metadata for World Builder property rows and text entry. */
export function coordinateMetadata(tooltip: string, projected?: PropertyControlMetadata): PropertyControlMetadata {
  return {
    valueType: 'number',
    tooltip,
    ...projected,
    range: projected?.range ?? { min: -1_000_000, max: 1_000_000, step: 1, anchor: 0 },
  };
}

/** Require a complete integer so an empty field never becomes coordinate zero. */
export function parseCoordinate(label: string, raw: string, metadata = coordinateMetadata('')) {
  if (!/^[+-]?\d+$/.test(raw.trim())) return { ok: false as const, message: `${label} must be an integer.` };
  return validateNumericPropertyInput(label, raw.trim(), coordinateMetadata('', metadata), true);
}

/** Validate one complete tuple without truncating input or accepting missing axes. */
export function parseCoordinateTuple(label: string, raw: string, metadata: PropertyControlMetadata = coordinateMetadata('')) {
  if (raw.length > (metadata.maxLength ?? 100)) return { ok: false as const, message: `${label} is too long.` };
  const parts = raw.split(',');
  if (parts.length !== 3) return { ok: false as const, message: `${label} must contain exactly three integers: X, Y, Z.` };
  const values: number[] = [];
  for (let axis = 0; axis < 3; axis++) {
    const result = parseCoordinate(`${label} ${['X', 'Y', 'Z'][axis]}`, parts[axis], metadata);
    if (!result.ok) return result;
    values.push(result.value);
  }
  return { ok: true as const, value: values.join(', '), axes: values };
}
