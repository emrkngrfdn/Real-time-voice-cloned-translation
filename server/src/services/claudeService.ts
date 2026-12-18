import { env } from '../config/env.js';

export class ClaudeApiError extends Error {
  public readonly statusCode: number;
  public readonly details?: unknown;

  constructor(message: string, statusCode = 502, details?: unknown) {
    super(message);
    this.name = 'ClaudeApiError';
    this.statusCode = statusCode;
    this.details = details;
  }
}

export interface TranslateInput {
  text: string;
  sourceLang: string;
  targetLang: string;
  mode?: 'draft' | 'final';
}

export interface TranslateResult {
  originalText: string;
  translatedText: string;
  model: string;
  mode: 'draft' | 'final';
  latencyMs: number;
}

const LANG_NAMES: Record<string, string> = {
  'tr-TR': 'Turkish',
  tr: 'Turkish',
  'en-US': 'English',
  'en-GB': 'English',
  en: 'English',
  'de-DE': 'German',
  de: 'German',
  'fr-FR': 'French',
  fr: 'French',
  'es-ES': 'Spanish',
  es: 'Spanish',
  'ar-SA': 'Arabic',
  ar: 'Arabic',
  'ru-RU': 'Russian',
  ru: 'Russian',
};

function normalizeLangName(code: string): string {
  return LANG_NAMES[code] || code;
}

export const claudeService = {
  /**
   * Kısa, düşük gecikmeli konuşma çevirisi.
   * mode='draft': Konuşma devam ederken (SOV->SVO yüklem beklenirken) hızlı taslak çeviri.
   * mode='final': Cümle bittiğinde tam gramer uyumlu kesin çeviri.
   */
  async translate(input: TranslateInput): Promise<TranslateResult> {
    if (!env.anthropicApiKey) {
      throw new ClaudeApiError(
        'ANTHROPIC_API_KEY tanımlı değil. Lütfen .env dosyasını doldurun.',
        503,
      );
    }

    const cleanText = input.text.trim();
    if (!cleanText) {
      throw new ClaudeApiError('Çevrilecek metin boş olamaz.', 400);
    }

    const mode: 'draft' | 'final' = input.mode === 'draft' ? 'draft' : 'final';
    const srcName = normalizeLangName(input.sourceLang);
    const tgtName = normalizeLangName(input.targetLang);

    const systemPrompt =
      mode === 'draft'
        ? 'You are an ultra-low-latency simultaneous voice translator. The user is still mid-sentence (possibly SOV word order). Translate only the partial phrase naturally without inventing unstated endings. Return ONLY the translated text, no quotes or notes.'
        : 'You are a real-time voice call translator. Convert the complete utterance into natural, grammatically accurate target language (properly reordering SOV/SVO grammar). Return ONLY the translated text, no quotes, no explanations, no prefixes.';

    const startedAt = Date.now();
    const response = await fetch(env.anthropicApiUrl, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'x-api-key': env.anthropicApiKey,
        'anthropic-version': '2023-06-01',
      },
      body: JSON.stringify({
        model: env.anthropicModel,
        max_tokens: mode === 'draft' ? 96 : 256,
        system: systemPrompt,
        messages: [
          {
            role: 'user',
            content: `Translate from ${srcName} to ${tgtName}:\n${cleanText}`,
          },
        ],
      }),
    });

    const rawText = await response.text();
    if (!response.ok) {
      throw new ClaudeApiError(
        `Claude API hatası (HTTP ${response.status})`,
        response.status,
        rawText,
      );
    }

    let parsed: { content?: Array<{ type?: string; text?: string }> };
    try {
      parsed = JSON.parse(rawText);
    } catch {
      throw new ClaudeApiError('Claude API geçersiz JSON döndürdü.', 502, rawText);
    }

    const translatedText = (parsed.content || [])
      .filter((block) => block.type === 'text' && block.text)
      .map((block) => block.text)
      .join(' ')
      .trim();

    if (!translatedText) {
      throw new ClaudeApiError('Claude API boş çeviri döndürdü.', 502, parsed);
    }

    return {
      originalText: cleanText,
      translatedText,
      model: env.anthropicModel,
      mode,
      latencyMs: Date.now() - startedAt,
    };
  },
};
