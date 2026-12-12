import { vi } from "vitest";

type FakeVoice = { voiceURI: string; name: string; lang: string };

/** Records utterances instead of speaking. Restore globals with vi.unstubAllGlobals(). */
export function installFakeSpeechSynthesis(initialVoices: FakeVoice[] = []) {
  let voices = initialVoices;
  const spoken: Array<{ text: string; voice: FakeVoice | null; rate: number; pitch: number; volume: number }> = [];
  const events = new EventTarget();
  class FakeUtterance {
    voice: FakeVoice | null = null;
    rate = 1;
    pitch = 1;
    volume = 1;
    constructor(public text: string) {}
  }
  const synthesis = {
    speak: vi.fn((utterance: FakeUtterance) => {
      spoken.push({ text: utterance.text, voice: utterance.voice, rate: utterance.rate, pitch: utterance.pitch, volume: utterance.volume });
    }),
    cancel: vi.fn(),
    getVoices: () => voices,
    addEventListener: events.addEventListener.bind(events),
    removeEventListener: events.removeEventListener.bind(events),
  };
  vi.stubGlobal("speechSynthesis", synthesis);
  vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
  return {
    synthesis,
    /** Texts spoken aloud, skipping silent priming utterances. */
    texts: () => spoken.filter(entry => entry.volume > 0).map(entry => entry.text),
    spoken,
    loadVoices(next: FakeVoice[]) {
      voices = next;
      events.dispatchEvent(new Event("voiceschanged"));
    },
  };
}

export const VOICES = [
  { voiceURI: "urn:alex", name: "Alex", lang: "en-US" },
  { voiceURI: "urn:amelie", name: "Amélie", lang: "fr-CA" },
];
