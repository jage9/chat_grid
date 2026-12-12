import type { AnnouncementOutput, SpeechSettings } from '../announcements';
import { restoreMenuRowIndex } from './listController';
import { announcePropertyAdjustment, formatPropertyRow } from './propertyControls';

const OUTPUT_LABELS: Record<AnnouncementOutput, string> = { aria: 'Screen reader', tts: 'Built-in speech' };
/** Levels shown as percentages, where 50 is normal rate and pitch. */
const LEVELS = [
  { level: 'rate', id: 'speechRate', label: 'Speech rate', min: 0 },
  { level: 'pitch', id: 'speechPitch', label: 'Speech pitch', min: 0 },
  // A floor keeps a player from silencing the only speech they hear.
  { level: 'volume', id: 'speechVolume', label: 'Speech volume', min: 5 },
] as const;
const UNAVAILABLE = "Built-in speech isn't available in this browser, so announcements use your screen reader.";
const NO_VOICES = 'Announcements use your screen reader until the browser offers voices.';
const REFUSED = 'Built-in speech failed. Announcements use your screen reader. Switch to Screen reader and back to retry.';

function addLabel(container: HTMLElement, id: string, text: string): void {
  const label = document.createElement('label');
  label.htmlFor = id;
  label.textContent = text;
  container.append(label);
}

/**
 * Adds native announcement output, voice and level controls to the Settings dialog.
 * Built-in speech confirms focus and accepted values. Screen readers read native controls directly.
 */
export function createSpeechSettingsControls(deps: {
  container: HTMLElement;
  speech: SpeechSettings;
  blip: () => void;
}) {
  const { container, speech } = deps;
  const confirm = speech.confirm;

  addLabel(container, 'speechOutputSelect', 'Announcement output');
  const output = document.createElement('select');
  output.id = 'speechOutputSelect';
  output.setAttribute('aria-describedby', 'speechOutputNote');
  const builtIn = new Option(OUTPUT_LABELS.tts, 'tts');
  output.append(new Option(OUTPUT_LABELS.aria, 'aria'), builtIn);
  const note = document.createElement('p');
  note.id = 'speechOutputNote';
  note.className = 'settings-note';
  container.append(output, note);

  addLabel(container, 'speechVoiceSelect', 'Speech voice');
  const voice = document.createElement('select');
  voice.id = 'speechVoiceSelect';
  const missing = new Option('Saved voice unavailable (using browser default)');
  missing.disabled = true;
  container.append(voice);

  const ranges = LEVELS.map(({ level, id, label, min }) => {
    addLabel(container, id, label);
    const row = document.createElement('div');
    row.className = 'settings-range';
    const input = document.createElement('input');
    Object.assign(input, { type: 'range', id, min: String(min), max: '100', step: '5' });
    // The native range already reports its value to screen readers.
    const shown = document.createElement('span');
    shown.setAttribute('aria-hidden', 'true');
    row.append(input, shown);
    container.append(row);
    const show = () => {
      shown.textContent = `${input.value}%`;
      input.setAttribute('aria-valuetext', `${input.value} percent`);
    };
    input.addEventListener('focus', () => confirm(formatPropertyRow(label, `${input.value} percent`)));
    input.addEventListener('input', () => {
      speech.setLevel(level, Number(input.value) / 100);
      show();
      announcePropertyAdjustment({ updateStatus: confirm, cue: deps.blip }, `${input.value} percent`);
    });
    return { level, input, show };
  });

  const selectedText = (select: HTMLSelectElement) => select.selectedOptions[0]?.text ?? '';
  output.addEventListener('focus', () => confirm(formatPropertyRow('Announcement output', selectedText(output))));
  output.addEventListener('change', () => {
    speech.setOutput(output.value === 'tts' ? 'tts' : 'aria');
    render();
    confirm(selectedText(output));
  });
  voice.addEventListener('focus', () => confirm(formatPropertyRow('Speech voice', selectedText(voice))));
  voice.addEventListener('change', () => {
    speech.setVoiceId(voice.value);
    missing.remove();
    confirm(selectedText(voice));
  });

  /** Shows the saved preferences and the voices the browser offers now. */
  function render(): void {
    const voices = speech.getVoices();
    // Keep Screen reader selectable during fallback so players can save it.
    const preferred = speech.getPreferredOutput();
    const active = speech.getOutput() === 'tts';
    output.value = preferred;
    builtIn.disabled = preferred !== 'tts' && voices.length === 0;
    if (!speech.supported) note.textContent = UNAVAILABLE;
    else if (!voices.length) note.textContent = NO_VOICES;
    else note.textContent = preferred === 'tts' && !active ? REFUSED : '';
    note.hidden = !note.textContent;
    if (!active && container.contains(document.activeElement)) output.focus();
    const choices = [{ id: '', name: 'Browser default', language: null }, ...voices];
    voice.replaceChildren(...choices.map(entry => new Option(entry.language ? `${entry.name} (${entry.language})` : entry.name, entry.id)));
    const saved = speech.getVoiceId();
    const index = restoreMenuRowIndex(choices, saved, 0);
    // Keep Browser default selectable even while it's the temporary fallback.
    if (saved && index === 0) voice.prepend(missing);
    voice.selectedIndex = index;
    voice.disabled = !active;
    for (const range of ranges) {
      range.input.value = String(Math.round(speech.getLevel(range.level) * 100));
      range.input.disabled = !active;
      range.show();
    }
  }

  speech.onAvailabilityChange(render);
  render();
}
