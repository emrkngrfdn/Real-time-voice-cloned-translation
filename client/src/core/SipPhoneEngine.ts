import JsSIP from 'jssip';
import type { RTCSession } from 'jssip/lib/RTCSession';

export type RegistrationState =
  | 'disconnected'
  | 'connecting'
  | 'connected'
  | 'registered'
  | 'registration_failed';

export type CallState = 'idle' | 'dialing' | 'ringing' | 'in_call' | 'ended';
export type CallDirection = 'incoming' | 'outgoing' | null;

export interface SipConnectOptions {
  wssUrl: string;
  sipDomain: string;
  extension: string;
  password: string;
  displayName?: string;
  stunServers: string[];
}

export interface SipLogEntry {
  id: string;
  time: string;
  level: 'info' | 'warn' | 'error';
  message: string;
}

export interface SipPhoneSnapshot {
  registrationState: RegistrationState;
  callState: CallState;
  callDirection: CallDirection;
  extension: string;
  remoteParty: string;
  isMuted: boolean;
  isOnHold: boolean;
  lastError: string | null;
  callStartedAt: number | null;
  logs: SipLogEntry[];
}

type SnapshotListener = (snapshot: SipPhoneSnapshot) => void;

/**
 * UI'dan bağımsız JsSIP WebRTC Sesli Arama Motoru.
 * Katman 3 (Sinyalizasyon + Durum Makinesi + Medya Hattı) sorumluluğunu üstlenir.
 */
export class SipPhoneEngine {
  private ua: JsSIP.UA | null = null;
  private currentSession: RTCSession | null = null;
  private remoteAudioEl: HTMLAudioElement | null = null;
  private stunServers: string[] = ['stun:stun.l.google.com:19302'];
  private sipDomain = 'cls.ncvav.com';

  private ringInterval: number | null = null;
  private audioCtx: AudioContext | null = null;

  private listeners = new Set<SnapshotListener>();

  private state: SipPhoneSnapshot = {
    registrationState: 'disconnected',
    callState: 'idle',
    callDirection: null,
    extension: '',
    remoteParty: '',
    isMuted: false,
    isOnHold: false,
    lastError: null,
    callStartedAt: null,
    logs: [],
  };

  public getSnapshot(): SipPhoneSnapshot {
    return this.state;
  }

  public subscribe(listener: SnapshotListener): () => void {
    this.listeners.add(listener);
    listener(this.state);
    return () => {
      this.listeners.delete(listener);
    };
  }

  public attachAudioElement(el: HTMLAudioElement | null): void {
    this.remoteAudioEl = el;
  }

  public connect(options: SipConnectOptions): void {
    this.disconnect();

    this.sipDomain = options.sipDomain;
    this.stunServers =
      options.stunServers.length > 0 ? options.stunServers : ['stun:stun.l.google.com:19302'];

    const socket = new JsSIP.WebSocketInterface(options.wssUrl);
    const uri = `sip:${options.extension}@${options.sipDomain}`;

    this.updateState({
      registrationState: 'connecting',
      extension: options.extension,
      lastError: null,
    });
    this.pushLog('info', `WSS bağlantısı başlatılıyor: ${options.wssUrl} (${uri})`);

    const ua = new JsSIP.UA({
      sockets: [socket],
      uri,
      authorization_user: options.extension,
      password: options.password,
      display_name: options.displayName || options.extension,
      register: true,
      session_timers: false,
    });

    ua.on('connecting', () => {
      this.updateState({ registrationState: 'connecting' });
    });

    ua.on('connected', () => {
      this.updateState({ registrationState: 'connected' });
      this.pushLog('info', 'WebSocket sunucusuna bağlandı, SIP REGISTER bekleniyor.');
    });

    ua.on('disconnected', () => {
      this.stopRingtone();
      this.updateState({ registrationState: 'disconnected' });
      this.pushLog('warn', 'WebSocket bağlantısı kesildi.');
    });

    ua.on('registered', () => {
      this.updateState({ registrationState: 'registered', lastError: null });
      this.pushLog('info', `SIP REGISTER başarılı: ${uri}`);
    });

    ua.on('unregistered', () => {
      this.updateState({ registrationState: 'connected' });
      this.pushLog('info', 'SIP kaydı kaldırıldı (unregistered).');
    });

    ua.on('registrationFailed', (evt: { cause?: string }) => {
      const cause = evt?.cause || 'Bilinmeyen kayıt hatası';
      this.updateState({
        registrationState: 'registration_failed',
        lastError: `SIP Register başarısız: ${cause}`,
      });
      this.pushLog('error', `SIP Register başarısız: ${cause}`);
    });

    ua.on('newRTCSession', (evt: { originator: string; session: RTCSession }) => {
      this.handleNewSession(evt.session, evt.originator === 'remote' ? 'incoming' : 'outgoing');
    });

    this.ua = ua;
    ua.start();
  }

