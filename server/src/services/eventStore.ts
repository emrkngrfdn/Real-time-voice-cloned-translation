import type { Response } from 'express';

export interface StoredWebhookEvent {
  id: string;
  receivedAt: string;
  payload: unknown;
}

const MAX_EVENTS = 100;

class EventStore {
  private events: StoredWebhookEvent[] = [];
  private subscribers = new Set<Response>();

  public push(payload: unknown): StoredWebhookEvent {
    const entry: StoredWebhookEvent = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      receivedAt: new Date().toISOString(),
      payload,
    };

    this.events.unshift(entry);
    if (this.events.length > MAX_EVENTS) {
      this.events.length = MAX_EVENTS;
    }

    const serialized = `data: ${JSON.stringify(entry)}\n\n`;
    for (const res of this.subscribers) {
      res.write(serialized);
    }

    return entry;
  }

  public list(): StoredWebhookEvent[] {
    return this.events;
  }

  public subscribe(res: Response): void {
    this.subscribers.add(res);
    res.on('close', () => {
      this.subscribers.delete(res);
    });
  }
}

export const eventStore = new EventStore();
