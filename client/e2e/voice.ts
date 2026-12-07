import { spawn } from 'node:child_process';
import { createInterface } from 'node:readline';

export type Packet = { type: string } & Record<string, unknown>;

/** Starts voice_receiver.py as a logged-in grid player and returns its command channel. */
export async function startReceiver(username: string) {
  const child = spawn('uv', ['run', '--project', '../server', '--no-dev', '--with', 'livekit==1.1.20',
    'python', 'e2e/voice_receiver.py', username], { stdio: ['pipe', 'pipe', 'inherit'] });
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  const next = async () => {
    const line = await lines.next();
    if (line.done) throw new Error('The voice receiver exited.');
    return JSON.parse(line.value);
  };
  const call = async (command: object) => {
    child.stdin.write(JSON.stringify(command) + '\n');
    return next();
  };
  const ready: { id: string; identity: string; x: number } = await next();
  return {
    ...ready,
    /** Every frame LiveKit delivered from this publisher, and those carrying sound. */
    frames: async (identity: string): Promise<{ total: number; audible: number }> =>
      (await call({ cmd: 'frames' }))[identity] ?? { total: 0, audible: 0 },
    participants: (): Promise<string[]> => call({ cmd: 'participants' }),
    walk: (x: number): Promise<{ x: number; y: number }> => call({ cmd: 'walk', x }),
    send: (packet: Packet, reply: string): Promise<Packet> => call({ cmd: 'send', packet, await: reply }),
    stop: () => { child.stdin.end(); return new Promise(resolve => child.once('exit', resolve)); },
  };
}
