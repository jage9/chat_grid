/** Stable logical acoustic anchors, independent of playback instance identity. */
export const itemAudioId = (owner: string, role: 'emit' | 'cabin' | 'instrument' = 'emit'): string => `item:${owner}:${role}`;
export const ambianceAudioId = (owner: string): string => `ambiance:${owner}`;
export const travelatorAudioId = (peer: string): string => `peer:${peer}:travelator`;
export const soundAudioId = (playback: string): string => `sound:${playback}`;

export const voiceAudioId = (peer: string): string => `peer:${peer}:voice`;
