import { useState, type FormEvent } from 'react';
import {
  ArrowLeftRight,
  Languages,
  Mic,
  MicOff,
  Plus,
  Radio,
  RefreshCw,
  Send,
  Volume2,
  VolumeX,
  X,
  Zap,
} from 'lucide-react';
import type { QuickPhrase } from '../core/LocalPhraseCache';
import type { SixGTelemetry, SixGWsState } from '../core/SixGStreamClient';
import type { SubtitleItem } from '../hooks/useVoiceTranslation';

interface TranslationPanelProps {
  claudeConfigured: boolean;
  sixGWsUrl: string;
  sixGWsState: SixGWsState;
  telemetry: SixGTelemetry | null;
  sourceLang: string;
  targetLang: string;
  targetPhone: string;
  autoSpeak: boolean;
  speakLocalOnQuick: boolean;
  ttsRate: number;
  quickPhrases: QuickPhrase[];
  isListening: boolean;
  isTranslating: boolean;
  interimText: string;
  draftTranslation: string;
  draftSource: 'cache' | 'claude' | null;
  cacheHits: number;
  claudeHits: number;
  error: string | null;
  subtitles: SubtitleItem[];
  onSourceLangChange: (lang: string) => void;
  onTargetLangChange: (lang: string) => void;
  onTargetPhoneChange: (phone: string) => void;
  onToggleAutoSpeak: () => void;
  onToggleSpeakLocalOnQuick: () => void;
  onTtsRateChange: (rate: number) => void;
  onToggleListening: () => void;
  onManualSend: (text: string) => void;
  onQuickPhrase: (phrase: QuickPhrase) => void;
  onAddCustomPhrase: (text: string) => void;
  onRemoveCustomPhrase: (id: string) => void;
  onSpeak: (text: string) => void;
  onReconnectSixG: () => void;
  onClearSubtitles: () => void;
}

const LANGUAGES = [
  { code: 'tr-TR', label: 'Türkçe (TR)' },
  { code: 'en-US', label: 'İngilizce (EN)' },
  { code: 'de-DE', label: 'Almanca (DE)' },
  { code: 'fr-FR', label: 'Fransızca (FR)' },
  { code: 'es-ES', label: 'İspanyolca (ES)' },
  { code: 'ar-SA', label: 'Arapça (AR)' },
];

const WS_LABELS: Record<SixGWsState, { text: string; cls: string }> = {
  connected: { text: '6G WS Bağlı', cls: 'ok' },
  connecting: { text: '6G WS Bağlanıyor...', cls: 'warn' },
  disconnected: { text: '6G WS Kapalı', cls: '' },
  error: { text: '6G WS Hatası', cls: 'err' },
};

