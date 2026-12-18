export type SixGWsState = 'disconnected' | 'connecting' | 'connected' | 'error';

export interface SixGTelemetry {
  layer: string;
  snrDb: number | null;
  latencyMs: number | null;
  packetLossPct: number | null;
  semComSavingPct: number | null;
  scenario: string | null;
  updatedAt: string;
}

export interface SixGIncomingMessage {
  id: string;
  source: 'voice_translation' | 'lip_reading' | string;
  text: string;
  layer?: string;
  latencyMs?: number;
  semComSavingPct?: number;
  receivedAt: string;
}

export interface SixGStreamCallbacks {
  onStateChange: (state: SixGWsState) => void;
  onTelemetry: (telemetry: SixGTelemetry) => void;
  onMessage: (msg: SixGIncomingMessage) => void;
}

function pickNumber(obj: Record<string, unknown>, keys: string[]): number | null {
  for (const k of keys) {
    const val = obj[k];
    if (typeof val === 'number' && Number.isFinite(val)) return val;
    if (typeof val === 'string' && val.trim() !== '' && Number.isFinite(Number(val))) {
      return Number(val);
    }
  }
  return null;
}

function pickString(obj: Record<string, unknown>, keys: string[]): string | null {
  for (const k of keys) {
    const val = obj[k];
    if (typeof val === 'string' && val.trim()) return val.trim();
  }
  return null;
}

/**
 * Grup 9 - 6G Simülasyon WebSocket Akışı İstemcisi
 * Varsayılan adres: wss://grup9.solveline.com.tr/ws/6g/stream
 * Hem canlı 6G telemetrisini (2-4 Hz) hem de iletilen mesajları (voice_translation / lip_reading) işler.
 */
export class SixGStreamClient {
  private ws: WebSocket | null = null;
  private url = '';
  private shouldReconnect = false;
  private reconnectTimer: number | null = null;
  private reconnectAttempt = 0;
  private callbacks: SixGStreamCallbacks;

  constructor(callbacks: SixGStreamCallbacks) {
    this.callbacks = callbacks;
  }

  public connect(url: string): void {
    if (!url.trim()) return;
    this.disconnect();

    this.url = url.trim();
    this.shouldReconnect = true;
    this.reconnectAttempt = 0;
    this.openSocket();
  }

  public disconnect(): void {
    this.shouldReconnect = false;
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.ws) {
      try {
        this.ws.onclose = null;
        this.ws.onerror = null;
        this.ws.close();
      } catch {
        // Zaten kapalı olabilir
      }
      this.ws = null;
    }
    this.callbacks.onStateChange('disconnected');
  }

  private openSocket(): void {
    this.callbacks.onStateChange('connecting');
    try {
      const ws = new WebSocket(this.url);
      this.ws = ws;

      ws.onopen = () => {
        this.reconnectAttempt = 0;
        this.callbacks.onStateChange('connected');
      };

      ws.onmessage = (event) => {
        this.handleRawPayload(String(event.data || ''));
      };

      ws.onerror = () => {
        this.callbacks.onStateChange('error');
      };

      ws.onclose = () => {
        this.callbacks.onStateChange('disconnected');
        if (this.shouldReconnect) {
          const delay = Math.min(1000 * Math.pow(1.6, this.reconnectAttempt), 12000);
          this.reconnectAttempt += 1;
          this.reconnectTimer = window.setTimeout(() => this.openSocket(), delay);
        }
      };
    } catch {
      this.callbacks.onStateChange('error');
    }
  }

  private handleRawPayload(raw: string): void {
    let parsed: Record<string, unknown>;
    try {
      const json = JSON.parse(raw);
      if (!json || typeof json !== 'object') return;
      parsed = json as Record<string, unknown>;
    } catch {
      return;
    }

    // FastAPI servisi veriyi { type, data } veya düz obje olarak gönderebilir; ikisini de destekle
    const inner =
      parsed.data && typeof parsed.data === 'object'
        ? (parsed.data as Record<string, unknown>)
        : parsed.message && typeof parsed.message === 'object'
          ? (parsed.message as Record<string, unknown>)
          : parsed;

    // 1. İletilen mesaj kontrolü (source + text varsa altyazı/TTS kuyruğuna düş)
    const text = pickString(inner, ['text', 'translated_text', 'content']);
    const source = pickString(inner, ['source', 'module']);
    if (text && (source || parsed.type === 'message' || parsed.type === 'transmit')) {
      this.callbacks.onMessage({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        source: source || 'voice_translation',
        text,
        layer: pickString(inner, ['layer', 'active_layer', 'channel_layer']) || undefined,
        latencyMs: pickNumber(inner, ['latency_ms', 'latency', 'delay_ms']) ?? undefined,
        semComSavingPct:
          pickNumber(inner, ['semcom_saving_pct', 'data_saving_pct', 'saving_percent']) ??
          undefined,
        receivedAt: new Date().toLocaleTimeString('tr-TR'),
      });
    }

    // 2. Canlı 6G telemetri kontrolü (katman / SNR / gecikme)
    const layer = pickString(inner, ['active_layer', 'layer', 'channel', 'current_layer']);
    const snrDb = pickNumber(inner, ['snr_db', 'snr']);
    const latencyMs = pickNumber(inner, ['latency_ms', 'latency', 'delay_ms']);
    if (layer || snrDb !== null || latencyMs !== null) {
      this.callbacks.onTelemetry({
        layer: layer || '6G',
        snrDb,
        latencyMs,
        packetLossPct: pickNumber(inner, ['packet_loss', 'packet_loss_pct', 'loss']),
        semComSavingPct: pickNumber(inner, [
          'semcom_saving_pct',
          'data_saving_pct',
          'saving_percent',
          'semcom_savings',
        ]),
        scenario: pickString(inner, ['scenario', 'mode']),
        updatedAt: new Date().toLocaleTimeString('tr-TR'),
      });
    }
  }
}
