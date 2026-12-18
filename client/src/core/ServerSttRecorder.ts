import { api } from './api';

export interface ServerSttCallbacks {
  onTranscript: (text: string) => void;
  onError: (message: string) => void;
  onStateChange: (listening: boolean) => void;
}

const SPEECH_RMS_THRESHOLD = 0.022;
const SILENCE_COMMIT_MS = 380;
const MIN_SPEECH_MS = 220;
const MAX_UTTERANCE_MS = 6000;
const VAD_POLL_MS = 30;

/**
 * Akıllı Web Audio VAD (Voice Activity Detection) destekli Sunucu STT Kaydedicisi:
 * - Sabit 3.5 sn beklemek yerine mikrofon ses şiddetini (RMS) her 30 ms'de bir ölçer.
 * - Konuşma başladığında kaydı açar, konuşma bittikten yalnızca 380 ms sonra
 *   ses parçasını anında kesip POST /api/speech/stt (Faster-Whisper) ucuna gönderir.
 */
export class ServerSttRecorder {
  private stream: MediaStream | null = null;
  private audioCtx: AudioContext | null = null;
  private analyser: AnalyserNode | null = null;
  private vadTimer: number | null = null;

  private recorder: MediaRecorder | null = null;
  private chunks: Blob[] = [];
  private mimeType = 'audio/webm';

  private running = false;
  private isRecordingUtterance = false;
  private speechStartedAt = 0;
  private lastVoiceAt = 0;

  private lang = 'tr-TR';
  private callbacks: ServerSttCallbacks;

  constructor(callbacks: ServerSttCallbacks) {
    this.callbacks = callbacks;
  }

  public async start(lang: string): Promise<void> {
    this.lang = lang;
    if (this.running) return;

    try {
      this.stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
      const Ctx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      this.audioCtx = new Ctx();
      const source = this.audioCtx.createMediaStreamSource(this.stream);
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = 1024;
      source.connect(this.analyser);

      this.mimeType = MediaRecorder.isTypeSupported('audio/webm;codecs=opus')
        ? 'audio/webm;codecs=opus'
        : 'audio/webm';

      this.running = true;
      this.callbacks.onStateChange(true);
      this.startVadLoop();
    } catch (err) {
      this.running = false;
      this.callbacks.onStateChange(false);
      this.callbacks.onError(
        err instanceof Error ? err.message : 'Mikrofon erişimi sağlanamadı.',
      );
    }
  }

  public setLanguage(lang: string): void {
    this.lang = lang;
  }

  public stop(): void {
    this.running = false;
    if (this.vadTimer !== null) {
      window.clearInterval(this.vadTimer);
      this.vadTimer = null;
    }
    this.stopCurrentRecorder(false);
    if (this.audioCtx) {
      void this.audioCtx.close();
      this.audioCtx = null;
    }
    this.analyser = null;
    if (this.stream) {
      this.stream.getTracks().forEach((t) => t.stop());
      this.stream = null;
    }
    this.callbacks.onStateChange(false);
  }

  private startVadLoop(): void {
    if (!this.analyser) return;
    const buffer = new Float32Array(this.analyser.fftSize);

    this.vadTimer = window.setInterval(() => {
      if (!this.running || !this.analyser) return;
      this.analyser.getFloatTimeDomainData(buffer);

      let sum = 0;
      for (let i = 0; i < buffer.length; i += 1) {
        sum += buffer[i] * buffer[i];
      }
      const rms = Math.sqrt(sum / buffer.length);
      const now = Date.now();

      if (rms >= SPEECH_RMS_THRESHOLD) {
        this.lastVoiceAt = now;
        if (!this.isRecordingUtterance) {
          this.beginUtterance(now);
        }
      } else if (this.isRecordingUtterance) {
        const silentFor = now - this.lastVoiceAt;
        const spokenFor = now - this.speechStartedAt;
        if (silentFor >= SILENCE_COMMIT_MS || spokenFor >= MAX_UTTERANCE_MS) {
          const validSpeech = this.lastVoiceAt - this.speechStartedAt >= MIN_SPEECH_MS;
          this.stopCurrentRecorder(validSpeech);
        }
      }

      if (this.isRecordingUtterance && now - this.speechStartedAt >= MAX_UTTERANCE_MS) {
        this.stopCurrentRecorder(true);
      }
    }, VAD_POLL_MS);
  }

  private beginUtterance(now: number): void {
    if (!this.stream) return;
    this.isRecordingUtterance = true;
    this.speechStartedAt = now;
    this.lastVoiceAt = now;
    this.chunks = [];

    const rec = new MediaRecorder(this.stream, { mimeType: this.mimeType });
    this.recorder = rec;
    rec.ondataavailable = (evt) => {
      if (evt.data && evt.data.size > 0) {
        this.chunks.push(evt.data);
      }
    };
    rec.start();
  }

  private stopCurrentRecorder(shouldSend: boolean): void {
    this.isRecordingUtterance = false;
    const rec = this.recorder;
    this.recorder = null;
    if (!rec) return;

    const capturedChunks = this.chunks;
    const mime = this.mimeType;
    const lang = this.lang;

    rec.onstop = async () => {
      if (!shouldSend || capturedChunks.length === 0) return;
      const blob = new Blob(capturedChunks, { type: mime });
      if (blob.size < 1200) return;

      try {
        const res = await api.serverStt(blob, lang);
        if (res.text && res.text.trim()) {
          this.callbacks.onTranscript(res.text.trim());
        }
      } catch (err) {
        this.callbacks.onError(
          err instanceof Error ? err.message : 'Sunucu STT işleme hatası.',
        );
      }
    };

    if (rec.state !== 'inactive') {
      try {
        rec.stop();
      } catch {
        // Zaten durmuş olabilir
      }
    }
  }
}