export function TranslationPanel({
  claudeConfigured,
  sixGWsUrl,
  sixGWsState,
  telemetry,
  sourceLang,
  targetLang,
  targetPhone,
  autoSpeak,
  speakLocalOnQuick,
  ttsRate,
  quickPhrases,
  isListening,
  isTranslating,
  interimText,
  draftTranslation,
  draftSource,
  cacheHits,
  claudeHits,
  error,
  subtitles,
  onSourceLangChange,
  onTargetLangChange,
  onTargetPhoneChange,
  onToggleAutoSpeak,
  onToggleSpeakLocalOnQuick,
  onTtsRateChange,
  onToggleListening,
  onManualSend,
  onQuickPhrase,
  onAddCustomPhrase,
  onRemoveCustomPhrase,
  onSpeak,
  onReconnectSixG,
  onClearSubtitles,
}: TranslationPanelProps) {
  const [manualText, setManualText] = useState('');
  const [newPhraseText, setNewPhraseText] = useState('');
  const wsMeta = WS_LABELS[sixGWsState];

  const handleSwap = () => {
    const prevSource = sourceLang;
    onSourceLangChange(targetLang);
    onTargetLangChange(prevSource);
  };

  const handleManualSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!manualText.trim() || isTranslating) return;
    onManualSend(manualText.trim());
    setManualText('');
  };

  return (
    <section className="card translation-section">
      <div className="card-title">
        <span>
          <Languages size={18} /> Hibrit Canlı Çeviri (Edge Cache &lt;5ms + Claude SOV→SVO → 6G → TTS)
        </span>
        <div className="header-badges">
          <span className="badge">
            <Zap size={12} /> Önbellek: {cacheHits} · Claude: {claudeHits}
          </span>
          <span className={`badge ${claudeConfigured ? 'ok' : 'warn'}`}>
            Claude: {claudeConfigured ? 'Hazır' : 'Key Eksik (.env)'}
          </span>
          <span className={`badge ${wsMeta.cls}`}>{wsMeta.text}</span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={onReconnectSixG}
            title={`Yeniden bağlan: ${sixGWsUrl}`}
          >
            <RefreshCw size={13} />
          </button>
        </div>
      </div>

      {/* Canlı 6G Telemetri Şeridi */}
      <div className="telemetry-bar">
        <div className="telemetry-pill">
          <Radio size={14} /> Katman: <strong>{telemetry?.layer || 'Bekleniyor'}</strong>
        </div>
        <div className="telemetry-pill">
          SNR:{' '}
          <strong>
            {telemetry?.snrDb !== null && telemetry?.snrDb !== undefined
              ? `${telemetry.snrDb.toFixed(1)} dB`
              : '—'}
          </strong>
        </div>
        <div className="telemetry-pill">
          Gecikme:{' '}
          <strong>
            {telemetry?.latencyMs !== null && telemetry?.latencyMs !== undefined
              ? `${telemetry.latencyMs.toFixed(1)} ms`
              : '—'}
          </strong>
        </div>
        <div className="telemetry-pill">
          SemCom Tasarruf:{' '}
          <strong>
            {telemetry?.semComSavingPct !== null && telemetry?.semComSavingPct !== undefined
              ? `%${telemetry.semComSavingPct.toFixed(1)}`
              : '—'}
          </strong>
        </div>
        {telemetry?.scenario && (
          <div className="telemetry-pill">
            Senaryo: <strong>{telemetry.scenario}</strong>
          </div>
        )}
      </div>

      {error && <div className="alert">{error}</div>}

      <div className="translation-grid">
        {/* Sol: Dil, STT, Hızlı İfade Panosu & Manuel Gönderim */}
        <div>
          <div className="lang-row">
            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label>Konuşma Dili (STT)</label>
              <select
                className="input"
                value={sourceLang}
                onChange={(e) => onSourceLangChange(e.target.value)}
              >
                {LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="button"
              className="btn btn-ghost btn-sm"
              style={{ marginTop: 22 }}
              onClick={handleSwap}
              title="Dilleri Değiştir"
            >
              <ArrowLeftRight size={15} />
            </button>

            <div className="field" style={{ flex: 1, marginBottom: 0 }}>
              <label>Hedef Dil (Çeviri / TTS)</label>
              <select
                className="input"
                value={targetLang}
                onChange={(e) => onTargetLangChange(e.target.value)}
              >
                {LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="field" style={{ marginTop: 12 }}>
            <label>Acil Durum SMS Fallback Telefonu (Opsiyonel — 6G Çöküşünde)</label>
            <input
              className="input"
              value={targetPhone}
              onChange={(e) => onTargetPhoneChange(e.target.value)}
              placeholder="Örn: 905XXXXXXXXX"
            />
          </div>

          <div className="call-actions" style={{ marginTop: 12 }}>
            <button
              type="button"
              className={`btn ${isListening ? 'btn-danger' : 'btn-primary'}`}
              onClick={onToggleListening}
            >
              {isListening ? <MicOff size={16} /> : <Mic size={16} />}
              {isListening ? 'STT Dinlemeyi Durdur' : 'Canlı STT + Çeviri Başlat'}
            </button>

            <button
              type="button"
              className={`btn btn-ghost ${autoSpeak ? 'active' : ''}`}
              onClick={onToggleAutoSpeak}
            >
              {autoSpeak ? <Volume2 size={16} /> : <VolumeX size={16} />}
              {autoSpeak ? 'Otomatik TTS: Açık' : 'Otomatik TTS: Kapalı'}
            </button>
          </div>

          {/* SpeechNinja Tarzı Özelleştirilebilir Hızlı İfade Panosu */}
          <div className="quick-board">
            <div className="quick-board-header">
              <div className="quick-board-title" style={{ marginBottom: 0 }}>
                <Zap size={13} /> Hızlı İfade Panosu (Alt+1..6 · &lt;5ms + 6G/SMS)
              </div>
              <label className="quick-toggle">
                <input
                  type="checkbox"
                  checked={speakLocalOnQuick}
                  onChange={onToggleSpeakLocalOnQuick}
                />
                Yerel TTS
              </label>
            </div>

            <div className="quick-board-grid">
              {quickPhrases.map((phrase, idx) => (
                <div key={phrase.id} className="quick-chip-wrap">
                  <button
                    type="button"
                    className={`quick-chip ${phrase.category}`}
                    disabled={isTranslating}
                    onClick={() => onQuickPhrase(phrase)}
                    title={idx < 6 ? `Kısayol: Alt+${idx + 1}` : undefined}
                  >
                    {idx < 6 && <span className="kbd-tag">A+{idx + 1}</span>}
                    {phrase.labelTr}
                  </button>
                  {phrase.category === 'custom' && (
                    <button
                      type="button"
                      className="quick-remove"
                      onClick={() => onRemoveCustomPhrase(phrase.id)}
                      title="Özel ifadeyi sil"
                    >
                      <X size={12} />
                    </button>
                  )}
                </div>
              ))}
            </div>

            <div className="quick-add-row">
              <input
                className="input"
                style={{ padding: '6px 10px', fontSize: '0.8rem' }}
                value={newPhraseText}
                onChange={(e) => setNewPhraseText(e.target.value)}
                placeholder="Özel hızlı ifade ekle (localStorage'a kaydedilir)..."
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && newPhraseText.trim()) {
                    e.preventDefault();
                    onAddCustomPhrase(newPhraseText);
                    setNewPhraseText('');
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                disabled={!newPhraseText.trim()}
                onClick={() => {
                  onAddCustomPhrase(newPhraseText);
                  setNewPhraseText('');
                }}
              >
                <Plus size={13} /> Ekle
              </button>
            </div>

            <div className="tts-rate-row">
              <span>TTS Konuşma Hızı: {ttsRate.toFixed(2)}x</span>
              <input
                type="range"
                min="0.7"
                max="1.5"
                step="0.05"
                value={ttsRate}
                onChange={(e) => onTtsRateChange(Number(e.target.value))}
              />
            </div>
          </div>

          <form onSubmit={handleManualSubmit} className="manual-row">
            <input
              className="input"
              value={manualText}
              onChange={(e) => setManualText(e.target.value)}
              placeholder="Mikrofonsuz test: Cümle yazıp Claude + 6G'ye gönder..."
              disabled={isTranslating}
            />
            <button
              type="submit"
              className="btn btn-success"
              disabled={isTranslating || !manualText.trim()}
            >
              <Send size={15} /> {isTranslating ? '...' : 'Gönder'}
            </button>
          </form>
        </div>

        {/* Sağ: Taslak (Draft) + Kesinleşmiş (Committed) Canlı Altyazı Akışı */}
        <div>
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              marginBottom: 8,
            }}
          >
            <span style={{ fontSize: '0.84rem', color: 'var(--muted)' }}>
              Canlı Altyazı & 6G Mesaj Akışı ({subtitles.length})
            </span>
            {subtitles.length > 0 && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={onClearSubtitles}>
                Temizle
              </button>
            )}
          </div>

          {/* Taslak (Speculative / Draft) Katmanı */}
          {(interimText || draftTranslation) && (
            <div className="draft-card">
              <div className="subtitle-head">
                <span>
                  Taslak (Konuşuluyor — Yüklem Bekleniyor)
                  {draftSource === 'cache'
                    ? ' · Yerel Önbellek (<5ms)'
                    : draftSource === 'claude'
                      ? ' · Claude Taslak'
                      : ''}
                </span>
                <span>Draft</span>
              </div>
              {interimText && <div className="subtitle-orig">STT: {interimText}</div>}
              {draftTranslation && <div className="draft-text">{draftTranslation}</div>}
            </div>
          )}

          <div className="subtitle-feed">
            {subtitles.length === 0 ? (
              <div className="list-item" style={{ color: 'var(--muted)' }}>
                Konuşmaya başladığınızda, hızlı ifade butonlarına bastığınızda veya 6G WebSocket
                üzerinden mesaj geldiğinde burada kesinleşmiş altyazı olarak görünür.
              </div>
            ) : (
              subtitles.map((item) => (
                <div key={item.id} className={`subtitle-item ${item.direction}`}>
                  <div className="subtitle-head">
                    <span>
                      {item.direction === 'outgoing'
                        ? item.engine === 'cache'
                          ? `Kesinleşti · Yerel Sözlük (${item.translateLatencyMs ?? 1}ms)`
                          : `Kesinleşti · Claude (${item.translateLatencyMs ?? 0}ms)`
                        : `Gelen (${item.source})`}
                      {item.sixGStatus ? ` · ${item.sixGStatus}` : ''}
                    </span>
                    <span>{item.time}</span>
                  </div>
                  {item.originalText && (
                    <div className="subtitle-orig">Orijinal: {item.originalText}</div>
                  )}
                  <div className="subtitle-body">
                    <span>{item.text}</span>
                    <button
                      type="button"
                      className="btn btn-ghost btn-sm"
                      onClick={() => onSpeak(item.text)}
                      title="TTS ile seslendir"
                    >
                      <Volume2 size={13} />
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
