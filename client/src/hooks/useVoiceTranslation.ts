import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../core/api';
import {
  loadCustomQuickPhrases,
  localPhraseCache,
  QUICK_PHRASES,
  saveCustomQuickPhrases,
  type QuickPhrase,
} from '../core/LocalPhraseCache';
import {
  SixGStreamClient,
  type SixGTelemetry,
  type SixGWsState,
} from '../core/SixGStreamClient';
import { ServerSttRecorder } from '../core/ServerSttRecorder';
import { SpeechToTextEngine } from '../core/SpeechToTextEngine';
import { TextToSpeechEngine } from '../core/TextToSpeechEngine';

export interface SubtitleItem {
  id: string;
  direction: 'outgoing' | 'incoming';
  source: string;
  engine?: 'cache' | 'claude' | '6g';
  originalText?: string;
  text: string;
  time: string;
  translateLatencyMs?: number;
  sixGStatus?: string;
}

export function useVoiceTranslation(
  sixGWsUrl: string,
  claudeConfigured: boolean,
  serverSttAvailable = false,
  serverTtsAvailable = false,
) {
  const [sourceLang, setSourceLang] = useState('tr-TR');
  const [targetLang, setTargetLang] = useState('en-US');
  const [targetPhone, setTargetPhone] = useState('');
  const [autoSpeak, setAutoSpeak] = useState(true);
  const [speakLocalOnQuick, setSpeakLocalOnQuick] = useState(false);
  const [ttsRate, setTtsRateState] = useState(1.0);
  const [customPhrases, setCustomPhrases] = useState<QuickPhrase[]>(() =>
    loadCustomQuickPhrases(),
  );

  const [isListening, setIsListening] = useState(false);
  const [isTranslating, setIsTranslating] = useState(false);
  const [interimText, setInterimText] = useState('');
  const [draftTranslation, setDraftTranslation] = useState('');
  const [draftSource, setDraftSource] = useState<'cache' | 'claude' | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [sixGWsState, setSixGWsState] = useState<SixGWsState>('disconnected');
  const [telemetry, setTelemetry] = useState<SixGTelemetry | null>(null);
  const [subtitles, setSubtitles] = useState<SubtitleItem[]>([]);
  const [cacheHits, setCacheHits] = useState(0);
  const [claudeHits, setClaudeHits] = useState(0);

  const sttRef = useRef<SpeechToTextEngine | null>(null);
  const serverSttRef = useRef<ServerSttRecorder | null>(null);
  const ttsRef = useRef<TextToSpeechEngine>(new TextToSpeechEngine());
  const wsRef = useRef<SixGStreamClient | null>(null);

  // PDF Bölüm 7.2.2 & 7.2.3: Akıllı Debounce + Eski İsteği İptal Etme (AbortController)
  const draftTimerRef = useRef<number | null>(null);
  const draftAbortRef = useRef<AbortController | null>(null);

  // Kendi gönderdiğimiz metnin 6G WebSocket broadcast yankısını engellemek için
  const recentSentRef = useRef<Map<string, number>>(new Map());
  const stateRef = useRef({
    sourceLang,
    targetLang,
    targetPhone,
    autoSpeak,
    claudeConfigured,
    serverSttAvailable,
    serverTtsAvailable,
  });

  useEffect(() => {
    stateRef.current = {
      sourceLang,
      targetLang,
      targetPhone,
      autoSpeak,
      claudeConfigured,
      serverSttAvailable,
      serverTtsAvailable,
    };
  }, [
    sourceLang,
    targetLang,
    targetPhone,
    autoSpeak,
    claudeConfigured,
    serverSttAvailable,
    serverTtsAvailable,
  ]);

  const cancelPendingDraft = useCallback(() => {
    if (draftTimerRef.current !== null) {
      window.clearTimeout(draftTimerRef.current);
      draftTimerRef.current = null;
    }
    if (draftAbortRef.current) {
      draftAbortRef.current.abort();
      draftAbortRef.current = null;
    }
  }, []);

  /**
   * Konuşma devam ederken (interimText) 250 ms akıllı tetikleme ile
   * Taslak (Speculative/Draft) çeviri üretir; yeni kelime gelirse eski isteği iptal eder.
   */
  const scheduleDraftTranslation = useCallback(
    (partial: string) => {
      cancelPendingDraft();
      const clean = partial.trim();
      if (!clean) {
        setDraftTranslation('');
        setDraftSource(null);
        return;
      }

      const { sourceLang: src, targetLang: tgt, claudeConfigured: hasClaude } = stateRef.current;

      // 1. Önce cihaz içi anlık sözlük (<5 ms)
      const cached = localPhraseCache.lookup(clean, src, tgt);
      if (cached) {
        setDraftTranslation(cached);
        setDraftSource('cache');
        return;
      }

      // 2. Claude yapılandırılmışsa 250 ms bekleme sonrası taslak isteği (iptal destekli)
      if (!hasClaude || clean.length < 3) return;

      draftTimerRef.current = window.setTimeout(async () => {
        const controller = new AbortController();
        draftAbortRef.current = controller;
        try {
          const res = await api.translateDraft(
            { text: clean, sourceLang: src, targetLang: tgt },
            controller.signal,
          );
          if (!controller.signal.aborted) {
            setDraftTranslation(res.translatedText);
            setDraftSource('claude');
          }
        } catch (err) {
          if (err instanceof DOMException && err.name === 'AbortError') return;
          // Taslak hatası ana akışı bloklamaz
        }
      }, 250);
    },
    [cancelPendingDraft],
  );

  /**
   * Kesinleşmiş (Committed) çeviri + 6G Simülasyon Katmanına İletim:
   * - Önce LocalPhraseCache (<5ms) kontrol edilir; eşleşirse Claude'a gitmeden doğrudan 6G'ye gönderilir.
   * - Eşleşmezse Claude API (final SOV->SVO) + POST /api/6g/transmit hattı çalışır.
   */
  const sendForTranslation = useCallback(
    async (rawText: string) => {
      const clean = rawText.trim();
      if (!clean) return;

      cancelPendingDraft();
      setDraftTranslation('');
      setDraftSource(null);

      const { sourceLang: src, targetLang: tgt, targetPhone: phone } = stateRef.current;
      setIsTranslating(true);
      setError(null);

      try {
        // Sunucu merkezli akış: Sunucu önce kendi <1ms PhraseCache'ini kontrol eder,
        // eşleşmezse Claude API (final SOV->SVO) + POST /api/6g/transmit hattını çalıştırır.
        const res = await api.translateAndTransmit({
          text: clean,
          sourceLang: src,
          targetLang: tgt,
          rawMediaKb: 1200,
          targetPhone: phone,
          context: lastTranslatedRef.current,
        });
        lastTranslatedRef.current = res.translatedText;

        const usedEngine: 'cache' | 'claude' = res.engine === 'cache' ? 'cache' : 'claude';
        if (usedEngine === 'cache') {
          setCacheHits((c) => c + 1);
        } else {
          setClaudeHits((c) => c + 1);
        }
        localPhraseCache.remember(res.originalText, res.translatedText, src, tgt);
        recentSentRef.current.set(res.translatedText.trim().toLowerCase(), Date.now());

        const sixGStatus = res.sixG?.ok
          ? `6G İletildi (${res.sixG.latencyMs}ms)`
          : res.sixGError || '6G iletimi beklemede';

        setSubtitles((prev) =>
          [
            {
              id: `out-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
              direction: 'outgoing' as const,
              source: 'voice_translation',
              engine: usedEngine,
              originalText: res.originalText,
              text: res.translatedText,
              time: new Date().toLocaleTimeString('tr-TR'),
              translateLatencyMs: res.translateLatencyMs,
              sixGStatus,
            },
            ...prev,
          ].slice(0, 60),
        );

        if (res.sixGError) {
          setError(res.sixGError);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Çeviri / 6G iletim hatası.');
      } finally {
        setIsTranslating(false);
      }
    },
    [cancelPendingDraft],
  );

  // SpeechNinja tarzı Hızlı İfade Panosu gönderimi (<5ms yerel sözlük + 6G + opsiyonel yerel TTS)
  const sendQuickPhrase = useCallback(
    (phrase: QuickPhrase) => {
      const srcPrefix = stateRef.current.sourceLang.split('-')[0].toLowerCase();
      const tgtPrefix = stateRef.current.targetLang.split('-')[0].toLowerCase();
      const sourceText = phrase.translations[srcPrefix] || phrase.labelTr;

      if (speakLocalOnQuick) {
        const speakText = phrase.translations[tgtPrefix] || sourceText;
        ttsRef.current.speak(speakText, stateRef.current.targetLang);
      }

      void sendForTranslation(sourceText);
    },
    [sendForTranslation, speakLocalOnQuick],
  );

  const addCustomPhrase = useCallback((labelTr: string) => {
    const clean = labelTr.trim();
    if (!clean) return;
    const nextItem: QuickPhrase = {
      id: `custom-${Date.now()}`,
      labelTr: clean,
      category: 'custom',
      translations: { tr: clean },
    };
    setCustomPhrases((prev) => {
      const updated = [...prev, nextItem];
      saveCustomQuickPhrases(updated);
      return updated;
    });
  }, []);

  const removeCustomPhrase = useCallback((id: string) => {
    setCustomPhrases((prev) => {
      const updated = prev.filter((p) => p.id !== id);
      saveCustomQuickPhrases(updated);
      return updated;
    });
  }, []);

  const setTtsRate = useCallback((rate: number) => {
    ttsRef.current.setRate(rate);
    setTtsRateState(ttsRef.current.getRate());
  }, []);

  const allQuickPhrases = [...QUICK_PHRASES, ...customPhrases];

  // Alt+1 .. Alt+6 klavye kısayolları (SpeechNinja hızlı erişim)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if (!e.altKey || e.ctrlKey || e.metaKey) return;
      const idx = Number(e.key) - 1;
      if (idx >= 0 && idx < 6 && allQuickPhrases[idx]) {
        e.preventDefault();
        sendQuickPhrase(allQuickPhrases[idx]);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [allQuickPhrases, sendQuickPhrase]);

  // Kayan bağlam (Sliding Context): Önceki dilimi Claude'a vererek uzun cümlelerde akış bütünlüğünü koru
  const lastTranslatedRef = useRef<string>('');

  // Akustik Döngü Koruması: TTS konuşurken + 400ms bekleme süresince STT çıktısı yoksayılır
  const ttsMutedUntilRef = useRef<number>(0);

  const isAcousticGuardActive = () => Date.now() < ttsMutedUntilRef.current;

  const ttsHooks = useCallback(
    () => ({
      onStart: () => {
        ttsMutedUntilRef.current = Date.now() + 15000;
      },
      onEnd: () => {
        ttsMutedUntilRef.current = Date.now() + 450;
      },
    }),
    [],
  );

  // STT motorlarını hazırla (Sunucu Faster-Whisper + Tarayıcı Web Speech fallback)
  useEffect(() => {
    sttRef.current = new SpeechToTextEngine({
      onInterim: (txt) => {
        if (isAcousticGuardActive()) return;
        setInterimText(txt);
        scheduleDraftTranslation(txt);
      },
      onFinal: (text) => {
        if (isAcousticGuardActive()) return;
        setInterimText('');
        void sendForTranslation(text);
      },
      onError: setError,
      onStateChange: setIsListening,
    });

    serverSttRef.current = new ServerSttRecorder({
      onTranscript: (text) => {
        if (isAcousticGuardActive()) return;
        void sendForTranslation(text);
      },
      onError: setError,
      onStateChange: setIsListening,
    });

    return () => {
      cancelPendingDraft();
      sttRef.current?.stop();
      serverSttRef.current?.stop();
    };
  }, [cancelPendingDraft, scheduleDraftTranslation, sendForTranslation]);

  // 6G WebSocket akışına bağlan (wss://grup9.solveline.com.tr/ws/6g/stream)
  useEffect(() => {
    const client = new SixGStreamClient({
      onStateChange: setSixGWsState,
      onTelemetry: setTelemetry,
      onMessage: (msg) => {
        const now = Date.now();
        const key = msg.text.trim().toLowerCase();
        const sentAt = recentSentRef.current.get(key);
        const isOwnEcho = Boolean(sentAt && now - sentAt < 10000);

        if (isOwnEcho) {
          recentSentRef.current.delete(key);
          return;
        }

        setSubtitles((prev) =>
          [
            {
              id: msg.id,
              direction: 'incoming' as const,
              source: msg.source,
              engine: '6g' as const,
              text: msg.text,
              time: msg.receivedAt,
              sixGStatus: msg.layer ? `6G ${msg.layer}` : '6G Stream',
            },
            ...prev,
          ].slice(0, 60),
        );

        if (stateRef.current.autoSpeak) {
          void ttsRef.current.speak(
            msg.text,
            stateRef.current.targetLang,
            stateRef.current.serverTtsAvailable,
            ttsHooks(),
          );
        }
      },
    });

    wsRef.current = client;
    if (sixGWsUrl) {
      client.connect(sixGWsUrl);
    }

    return () => {
      client.disconnect();
    };
  }, [sixGWsUrl]);

  const toggleListening = () => {
    setError(null);
    if (isListening) {
      cancelPendingDraft();
      setDraftTranslation('');
      setDraftSource(null);
      sttRef.current?.stop();
      serverSttRef.current?.stop();
    } else if (stateRef.current.serverSttAvailable) {
      void serverSttRef.current?.start(sourceLang);
    } else {
      sttRef.current?.start(sourceLang);
    }
  };

  const handleSourceLangChange = (next: string) => {
    setSourceLang(next);
    sttRef.current?.setLanguage(next);
    serverSttRef.current?.setLanguage(next);
  };

  const speakNow = (text: string) => {
    void ttsRef.current.speak(
      text,
      targetLang,
      stateRef.current.serverTtsAvailable,
      ttsHooks(),
    );
  };

  const reconnectSixG = () => {
    if (sixGWsUrl) {
      wsRef.current?.connect(sixGWsUrl);
    }
  };

  return {
    sourceLang,
    targetLang,
    targetPhone,
    autoSpeak,
    speakLocalOnQuick,
    ttsRate,
    quickPhrases: allQuickPhrases,
    isListening,
    isTranslating,
    interimText,
    draftTranslation,
    draftSource,
    error,
    sixGWsState,
    telemetry,
    subtitles,
    cacheHits,
    claudeHits,
    sttSupported: SpeechToTextEngine.isSupported(),
    ttsSupported: TextToSpeechEngine.isSupported(),
    setSourceLang: handleSourceLangChange,
    setTargetLang,
    setTargetPhone,
    setAutoSpeak,
    setSpeakLocalOnQuick,
    setTtsRate,
    toggleListening,
    sendForTranslation,
    sendQuickPhrase,
    addCustomPhrase,
    removeCustomPhrase,
    speakNow,
    reconnectSixG,
    clearSubtitles: () => setSubtitles([]),
  };
}
