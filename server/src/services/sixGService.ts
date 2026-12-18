import { env } from '../config/env.js';

export interface SixGTransmitPayload {
  source: 'voice_translation' | 'lip_reading';
  text: string;
  raw_media_kb: number;
  target_phone?: string;
}

export interface SixGTransmitResult {
  endpoint: string;
  ok: boolean;
  status: number;
  latencyMs: number;
  data: unknown;
}

export const sixGService = {
  /**
   * Grup 9 - 6G Simülasyon Servisi kontratına birebir uyumlu iletim:
   * POST https://grup9.solveline.com.tr/api/6g/transmit
   * Body: {"source": "voice_translation", "text": "<çevrilen_metin>", "raw_media_kb": 1200, "target_phone": "<opsiyonel>"}
   */
  async transmit(payload: SixGTransmitPayload): Promise<SixGTransmitResult> {
    const endpoint = `${env.sixGApiUrl}/api/6g/transmit`;
    const startedAt = Date.now();

    const body: Record<string, unknown> = {
      source: payload.source,
      text: payload.text,
      raw_media_kb: payload.raw_media_kb ?? 1200,
      target_phone: payload.target_phone?.trim() || '',
    };

    const response = await fetch(endpoint, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
    });

    const rawText = await response.text();
    let parsed: unknown = rawText;
    try {
      parsed = rawText ? JSON.parse(rawText) : null;
    } catch {
      parsed = rawText;
    }

    return {
      endpoint,
      ok: response.ok,
      status: response.status,
      latencyMs: Date.now() - startedAt,
      data: parsed,
    };
  },
};
