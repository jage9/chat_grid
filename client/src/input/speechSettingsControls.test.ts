// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createAnnouncements } from "../announcements";
import { SettingsStore } from "../settings/settingsStore";
import { installFakeSpeechSynthesis, VOICES } from "../speechSynthesis.fixture";
import { createSpeechSettingsControls } from "./speechSettingsControls";

describe("speech settings controls", () => {
  beforeEach(() => { vi.useFakeTimers(); document.body.replaceChildren(); localStorage.clear(); });
  afterEach(() => { vi.clearAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals(); });

  function setup() {
    document.body.replaceChildren();
    const status = document.createElement("div");
    const history = document.createElement("section");
    const container = document.createElement("div");
    document.body.append(status, history, container);
    const announcements = createAnnouncements({ status, history, storage: new SettingsStore().speech });
    const blip = vi.fn();
    createSpeechSettingsControls({ container, speech: announcements.speechSettings, blip });
    return { announcements, blip, status };
  }

  function control<T extends HTMLElement = HTMLSelectElement>(label: string): T {
    const element = Array.from(document.querySelectorAll("label")).find(entry => entry.textContent === label);
    expect(element, `label ${label}`).toBeDefined();
    return document.getElementById(element!.htmlFor) as T;
  }

  function choose(select: HTMLSelectElement | HTMLInputElement, value: string, event = "change") {
    select.focus();
    select.value = value;
    select.dispatchEvent(new Event(event, { bubbles: true }));
  }

  const optionLabels = (select: HTMLSelectElement) => Array.from(select.options, option => option.text);
  const note = () => document.getElementById(control("Announcement output").getAttribute("aria-describedby")!)!;

  it("defaults to the screen reader with labelled native controls and stays silent itself", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    const app = setup();
    const output = control("Announcement output");
    const voice = control("Speech voice");
    const rate = control<HTMLInputElement>("Speech rate");
    const volume = control<HTMLInputElement>("Speech volume");
    expect(output.value).toBe("aria");
    expect(optionLabels(output)).toEqual(["Screen reader", "Built-in speech"]);
    expect(optionLabels(voice)).toEqual(["Browser default", "Alex (en-US)", "Amélie (fr-CA)"]);
    expect([rate.type, rate.min, rate.max, rate.step, rate.value]).toEqual(["range", "0", "100", "5", "50"]);
    expect([control<HTMLInputElement>("Speech pitch").value, volume.min, volume.value]).toEqual(["50", "5", "100"]);
    expect(rate.parentElement!.textContent).toContain("50%");
    expect([voice, rate, volume].every(element => (element as HTMLInputElement).disabled)).toBe(true);
    expect(note().hidden).toBe(true);

    output.focus();
    choose(output, "aria");
    expect(document.querySelector('#chgrid-speech-assertive')?.textContent ?? '').toBe('');
    expect(app.blip).not.toHaveBeenCalled();
    expect(tts.texts()).toEqual([]);
  });

  it("confirms choices once through built-in speech and restores them after a reload", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    const app = setup();
    choose(control("Announcement output"), "tts");
    expect(tts.texts()).toEqual(["Built-in speech"]);

    const rate = control<HTMLInputElement>("Speech rate");
    expect(rate.disabled).toBe(false);
    rate.focus();
    expect(tts.texts().at(-1)).toBe("Speech rate: 50 percent");
    choose(rate, "75", "input");
    expect(tts.texts().slice(-2)).toEqual(["Speech rate: 50 percent", "75 percent"]);
    expect(tts.spoken.at(-1)?.rate).toBe(1.5);
    expect(rate.parentElement!.textContent).toContain("75%");
    expect(rate.getAttribute("aria-valuetext")).toBe("75 percent");
    expect(app.blip).toHaveBeenCalledOnce();

    choose(control("Speech voice"), "urn:amelie");
    expect(tts.spoken.at(-1)).toMatchObject({ text: "Amélie (fr-CA)", voice: VOICES[1] });
    choose(control<HTMLInputElement>("Speech volume"), "40", "input");
    expect(tts.spoken.at(-1)).toMatchObject({ text: "40 percent", volume: 0.4 });
    expect(tts.texts()).toEqual([
      "Built-in speech", "Speech rate: 50 percent", "75 percent",
      "Speech voice: Browser default", "Amélie (fr-CA)", "Speech volume: 100 percent", "40 percent",
    ]);

    setup();
    expect([control("Announcement output").value, control("Speech voice").value]).toEqual(["tts", "urn:amelie"]);
    expect([control<HTMLInputElement>("Speech rate").value, control<HTMLInputElement>("Speech volume").value]).toEqual(["75", "40"]);
  });

  it("waits for voices without stranding the player and keeps the browser default selectable", () => {
    const tts = installFakeSpeechSynthesis([]);
    setup();
    const output = control("Announcement output");
    expect(output.options[1].disabled).toBe(true);
    expect(note().hidden).toBe(false);
    expect(note().textContent).toBe("Announcements use your screen reader until the browser offers voices.");

    tts.loadVoices(VOICES);
    expect(output.options[1].disabled).toBe(false);
    expect(note().hidden).toBe(true);
    choose(output, "tts");
    const voice = control("Speech voice");
    choose(voice, "urn:alex");
    choose(voice, "");
    expect(tts.texts().at(-1)).toBe("Browser default");
    expect(tts.spoken.at(-1)?.voice).toBeNull();
    setup();
    expect(control("Speech voice").value).toBe("");
  });

  it("lets the player choose Browser default while the saved voice is missing", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    setup();
    choose(control("Announcement output"), "tts");
    const voice = control("Speech voice");
    choose(voice, "urn:alex");
    tts.loadVoices([VOICES[1]]);
    expect(voice.selectedOptions[0].text).toBe("Saved voice unavailable (using browser default)");
    expect(voice.selectedOptions[0].disabled).toBe(true);
    choose(voice, "");
    tts.loadVoices(VOICES);
    expect(voice.selectedOptions[0].text).toBe("Browser default");
  });

  it("keeps keyboard focus in Settings and lets the player opt out while voices are unavailable", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    setup();
    const output = control("Announcement output");
    choose(output, "tts");
    control("Speech voice").focus();
    tts.loadVoices([]);
    expect(document.activeElement).toBe(output);
    expect(document.querySelector("#chgrid-speech-assertive")?.textContent ?? "").toBe("");
    choose(output, "aria");
    tts.loadVoices(VOICES);
    expect(output.value).toBe("aria");
  });

  it("explains unavailable built-in speech and keeps screen reader output", () => {
    const app = setup();
    const output = control("Announcement output");
    expect(output.value).toBe("aria");
    expect(output.options[1].disabled).toBe(true);
    expect(note().hidden).toBe(false);
    expect(note().textContent).toBe("Built-in speech isn't available in this browser, so announcements use your screen reader.");
    choose(output, "tts");
    expect(app.announcements.speechSettings.getOutput()).toBe("aria");
    expect(output.value).toBe("aria");
  });

  it("keeps Settings usable when the browser refuses to list voices", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    tts.synthesis.getVoices = () => { throw new Error("blocked"); };
    setup();
    expect(control("Announcement output").options[1].disabled).toBe(true);
    expect(note().hidden).toBe(false);
  });

  it("explains a failed opt-in and lets the player save Screen reader even if speech keeps failing", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    setup();
    tts.synthesis.speak.mockImplementation(() => { throw new Error("blocked"); });
    const output = control("Announcement output");
    choose(output, "tts");
    expect(output.value).toBe("tts");
    expect(note().textContent).toBe("Built-in speech failed. Announcements use your screen reader. Switch to Screen reader and back to retry.");
    expect(control("Speech voice").disabled).toBe(true);
    expect(document.querySelector("#chgrid-speech-assertive")?.textContent).toBe("Using screen reader.");
    choose(output, "aria");
    expect(note().hidden).toBe(true);
    setup();
    expect(control("Announcement output").value).toBe("aria");
  });

  it("updates an open dialog when incoming speech fails and lets the player retry", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    const { announcements } = setup();
    const output = control("Announcement output");
    choose(output, "tts");
    control("Speech voice").focus();
    announcements.announce("Incoming line");
    tts.synthesis.speak.mockImplementationOnce(() => { throw new Error("blocked"); });
    vi.advanceTimersByTime(16);
    expect(output.value).toBe("tts");
    expect(note().textContent).toContain("Announcements use your screen reader.");
    expect(control("Speech voice").disabled).toBe(true);
    expect(document.activeElement).toBe(output);
    expect(document.querySelector("#chgrid-speech-polite")?.textContent).toBe("Incoming line");
    choose(output, "aria");
    choose(output, "tts");
    expect(note().hidden).toBe(true);
    expect(tts.texts().at(-1)).toBe("Built-in speech");
  });

  it("delivers the line even if looking up a selected voice starts throwing", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    const { announcements } = setup();
    choose(control("Announcement output"), "tts");
    choose(control("Speech voice"), "urn:alex");
    tts.synthesis.getVoices = () => { throw new Error("voices blocked"); };
    announcements.announce("Incoming line");
    vi.advanceTimersByTime(16);
    expect(document.querySelector("#chgrid-speech-polite")?.textContent).toBe("Incoming line");
    expect(control("Speech voice").disabled).toBe(true);
    expect(document.activeElement).toBe(control("Announcement output"));
  });

  it("keeps the visible status and avoids duplicate native feedback on a failed interrupt", () => {
    const tts = installFakeSpeechSynthesis(VOICES);
    const { announcements, status } = setup();
    choose(control("Announcement output"), "tts");
    announcements.announce("Incoming line");
    tts.synthesis.speak.mockImplementationOnce(() => { throw new Error("blocked"); });
    control("Speech voice").focus();
    expect(document.querySelector("#chgrid-speech-polite")?.textContent).toBe("Incoming line");
    expect(document.querySelector("#chgrid-speech-assertive")?.textContent).toBe("Using screen reader.");
    expect(status.textContent).toBe("Incoming line");
  });
});