  public disconnect(): void {
    this.stopRingtone();
    if (this.currentSession) {
      try {
        this.currentSession.terminate();
      } catch {
        // Oturum zaten kapanmış olabilir
      }
      this.currentSession = null;
    }

    if (this.ua) {
      try {
        this.ua.stop();
      } catch {
        // UA zaten durdurulmuş olabilir
      }
      this.ua = null;
    }

    this.clearAudio();
    this.updateState({
      registrationState: 'disconnected',
      callState: 'idle',
      callDirection: null,
      remoteParty: '',
      isMuted: false,
      isOnHold: false,
      callStartedAt: null,
    });
  }

  public call(target: string): void {
    if (!this.ua || this.state.registrationState !== 'registered') {
      this.setError('Arama yapmak için önce santrale kayıt (SIP Register) olmalısınız.');
      return;
    }

    const cleaned = target.trim();
    if (!cleaned) {
      this.setError('Lütfen aranacak dahili veya telefon numarasını girin.');
      return;
    }

    if (this.currentSession) {
      this.setError('Zaten aktif bir çağrınız bulunuyor.');
      return;
    }

    const targetUri = cleaned.includes('@')
      ? cleaned.startsWith('sip:')
        ? cleaned
        : `sip:${cleaned}`
      : `sip:${cleaned}@${this.sipDomain}`;

    this.pushLog('info', `Giden çağrı başlatılıyor: ${targetUri}`);
    this.updateState({
      callState: 'dialing',
      callDirection: 'outgoing',
      remoteParty: cleaned,
      lastError: null,
    });

    this.ua.call(targetUri, {
      mediaConstraints: { audio: true, video: false },
      pcConfig: {
        iceServers: this.stunServers.map((urls) => ({ urls })),
      },
    });
  }

  public answer(): void {
    if (!this.currentSession || this.state.callState !== 'ringing') return;
    this.stopRingtone();
    this.pushLog('info', 'Gelen çağrı cevaplanıyor.');

    this.currentSession.answer({
      mediaConstraints: { audio: true, video: false },
      pcConfig: {
        iceServers: this.stunServers.map((urls) => ({ urls })),
      },
    });
  }

  public hangup(): void {
    this.stopRingtone();
    if (!this.currentSession) {
      this.resetCallState();
      return;
    }

    try {
      this.currentSession.terminate();
    } catch {
      this.resetCallState();
    }
  }

  public toggleMute(): void {
    if (!this.currentSession || this.state.callState !== 'in_call') return;
    if (this.state.isMuted) {
      this.currentSession.unmute({ audio: true });
      this.updateState({ isMuted: false });
      this.pushLog('info', 'Mikrofon açıldı.');
    } else {
      this.currentSession.mute({ audio: true });
      this.updateState({ isMuted: true });
      this.pushLog('info', 'Mikrofon sessize alındı.');
    }
  }

  public toggleHold(): void {
    if (!this.currentSession || this.state.callState !== 'in_call') return;
    if (this.state.isOnHold) {
      this.currentSession.unhold();
      this.updateState({ isOnHold: false });
      this.pushLog('info', 'Çağrı bekletmeden çıkarıldı.');
    } else {
      this.currentSession.hold();
      this.updateState({ isOnHold: true });
      this.pushLog('info', 'Çağrı bekletmeye alındı.');
    }
  }

  public sendDtmf(tone: string): void {
    if (!this.currentSession || this.state.callState !== 'in_call') return;
    this.currentSession.sendDTMF(tone);
    this.pushLog('info', `DTMF gönderildi: ${tone}`);
  }

