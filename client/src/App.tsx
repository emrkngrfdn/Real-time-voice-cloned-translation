import { useState } from 'react';
import { Activity, Radio } from 'lucide-react';
import { api } from './core/api';
import { IncomingCallModal } from './components/IncomingCallModal';
import { LiveStatusPanel } from './components/LiveStatusPanel';
import { RegisterPanel } from './components/RegisterPanel';
import { Softphone } from './components/Softphone';
import { TranslationPanel } from './components/TranslationPanel';
import { useSipPhone } from './hooks/useSipPhone';
import { useVoiceTranslation } from './hooks/useVoiceTranslation';

export function App() {
  const {
    snapshot,
    config,
    configError,
    callDurationSec,
    audioRef,
    connect,
    disconnect,
    call,
    answer,
    hangup,
    toggleMute,
    toggleHold,
    sendDtmf,
  } = useSipPhone();

  const translation = useVoiceTranslation(
    config.sixGWsUrl,
    config.claudeConfigured,
    Boolean(config.serverSttAvailable),
    Boolean(config.serverTtsAvailable),
  );
  const [refreshSignal, setRefreshSignal] = useState(0);
  const [healthStatus, setHealthStatus] = useState<string | null>(null);
  const [checkingHealth, setCheckingHealth] = useState(false);

  const runSystemCheck = async () => {
    setCheckingHealth(true);
    setHealthStatus(null);
    try {
      const res = await api.checkHealth(config.apiConfigured);
      const sttMode = config.serverSttAvailable ? 'Sunucu Whisper' : 'Tarayıcı STT';
      const ttsMode = config.serverTtsAvailable ? 'Sunucu Edge-TTS' : 'Tarayıcı TTS';
      setHealthStatus(
        `Sistem Hazır · NCVAV: ${res.apiConfigured ? 'OK' : 'Token Eksik'} · Claude: ${res.claudeConfigured ? 'OK' : 'Key Eksik'} · ${sttMode} / ${ttsMode}`,
      );
    } catch (err) {
      setHealthStatus(
        `Sağlık kontrolü hatası: ${err instanceof Error ? err.message : 'Bilinmeyen hata'}`,
      );
    } finally {
      setCheckingHealth(false);
    }
  };

  return (
    <div className="app-shell">
      {/* Uzak WebRTC ses akışının çalınacağı gizli audio elementi */}
      <audio ref={audioRef} autoPlay playsInline />

      <header className="app-header">
        <div className="brand">
          <div className="brand-icon">
            <Radio size={22} />
          </div>
          <div>
            <h1>Grup 9 — Çevirili Santral WebRTC & 6G Modülü</h1>
            <p>
              WSS: <code>{config.wssUrl}</code> · SIP: <code>{config.sipDomain}</code> · 6G:{' '}
              <code>{config.sixGApiUrl}</code>
            </p>
          </div>
        </div>

        <div className="header-badges">
          <span className={`badge ${config.apiConfigured ? 'ok' : 'warn'}`}>
            NCVAV Token: {config.apiConfigured ? 'Hazır' : 'Eksik (.env)'}
          </span>
          <span className={`badge ${config.claudeConfigured ? 'ok' : 'warn'}`}>
            Claude API: {config.claudeConfigured ? 'Hazır' : 'Eksik (.env)'}
          </span>
          <button
            type="button"
            className="btn btn-ghost btn-sm"
            onClick={() => void runSystemCheck()}
            disabled={checkingHealth}
          >
            <Activity size={14} /> {checkingHealth ? 'Test Ediliyor...' : 'Sistem Testi'}
          </button>
        </div>
      </header>

      {healthStatus && <div className="alert info">{healthStatus}</div>}

      {configError && (
        <div className="alert">
          Backend sunucusuna ulaşılamadı ({configError}). Sunucunun <code>http://localhost:3001</code>{' '}
          adresinde çalıştığından emin olun.
        </div>
      )}

      <main className="main-grid">
        <RegisterPanel
          registrationState={snapshot.registrationState}
          sipDomain={config.sipDomain}
          apiConfigured={config.apiConfigured}
          onConnect={connect}
          onDisconnect={disconnect}
          onExtensionCreated={() => setRefreshSignal((n) => n + 1)}
        />

        <Softphone
          snapshot={snapshot}
          callDurationSec={callDurationSec}
          onCall={call}
          onHangup={hangup}
          onToggleMute={toggleMute}
          onToggleHold={toggleHold}
          onSendDtmf={sendDtmf}
        />

        <LiveStatusPanel
          apiConfigured={config.apiConfigured}
          canCall={snapshot.registrationState === 'registered' && snapshot.callState === 'idle'}
          currentExtension={snapshot.extension}
          logs={snapshot.logs}
          refreshSignal={refreshSignal}
          onQuickCall={call}
        />
      </main>

      <TranslationPanel
        claudeConfigured={config.claudeConfigured}
        sixGWsUrl={config.sixGWsUrl}
        sixGWsState={translation.sixGWsState}
        telemetry={translation.telemetry}
        sourceLang={translation.sourceLang}
        targetLang={translation.targetLang}
        targetPhone={translation.targetPhone}
        autoSpeak={translation.autoSpeak}
        speakLocalOnQuick={translation.speakLocalOnQuick}
        ttsRate={translation.ttsRate}
        quickPhrases={translation.quickPhrases}
        isListening={translation.isListening}
        isTranslating={translation.isTranslating}
        interimText={translation.interimText}
        draftTranslation={translation.draftTranslation}
        draftSource={translation.draftSource}
        cacheHits={translation.cacheHits}
        claudeHits={translation.claudeHits}
        error={translation.error}
        subtitles={translation.subtitles}
        onSourceLangChange={translation.setSourceLang}
        onTargetLangChange={translation.setTargetLang}
        onTargetPhoneChange={translation.setTargetPhone}
        onToggleAutoSpeak={() => translation.setAutoSpeak((v) => !v)}
        onToggleSpeakLocalOnQuick={() => translation.setSpeakLocalOnQuick((v) => !v)}
        onTtsRateChange={translation.setTtsRate}
        onToggleListening={translation.toggleListening}
        onManualSend={(txt) => void translation.sendForTranslation(txt)}
        onQuickPhrase={translation.sendQuickPhrase}
        onAddCustomPhrase={translation.addCustomPhrase}
        onRemoveCustomPhrase={translation.removeCustomPhrase}
        onSpeak={translation.speakNow}
        onReconnectSixG={translation.reconnectSixG}
        onClearSubtitles={translation.clearSubtitles}
      />

      {snapshot.callState === 'ringing' && snapshot.callDirection === 'incoming' && (
        <IncomingCallModal
          remoteParty={snapshot.remoteParty}
          onAnswer={answer}
          onReject={hangup}
        />
      )}
    </div>
  );
}

export default App;
