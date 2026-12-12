/**
 * Screen reader output through two hidden live regions, polite and assertive.
 *
 * Each line stays in its region until the next line or for HOLD_MS. Screen
 * readers read a live region some time after it changes, often after speaking
 * the key just pressed, so text cleared within a frame or two is regularly
 * missed: a menu walked at a steady pace loses every other item and a key's
 * reply goes unspoken. A repeated line is cleared and written on the next
 * frame so it counts as a change again.
 */

/** How long a line stays readable when nothing replaces it. */
export const HOLD_MS = 4_000;

const HIDDEN_STYLE = [
  'position:absolute', 'width:1px', 'height:1px', 'padding:0', 'margin:-1px',
  'overflow:hidden', 'clip:rect(0 0 0 0)', 'clip-path:inset(50%)', 'white-space:nowrap', 'border:0',
].join(';');

type Region = { element: HTMLElement | null; clear?: number; rewrite?: number };

export function createLiveRegions(idPrefix: string) {
  const regions: Record<'polite' | 'assertive', Region> = { polite: { element: null }, assertive: { element: null } };

  function element(kind: 'polite' | 'assertive'): HTMLElement {
    const region = regions[kind];
    // Recreated if the document was replaced, as tests do.
    if (region.element && document.body.contains(region.element)) return region.element;
    const created = document.createElement('div');
    created.id = `${idPrefix}-${kind}`;
    created.setAttribute('role', kind === 'polite' ? 'status' : 'alert');
    created.setAttribute('aria-live', kind);
    created.setAttribute('aria-atomic', 'true');
    created.setAttribute('style', HIDDEN_STYLE);
    document.body.appendChild(created);
    region.element = created;
    return created;
  }

  function cancel(region: Region): void {
    window.clearTimeout(region.clear);
    if (region.rewrite !== undefined) cancelAnimationFrame(region.rewrite);
    region.clear = region.rewrite = undefined;
  }

  function write(kind: 'polite' | 'assertive', text: string): void {
    const region = regions[kind];
    // Both regions exist from the first line, so screen readers have seen them before they change.
    element(kind === 'polite' ? 'assertive' : 'polite');
    const target = element(kind);
    cancel(region);
    const hold = () => {
      target.textContent = text;
      region.clear = window.setTimeout(() => { target.textContent = ''; region.clear = undefined; }, HOLD_MS);
    };
    if (target.textContent !== text) { hold(); return; }
    target.textContent = '';
    region.rewrite = requestAnimationFrame(() => { region.rewrite = undefined; hold(); });
  }

  return {
    /** Interrupting lines use the assertive region; others wait their turn. */
    speak(text: string, interrupt: boolean): void {
      write(interrupt ? 'assertive' : 'polite', text);
    },
    stop(): void {
      for (const region of Object.values(regions)) {
        cancel(region);
        if (region.element) region.element.textContent = '';
      }
    },
  };
}
