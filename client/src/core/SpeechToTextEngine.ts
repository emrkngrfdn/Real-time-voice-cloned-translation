interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: {
    length: number;
    [index: number]: {
      isFinal: boolean;
      0: { transcript: string };
    };
  };
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error?: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

export interface SttCallbacks {
  onInterim: (text: string) => void;
  onFinal: (text: string) => void;
  onError: (message: string) => void;
  onStateChange: (listening: boolean) => void;
}

const TAIL_FLUSH_MS = 750;
const MAX_UNCOMMITTED_WORDS = 12;
const MIN_CLAUSE_WORDS = 6;
const DEDUP_WINDOW_MS = 6000;

const CLAUSE_BREAK_WORDS = new Set([
  've',
  'ama',
  'fakat',
  'çünkü',
  'sonra',
  'ancak',
  'ayrıca',
  'yüzden',
  'and',
  'but',
  'because',
  'then',
  'so',
  'however',
]);

/**
 * Tekrarlama (Spam) Korumalı + Beklemesiz Yan Cümle Kesmeli STT Motoru:
 * - Her resultIndex kendi committedWordCount değerini Map'te tutar (asla sıfırlanmaz).
 * - Aynı metin 6 saniye içinde tekrar gelirse otomatik elenir (dedup).
 * - Bağlaç veya 8 kelime sınırında beklemeden sadece yeni dilimi (delta) gönderir.
 */
export class SpeechToTextEngine {
  private recognition: SpeechRecognitionLike | null = null;
  private shouldListen = false;
  private lang = 'tr-TR';
  private callbacks: SttCallbacks;

  private committedByIdx = new Map<number, number>();
  private recentSent = new Map<string, number>();
  private tailTimer: number | null = null;

  constructor(callbacks: SttCallbacks) {
    this.callbacks = callbacks;
  }

  public static isSupported(): boolean {
    const win = window as unknown as {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
    return Boolean(win.SpeechRecognition || win.webkitSpeechRecognition);
  }

  public start(lang: string): void {
    const win = window as unknown as {
      SpeechRecognition?: SpeechRecognitionCtor;
      webkitSpeechRecognition?: SpeechRecognitionCtor;
    };
    const Ctor = win.SpeechRecognition || win.webkitSpeechRecognition;

    if (!Ctor) {
      this.callbacks.onError(
        'Tarayıcınız Web Speech API (STT) desteklemiyor. Chrome veya Edge kullanın.',
      );
      return;
    }

    this.lang = lang;
    this.shouldListen = true;
    this.committedByIdx.clear();
    this.spawnRecognition(Ctor);
  }

  public setLanguage(lang: string): void {
    this.lang = lang;
    if (this.shouldListen) {
      this.stop();
      this.start(lang);
    }
  }

  public stop(): void {
    this.shouldListen = false;
    this.clearTailTimer();
    if (this.recognition) {
      try {
        this.recognition.onend = null;
        this.recognition.stop();
      } catch {
        // Zaten durdurulmuş olabilir
      }
      this.recognition = null;
    }
    this.committedByIdx.clear();
    this.callbacks.onInterim('');
    this.callbacks.onStateChange(false);
  }

  private clearTailTimer(): void {
    if (this.tailTimer !== null) {
      window.clearTimeout(this.tailTimer);
      this.tailTimer = null;
    }
  }

  private emitUnique(chunk: string): void {
    const clean = chunk.trim();
    if (!clean) return;
    const norm = clean.toLowerCase().replace(/[^\wçğıöşü\s]/g, '').replace(/\s+/g, ' ').trim();
    if (!norm) return;

    const now = Date.now();
    // Eski kayıtları temizle
    for (const [k, ts] of this.recentSent.entries()) {
      if (now - ts > DEDUP_WINDOW_MS) this.recentSent.delete(k);
    }
    if (this.recentSent.has(norm)) return;

    this.recentSent.set(norm, now);
    this.callbacks.onFinal(clean);
  }

  private isClauseBreak(word: string): boolean {
    if (/[.,!?;:]$/.test(word)) return true;
    const clean = word.toLowerCase().replace(/[^a-zçğıöşü]/g, '');
    return CLAUSE_BREAK_WORDS.has(clean);
  }

  private processWords(idx: number, fullText: string, isFinal: boolean): void {
    const words = fullText.trim().split(/\s+/).filter(Boolean);
    let committed = this.committedByIdx.get(idx) ?? 0;
    if (words.length < committed) {
      committed = words.length;
    }

    // 1. Beklemesiz anında dilimleme (bağlaç veya 8 kelime)
    while (words.length - committed >= MIN_CLAUSE_WORDS) {
      const remaining = words.slice(committed);
      if (remaining.length >= MAX_UNCOMMITTED_WORDS) {
        const chunk = remaining.slice(0, MAX_UNCOMMITTED_WORDS).join(' ');
        committed += MAX_UNCOMMITTED_WORDS;
        this.committedByIdx.set(idx, committed);
        this.clearTailTimer();
        this.emitUnique(chunk);
        continue;
      }

      const lastWord = remaining[remaining.length - 1];
      if (this.isClauseBreak(lastWord)) {
        const chunk = remaining.join(' ');
        committed += remaining.length;
        this.committedByIdx.set(idx, committed);
        this.clearTailTimer();
        this.emitUnique(chunk);
        continue;
      }
      break;
    }

    const tail = words.slice(committed).join(' ').trim();

    if (isFinal) {
      this.clearTailTimer();
      if (tail) {
        this.committedByIdx.set(idx, words.length);
        this.emitUnique(tail);
      }
      this.callbacks.onInterim('');
      return;
    }

    this.callbacks.onInterim(tail);
    this.clearTailTimer();
    if (tail) {
      const expectedCommitted = committed;
      const tailWordsCount = words.length - committed;
      this.tailTimer = window.setTimeout(() => {
        if ((this.committedByIdx.get(idx) ?? 0) === expectedCommitted) {
          this.committedByIdx.set(idx, expectedCommitted + tailWordsCount);
          this.callbacks.onInterim('');
          this.emitUnique(tail);
        }
      }, TAIL_FLUSH_MS);
    }
  }

  private spawnRecognition(Ctor: SpeechRecognitionCtor): void {
    const rec = new Ctor();
    rec.lang = this.lang;
    rec.continuous = true;
    rec.interimResults = true;

    rec.onresult = (event) => {
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const item = event.results[i];
        const transcript = item[0]?.transcript?.trim() || '';
        if (!transcript) continue;
        this.processWords(i, transcript, item.isFinal);
      }
    };

    rec.onerror = (event) => {
      const code = event?.error || 'unknown';
      if (code === 'no-speech' || code === 'aborted') return;
      this.callbacks.onError(`STT hatası: ${code}`);
    };

    rec.onend = () => {
      if (this.shouldListen) {
        this.committedByIdx.clear();
        window.setTimeout(() => {
          if (this.shouldListen) {
            try {
              rec.start();
            } catch {
              this.spawnRecognition(Ctor);
            }
          }
        }, 200);
      } else {
        this.callbacks.onStateChange(false);
      }
    };

    this.recognition = rec;
    try {
      rec.start();
      this.callbacks.onStateChange(true);
    } catch (err) {
      this.shouldListen = false;
      this.callbacks.onStateChange(false);
      this.callbacks.onError(
        err instanceof Error ? err.message : 'Mikrofon dinleme başlatılamadı.',
      );
    }
  }
}
