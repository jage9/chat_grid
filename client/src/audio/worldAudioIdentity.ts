/** Stable logical acoustic anchors, independent of playback instance identity. */
export const ITEM_AUDIO_ROLES = ['emit', 'cabin', 'instrument'] as const;
export const itemAudioId = (owner: string, role: typeof ITEM_AUDIO_ROLES[number] = 'emit'): string => `item:${owner}:${role}`;
/** The item that owns an item anchor, or undefined for any other anchor. */
export const itemAudioOwner = (anchor: string): string | undefined => /^item:(.+):(?:emit|cabin|instrument)$/.exec(anchor)?.[1];
export const ambianceAudioId = (owner: string): string => `ambiance:${owner}`;
export const travelatorAudioId = (peer: string): string => `peer:${peer}:travelator`;
export const soundAudioId = (playback: string): string => `sound:${playback}`;

export const voiceAudioId = (peer: string): string => `peer:${peer}:voice`;
