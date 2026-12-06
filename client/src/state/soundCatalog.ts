import type { SoundResource } from '../network/soundLibraryProtocol';

/** Store the live server projection and resolve stable world references. */
export function createSoundCatalog() {
  let sounds = new Map<string, SoundResource>();

  function find(reference: string): SoundResource | undefined {
    return sounds.get(reference.startsWith('sound:') ? reference.slice(6) : reference);
  }

  return {
    find,
    replace(resources: readonly SoundResource[]) {
      sounds = new Map(resources.map(resource => [resource.id, resource]));
    },
    clear() { sounds.clear(); },
    url(reference: string): string {
      const resource = find(reference);
      return resource?.url ?? resource?.entries?.[0]?.url
        ?? (reference.startsWith('sound:') ? '' : reference);
    },
  };
}
