/** Announce the initial greeting until signaling supplies fresher branding. */
export async function loadGridBranding(
  url: string, status: HTMLElement, setGridName: (name: string) => void,
  setStatus: (message: string) => void,
  isCurrent: () => boolean = () => true,
): Promise<void> {
  try {
    const response = await fetch(url, { cache: 'no-store' });
    if (!response.ok) return;
    const branding = await response.json();
    if (!isCurrent()) return;
    if (typeof branding?.gridName === 'string') setGridName(branding.gridName);
    if (!status.textContent && typeof branding?.welcomeMessage === 'string') {
      const welcome = branding.welcomeMessage.trim();
      if (welcome) setStatus(welcome);
    }
  } catch {
    // Leave the login controls available when the grid is offline.
  }
}
