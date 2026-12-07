import { z } from 'zod';
import schemas from './generated/requestSchemas.json';

/** Schemas come from installed server registrations, including item packages. */
export class RegisteredRequests {
  private readonly validators = new Map<string, z.ZodType>();

  constructor(private readonly registered: Readonly<Record<string, Parameters<typeof z.fromJSONSchema>[0]>> = schemas as Readonly<Record<string, Parameters<typeof z.fromJSONSchema>[0]>>) {}

  accepts(payload: unknown): boolean {
    if (!payload || typeof payload !== 'object' || !('type' in payload) || typeof payload.type !== 'string') return false;
    const schema = Object.hasOwn(this.registered, payload.type) ? this.registered[payload.type] : undefined;
    if (!schema) return false;
    let validator = this.validators.get(payload.type);
    if (!validator) {
      validator = z.fromJSONSchema(schema);
      this.validators.set(payload.type, validator);
    }
    return validator.safeParse(payload).success;
  }
}

export const registeredRequests = new RegisteredRequests();
