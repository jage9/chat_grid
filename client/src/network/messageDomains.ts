import type { IncomingMessage } from './protocol';

type PacketType = IncomingMessage['type'];
type Packet<T extends PacketType> = Extract<IncomingMessage, { type: T }>;

/** Typed domain registration preserves a single validated envelope and ordered dispatch. */
export class MessageDomains {
  private readonly handlers = new Map<PacketType, (message: IncomingMessage) => void | Promise<void>>();

  register<T extends PacketType>(type: T, handler: (message: Packet<T>) => void | Promise<void>): void {
    if (this.handlers.has(type)) throw new Error(`Duplicate packet handler: ${type}`);
    this.handlers.set(type, message => handler(message as Packet<T>));
  }

  has(type: PacketType): boolean {
    return this.handlers.has(type);
  }

  async dispatch(message: IncomingMessage): Promise<boolean> {
    const handler = this.handlers.get(message.type);
    if (!handler) return false;
    await handler(message);
    return true;
  }
}
