import { api } from './api';

export interface TtsVoiceOption {
  name: string;
  lang: string;
  voiceURI: string;
}

export interface TtsSpeakHooks {
  onStart?: () => void;
  onEnd?: () => void;
}

/**
 * Hibrit TTS Motoru:
 * - Sunucu Edge-TTS aktifse POST /api/speech/tts üzerinden Neural MP3 üretip oynatır.
 * - Aksi halde tarayıcı Web Speech Synthesis API'sine otomatik düşer.
 * - onStart / onEnd kancaları ile TTS konuşurken STT'nin akustik yankı yakalamasını önler.
 */
export class TextToSpeechEngine {
  private rate = 1.02;
  private preferredVoiceURI = '';
  private currentAudio: HTMLAudioElement | null = null;

  public static isSupported(): boolean {
    return typeof window !== 'undefined' && 'speechSynthesis' in window;
  }

  public setRate(rate: number): void {
    this.rate = Math.min(1.6, Math.max(0.7, rate));
  }

  public getRate(): number {
    return this.rate;
  }

  public setPreferredVoice(voiceURI: string): void {
    this.preferredVoiceURI = voiceURI;
  }

  public getVoices(): TtsVoiceOption[] {
    if (!TextToSpeechEngine.isSupported()) return [];
    return window.speechSynthesis.getVoices().map((v) => ({
      name: v.name,
      lang: v.lang,
      voiceURI: v.voiceURI,
    }));
  }

  public async speak(
    text: string,
    lang = 'en-US',
    preferServer = false,
    hooks?: TtsSpeakHooks,
  ): Promise<void> {
    const clean = text.trim();
    if (!clean) return;

    if (preferServer) {
      try {
        const blob = await api.serverTts(clean, lang, this.rate);
        const url = URL.createObjectURL(blob);
        this.cancel();
        const audio = new Audio(url);
        this.currentAudio = audio;
        let finished = false;
        const done = () => {
          if (finished) return;
          finished = true;
          URL.revokeObjectURL(url);
          hooks?.onEnd?.();
        };
        audio.onplay = () => hooks?.onStart?.();
        audio.onended = done;
        audio.onerror = done;
        await audio.play();
        return;
      } catch {
        hooks?.onEnd?.();
        // Sunucu TTS erişilemezse tarayıcı TTS'ine zarifçe düş
      }
    }

    if (!TextToSpeechEngine.isSupported()) return;
    const synth = window.speechSynthesis;
    const utterance = new SpeechSynthesisUtterance(clean);
    utterance.lang = lang;
    utterance.rate = this.rate;

    const voices = synth.getVoices();
    const prefix = lang.split('-')[0].toLowerCase();
    const matched =
      (this.preferredVoiceURI
        ? voices.find((v) => v.voiceURI === this.preferredVoiceURI)
        : undefined) ||
      voices.find((v) => v.lang.toLowerCase() === lang.toLowerCase()) ||
      voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
    if (matched) {
      utterance.voice = matched;
    }

    utterance.onstart = () => hooks?.onStart?.();
    utterance.onend = () => hooks?.onEnd?.();
    utterance.onerror = () => hooks?.onEnd?.();
    synth.speak(utterance);
  }

  public cancel(): void {
    if (this.currentAudio) {
      this.currentAudio.pause();
      this.currentAudio = null;
    }
    if (TextToSpeechEngine.isSupported()) {
      window.speechSynthesis.cancel();
    }
  }
}
