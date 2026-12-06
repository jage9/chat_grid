import { expect, it } from 'vitest';
import fixtures from './world-audio-identities.fixture.json';
import { ambianceAudioId, itemAudioId, travelatorAudioId } from './worldAudioIdentity';

it('shares stable logical identities with the server catalogue', () => {
  for (const fixture of fixtures) {
    const identity = fixture.kind === 'item' ? itemAudioId(fixture.owner, fixture.role as 'emit' | 'cabin' | 'instrument')
      : fixture.kind === 'ambiance' ? ambianceAudioId(fixture.owner) : travelatorAudioId(fixture.owner);
    expect(identity).toBe(fixture.id);
  }
});
