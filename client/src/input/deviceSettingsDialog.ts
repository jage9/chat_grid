/** Manage focus and a local capture request for the native device controls. */
export function createDeviceSettingsDialog(deps: {
  dialog: HTMLElement;
  firstControl: HTMLElement;
  fallbackFocus: () => HTMLElement;
  ownsCapture: () => boolean;
  canCapture: () => boolean;
  ensureCapture: () => Promise<boolean>;
  canReleaseCapture: () => boolean;
  releaseCapture: () => void;
  populateDevices: () => Promise<void>;
}) {
  let generation = 0;
  let returnFocus: HTMLElement | null = null;
  let ownsCapture = false;
  const isOpen = () => !deps.dialog.classList.contains('hidden');
  return {
    isOpen,
    open(): void {
      if (isOpen()) return;
      returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      ownsCapture = deps.ownsCapture();
      deps.dialog.classList.remove('hidden');
      deps.firstControl.focus();
      const owner = ++generation;
      void (async () => {
        if (deps.canCapture()) await deps.ensureCapture();
        if (owner === generation) await deps.populateDevices();
      })();
    },
    close(): void {
      if (!isOpen()) return;
      generation += 1;
      deps.dialog.classList.add('hidden');
      if (ownsCapture && deps.canReleaseCapture()) deps.releaseCapture();
      ownsCapture = false;
      const target = returnFocus?.isConnected && !deps.dialog.contains(returnFocus) ? returnFocus : deps.fallbackFocus();
      returnFocus = null;
      target.focus();
      if (document.activeElement !== target) deps.fallbackFocus().focus();
    },
  };
}
