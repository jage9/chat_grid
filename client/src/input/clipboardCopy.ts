/** Write text to the system clipboard and return what to tell the person. */
export async function copyToClipboard(text: string): Promise<string> {
  try {
    await navigator.clipboard.writeText(text);
    return 'copied';
  } catch {
    return 'Could not copy. Check clipboard access and try again.';
  }
}
