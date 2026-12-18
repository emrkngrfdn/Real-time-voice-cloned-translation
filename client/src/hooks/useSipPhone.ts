import { useEffect, useRef, useState } from 'react';
import { api, type WebRtcConfig } from '../core/api';
import { SipPhoneEngine, type SipPhoneSnapshot } from '../core/SipPhoneEngine';

export function useSipPhone() {
  const engineRef = useRef<SipPhoneEngine | null>(null);
  if (!engineRef.current) {
    engineRef.current = new SipPhoneEngine();
  }

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [snapshot, setSnapshot] = useState<SipPhoneSnapshot>(() =>
    engineRef.current!.getSnapshot(),
  );
  const [config, setConfig] = useState<WebRtcConfig>({
    wssUrl: 'wss://cls.ncvav.com:4443/ws',
    sipDomain: 'cls.ncvav.com',
    stunServers: ['stun:stun.l.google.com:19302'],
    sixGWsUrl: 'wss://grup9.solveline.com.tr/ws/6g/stream',
    sixGApiUrl: 'https://grup9.solveline.com.tr',
    apiConfigured: false,
    claudeConfigured: false,
  });
  const [configError, setConfigError] = useState<string | null>(null);
  const [callDurationSec, setCallDurationSec] = useState(0);

  useEffect(() => {
    const engine = engineRef.current!;
    engine.attachAudioElement(audioRef.current);
    const unsubscribe = engine.subscribe(setSnapshot);

    api
      .getWebRtcConfig()
      .then((cfg) => {
        setConfig(cfg);
        setConfigError(null);
      })
      .catch((err) => {
        setConfigError(err instanceof Error ? err.message : 'Sunucu ayarları alınamadı.');
      });

    return () => {
      unsubscribe();
      engine.disconnect();
    };
  }, []);

  useEffect(() => {
    engineRef.current?.attachAudioElement(audioRef.current);
  });

  useEffect(() => {
    if (snapshot.callState !== 'in_call' || !snapshot.callStartedAt) {
      setCallDurationSec(0);
      return;
    }

    const startedAt = snapshot.callStartedAt;
    const tick = () => setCallDurationSec(Math.floor((Date.now() - startedAt) / 1000));
    tick();
    const timer = window.setInterval(tick, 1000);
    return () => window.clearInterval(timer);
  }, [snapshot.callState, snapshot.callStartedAt]);

  return {
    snapshot,
    config,
    configError,
    callDurationSec,
    audioRef,
    connect: (extension: string, password: string, displayName?: string) =>
      engineRef.current!.connect({
        wssUrl: config.wssUrl,
        sipDomain: config.sipDomain,
        stunServers: config.stunServers,
        extension,
        password,
        displayName,
      }),
    disconnect: () => engineRef.current!.disconnect(),
    call: (target: string) => engineRef.current!.call(target),
    answer: () => engineRef.current!.answer(),
    hangup: () => engineRef.current!.hangup(),
    toggleMute: () => engineRef.current!.toggleMute(),
    toggleHold: () => engineRef.current!.toggleHold(),
    sendDtmf: (tone: string) => engineRef.current!.sendDtmf(tone),
  };
}