  private handleNewSession(session: RTCSession, direction: 'incoming' | 'outgoing'): void {
    // Halihazırda başka bir görüşme varsa gelen aramayı Meşgul (486) ile reddet
    if (this.currentSession && this.currentSession !== session) {
      if (direction === 'incoming') {
        session.terminate({ status_code: 486, reason_phrase: 'Busy Here' });
        this.pushLog('warn', 'Meşgul durumda gelen ikinci çağrı otomatik reddedildi (486).');
      }
      return;
    }

    this.currentSession = session;
    const remoteUser =
      session.remote_identity?.uri?.user ||
      session.remote_identity?.display_name ||
      this.state.remoteParty ||
      'Bilinmeyen';

    if (direction === 'incoming') {
      this.updateState({
        callState: 'ringing',
        callDirection: 'incoming',
        remoteParty: remoteUser,
        lastError: null,
      });
      this.pushLog('info', `Gelen çağrı: ${remoteUser}`);
      this.startRingtone();
    }

    this.bindPeerConnectionAudio(session);

    session.on('peerconnection', () => {
      this.bindPeerConnectionAudio(session);
    });

    session.on('progress', () => {
      if (direction === 'outgoing') {
        this.updateState({ callState: 'dialing' });
        this.pushLog('info', `Çalıyor: ${remoteUser}`);
      }
    });

    session.on('confirmed', () => {
      this.stopRingtone();
      this.bindPeerConnectionAudio(session);
      this.updateState({
        callState: 'in_call',
        callStartedAt: Date.now(),
        lastError: null,
      });
      this.pushLog('info', `Görüşme bağlandı: ${remoteUser}`);
    });

    session.on('ended', (evt: { cause?: string }) => {
      this.stopRingtone();
      this.pushLog('info', `Çağrı sonlandı (${evt?.cause || 'Normal'}).`);
      this.resetCallState();
    });

    session.on('failed', (evt: { cause?: string }) => {
      this.stopRingtone();
      const cause = evt?.cause || 'Bağlantı kurulamadı';
      this.pushLog('error', `Çağrı başarısız: ${cause}`);
      this.resetCallState(`Çağrı başarısız: ${cause}`);
    });
  }

  private bindPeerConnectionAudio(session: RTCSession): void {
    const pc = session.connection;
    if (!pc) return;

    const attachStream = (stream: MediaStream) => {
      if (!this.remoteAudioEl) return;
      if (this.remoteAudioEl.srcObject !== stream) {
        this.remoteAudioEl.srcObject = stream;
        this.remoteAudioEl.play().catch(() => {
          // Tarayıcı autoplay kısıtı varsa kullanıcı etkileşimi sonrası devam eder
        });
      }
    };

    pc.addEventListener('track', (event: RTCTrackEvent) => {
      if (event.streams && event.streams[0]) {
        attachStream(event.streams[0]);
      } else if (event.track) {
        attachStream(new MediaStream([event.track]));
      }
    });

    // Halihazırda oluşmuş uzak receiver track'leri varsa bağla
    const receivers = pc.getReceivers?.() || [];
    const audioTracks = receivers
      .map((r) => r.track)
      .filter((t): t is MediaStreamTrack => Boolean(t && t.kind === 'audio'));
    if (audioTracks.length > 0) {
      attachStream(new MediaStream(audioTracks));
    }
  }

  private clearAudio(): void {
    if (this.remoteAudioEl) {
      this.remoteAudioEl.srcObject = null;
    }
  }

  private resetCallState(errorMessage: string | null = null): void {
    this.currentSession = null;
    this.clearAudio();
    this.updateState({
      callState: 'idle',
      callDirection: null,
      remoteParty: '',
      isMuted: false,
      isOnHold: false,
      callStartedAt: null,
      lastError: errorMessage,
    });
  }

  private startRingtone(): void {
    this.stopRingtone();
    const playTone = () => {
      try {
        const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        if (!Ctx) return;
        this.audioCtx = this.audioCtx || new Ctx();
        const ctx = this.audioCtx;
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(440, ctx.currentTime);
        gain.gain.setValueAtTime(0.08, ctx.currentTime);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start();
        osc.stop(ctx.currentTime + 0.45);
      } catch {
        // Ses bağlamı engellenirse sessiz devam et
      }
    };

    playTone();
    this.ringInterval = window.setInterval(playTone, 1600);
  }

  private stopRingtone(): void {
    if (this.ringInterval !== null) {
      window.clearInterval(this.ringInterval);
      this.ringInterval = null;
    }
  }

  private setError(message: string): void {
    this.updateState({ lastError: message });
    this.pushLog('error', message);
  }

  private pushLog(level: SipLogEntry['level'], message: string): void {
    const entry: SipLogEntry = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      time: new Date().toLocaleTimeString('tr-TR'),
      level,
      message,
    };
    const nextLogs = [entry, ...this.state.logs].slice(0, 40);
    this.updateState({ logs: nextLogs });
  }

  private updateState(patch: Partial<SipPhoneSnapshot>): void {
    this.state = { ...this.state, ...patch };
    for (const listener of this.listeners) {
      listener(this.state);
    }
  }
}
