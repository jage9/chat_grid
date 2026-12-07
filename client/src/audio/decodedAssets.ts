import { audioDiagnostics } from './diagnostics';

/** A failed fetch can be retried; successful decodes are shared, never playback nodes. */
export class DecodedAssets {
  private readonly buffers = new Map<string, AudioBuffer>();
  private readonly pending = new Map<string, Promise<AudioBuffer>>();

  get(context: AudioContext, url: string): Promise<AudioBuffer> {
    const cached = this.buffers.get(url);
    if (cached) return Promise.resolve(cached);
    const loading = this.pending.get(url);
    if (loading) return loading;
    const request = fetch(url)
      .then((response) => {
        if (!response.ok) {
          audioDiagnostics.report({
            sourceId: `asset:${url}`, resource: url,
            kind: response.status === 404 || response.status === 410 ? 'missing-resource' : 'playback',
            detail: `HTTP ${response.status}`,
          });
          throw new Error(`Failed to fetch sample: ${url} (${response.status})`);
        }
        return response.arrayBuffer();
      })
      .then((data) => context.decodeAudioData(data).catch(error => {
        audioDiagnostics.report({ sourceId: `asset:${url}`, resource: url, kind: 'decode' });
        throw error;
      }))
      .then((buffer) => {
        this.buffers.set(url, buffer);
        return buffer;
      })
      .finally(() => this.pending.delete(url));
    this.pending.set(url, request);
    return request;
  }
}
