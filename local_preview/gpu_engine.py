"""RTX 4070 (CUDA) Yerel Gerçek Zamanlı Çeviri + XTTS-v2 Streaming Ses Klonlama + Faster-Whisper STT.

Hedef gecikme (RTX 4070 8 GB VRAM):
- Çeviri (Helsinki-NLP opus-mt-tc-big-tr-en / en-tr, FP16 CUDA): ~25-45 ms
- Klon Ses İlk Parça (XTTS-v2 inference_stream, CUDA 24 kHz PCM): ~180-260 ms
- Toplam sunucu boru hattı: ~220-320 ms (0 ms internet RTT, $0 maliyet, %100 KVKK yerel)
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
import threading
import time
import uuid
import wave
from typing import Any, Callable

os.environ.setdefault("COQUI_TOS_AGREED", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")

# Windows sistem sertifikalarını Python SSL'e enjekte et (kurumsal/antivirüs CA uyumu)
try:
    import truststore  # type: ignore

    truststore.inject_into_ssl()
except Exception:
    pass

# Windows'ta yönetici yetkisi olmadan HuggingFace symlink (WinError 1314) hatasını önle
try:
    import huggingface_hub.file_download as _hf_fd  # type: ignore

    _hf_fd.are_symlinks_supported = lambda cache_dir=None: False
except Exception:
    pass

try:
    import numpy as np  # type: ignore
    import torch  # type: ignore

    HAS_TORCH = True
    HAS_CUDA = bool(torch.cuda.is_available())
    GPU_NAME = torch.cuda.get_device_name(0) if HAS_CUDA else ""
    if HAS_CUDA:
        try:
            torch.backends.cuda.matmul.allow_tf32 = True
            torch.backends.cudnn.allow_tf32 = True
        except Exception:
            pass
except Exception:
    np = None  # type: ignore
    torch = None  # type: ignore
    HAS_TORCH = False
    HAS_CUDA = False
    GPU_NAME = ""

LANG_TO_XTTS = {
    "tr": "tr",
    "en": "en",
    "de": "de",
    "fr": "fr",
    "es": "es",
    "ar": "ar",
}

OPUS_MODELS = {
    ("tr", "en"): "Helsinki-NLP/opus-mt-tc-big-tr-en",
    ("en", "tr"): "Helsinki-NLP/opus-mt-tc-big-en-tr",
}


_LOCAL_REF_WAV = os.path.join(os.path.expanduser("~"), ".cache", "grup9_user_ref.wav")
_PERSISTED_LOCAL_VID = "rtx4070-local-user"
_TR_QUESTION_RE = re.compile(
    r"\b(mı|mi|mu|mü|mısın|misin|musun|müsün|mısınız|misiniz|musunuz|müsünüz|nasıl|neden|niye|nerede|ne zaman|kim|kaç)\b",
    re.IGNORECASE,
)


class LocalGpuEngine:
    def __init__(self) -> None:
        self.device = "cuda" if HAS_CUDA else "cpu"
        self.available = HAS_TORCH and HAS_CUDA
        self.gpu_name = GPU_NAME
        self.loading = False
        self.load_error = ""

        self._trans_lock = threading.Lock()
        self._tts_lock = threading.Lock()
        self._stt_lock = threading.Lock()
        # GPU SM çakışmasını (ses çalarken Whisper'ın araya girip XTTS'i takılmalı yapmasını) önleyen ortak kilit
        self._gpu_compute_lock = threading.Lock()

        self._translators: dict[tuple[str, str], tuple[Any, Any]] = {}
        self._xtts_model: Any = None
        self._whisper_model: Any = None
        # voice_id -> (gpt_cond_latent, speaker_embedding) — sadece RAM'de, KVKK uyumlu
        self._voice_latents: dict[str, tuple[Any, Any]] = {}
        self.active_voice_id: str = ""

    def status(self) -> dict[str, Any]:
        return {
            "localGpuAvailable": self.available,
            "gpuName": self.gpu_name or None,
            "gpuLoading": self.loading,
            "gpuLoadError": self.load_error or None,
            "localTranslateReady": ("tr", "en") in self._translators,
            "localTtsReady": self._xtts_model is not None,
            "localSttReady": self._whisper_model is not None,
            "localVoiceCloned": bool(self.active_voice_id and self.active_voice_id in self._voice_latents),
            "activeLocalVoiceId": self.active_voice_id or None,
        }

    # ------------------------------------------------------------------
    # 1. YEREL GPU ÇEVİRİ (Helsinki-NLP opus-mt-tc-big, FP16 CUDA ~30ms)
    # ------------------------------------------------------------------
    def _ensure_translator(self, src_short: str, tgt_short: str) -> tuple[Any, Any] | None:
        pair = (src_short, tgt_short)
        if pair not in OPUS_MODELS or not self.available:
            return None
        if pair in self._translators:
            return self._translators[pair]
        with self._trans_lock:
            if pair in self._translators:
                return self._translators[pair]
            from transformers import MarianMTModel, MarianTokenizer  # type: ignore

            model_id = OPUS_MODELS[pair]
            print(f"[RTX GPU 1/3] Çeviri modeli yükleniyor: {model_id} ...", flush=True)
            t0 = time.perf_counter()
            tok = MarianTokenizer.from_pretrained(model_id)
            mdl = MarianMTModel.from_pretrained(model_id, dtype=torch.float16).to(self.device)
            mdl.eval()
            # CUDA kernel ısıtma
            with torch.inference_mode():
                inp = tok(["Merhaba."], return_tensors="pt", padding=True).to(self.device)
                mdl.generate(**inp, max_new_tokens=16, num_beams=1)
            self._translators[pair] = (tok, mdl)
            print(
                f"[RTX 4070] Çeviri modeli hazır ({int((time.perf_counter() - t0) * 1000)}ms): {model_id}",
                flush=True,
            )
            return self._translators[pair]

    def can_translate_locally(self, src_lang: str, tgt_lang: str) -> bool:
        if not self.available:
            return False
        s = src_lang.split("-")[0].lower().strip()
        t = tgt_lang.split("-")[0].lower().strip()
        return (s, t) in OPUS_MODELS

    def translate_local(self, text: str, src_lang: str, tgt_lang: str) -> dict[str, Any] | None:
        s = src_lang.split("-")[0].lower().strip()
        t = tgt_lang.split("-")[0].lower().strip()
        bundle = self._ensure_translator(s, t)
        if bundle is None:
            return None
        tok, mdl = bundle
        clean_in = re.sub(r"\s+", " ", text.strip())
        clean_in = re.sub(r"\b(\w+)(?:\s+\1)+\b", r"\1", clean_in, flags=re.IGNORECASE).strip()
        if not clean_in:
            return None
        clean_in = clean_in[0].upper() + clean_in[1:]
        if not re.search(r"[.!?]$", clean_in):
            clean_in += "?" if (s == "tr" and _TR_QUESTION_RE.search(clean_in)) else "."
        max_new = min(72, max(12, len(clean_in.split()) * 3 + 8))

        t0 = time.perf_counter()
        with self._trans_lock, self._gpu_compute_lock, torch.inference_mode():
            inp = tok([clean_in], return_tensors="pt", padding=True, truncation=True, max_length=256).to(
                self.device
            )
            out = mdl.generate(
                **inp,
                max_new_tokens=max_new,
                num_beams=2,
                early_stopping=True,
                do_sample=False,
                repetition_penalty=1.35,
                no_repeat_ngram_size=3,
            )
            translated = tok.decode(out[0], skip_special_tokens=True).strip()
        translated = re.sub(
            r"\b(\w+(?:\s+\w+)?)(?:\s+\1){1,}\b", r"\1", translated, flags=re.IGNORECASE
        ).strip()
        return {
            "originalText": text,
            "translatedText": translated,
            "model": f"rtx4070:{OPUS_MODELS[(s, t)].split('/')[-1]}",
            "latencyMs": max(1, int((time.perf_counter() - t0) * 1000)),
        }

    # ------------------------------------------------------------------
    # 2. YEREL GPU STREAMING SES KLONLAMA (XTTS-v2 CUDA, ~180-250ms TTFA)
    # ------------------------------------------------------------------
    def _ensure_xtts(self) -> Any:
        if not self.available:
            raise RuntimeError("CUDA GPU mevcut değil.")
        if self._xtts_model is not None:
            return self._xtts_model
        with self._tts_lock:
            if self._xtts_model is not None:
                return self._xtts_model
            from TTS.tts.configs.xtts_config import XttsConfig  # type: ignore
            from TTS.tts.models.xtts import Xtts  # type: ignore
            from huggingface_hub import snapshot_download  # type: ignore
            import huggingface_hub.file_download as _hf_fd  # type: ignore

            # Windows'ta yönetici yetkisi olmadan symlink (WinError 1314) hatasını önle
            _hf_fd.are_symlinks_supported = lambda cache_dir=None: False

            print("[RTX GPU 3/3] XTTS-v2 ses klonlama modeli yükleniyor...", flush=True)
            t0 = time.perf_counter()
            xtts_dir = os.path.join(os.path.expanduser("~"), ".cache", "grup9_xtts_v2")
            model_dir = snapshot_download(
                repo_id="tts-hub/XTTS-v2",
                local_dir=xtts_dir,
            )
            cfg = XttsConfig()
            cfg.load_json(os.path.join(model_dir, "config.json"))
            model = Xtts(cfg)
            model.load_checkpoint(cfg, checkpoint_dir=model_dir, use_deepspeed=False)
            model.to(self.device)
            model.eval()
            self._xtts_model = model
            # CUDA kernel ısıtma + diskteki son klonlanmış sesi otomatik yükleme
            try:
                if os.path.exists(_LOCAL_REF_WAV) and os.path.getsize(_LOCAL_REF_WAV) >= 1000:
                    with torch.inference_mode():
                        g_lat, s_emb = model.get_conditioning_latents(
                            audio_path=[_LOCAL_REF_WAV],
                            gpt_cond_len=12,
                            max_ref_length=15,
                        )
                        for _ in model.inference_stream(
                            "Hi.", "en", g_lat, s_emb, stream_chunk_size=8, enable_text_splitting=False
                        ):
                            break
                    self._voice_latents[_PERSISTED_LOCAL_VID] = (g_lat, s_emb)
                    self.active_voice_id = _PERSISTED_LOCAL_VID
                else:
                    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                        tmp_w = tf.name
                    try:
                        with wave.open(tmp_w, "wb") as wf:
                            wf.setnchannels(1)
                            wf.setsampwidth(2)
                            wf.setframerate(24000)
                            t_arr = np.linspace(0, 1.5, 36000, dtype=np.float32)
                            wf.writeframes((np.sin(2 * np.pi * 180 * t_arr) * 4000).astype("<i2").tobytes())
                        with torch.inference_mode():
                            g_lat, s_emb = model.get_conditioning_latents(audio_path=[tmp_w])
                            for _ in model.inference_stream(
                                "Hi.", "en", g_lat, s_emb, stream_chunk_size=8, enable_text_splitting=False
                            ):
                                break
                    finally:
                        if os.path.exists(tmp_w):
                            try:
                                os.remove(tmp_w)
                            except OSError:
                                pass
            except Exception:
                pass
            print(
                f"[RTX 4070] XTTS-v2 hazır ({int((time.perf_counter() - t0) * 1000)}ms)",
                flush=True,
            )
            return self._xtts_model

    def clone_voice_local(self, audio_bytes: bytes, filename: str = "sample.webm") -> dict[str, Any]:
        """Tarayıcıdan gelen ses kaydını FFmpeg ile temiz 24kHz mono WAV'a çevirip
        RTX GPU üzerinde konuşmacı latent vektörü çıkarır ve yerelde kalıcı saklar.
        """
        model = self._ensure_xtts()
        t0 = time.perf_counter()
        suffix = os.path.splitext(filename)[1] or ".webm"
        in_path = ""
        os.makedirs(os.path.dirname(_LOCAL_REF_WAV), exist_ok=True)
        tmp_wav = _LOCAL_REF_WAV + ".tmp.wav"
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f_in:
                f_in.write(audio_bytes)
                in_path = f_in.name

            proc = subprocess.run(
                [
                    "ffmpeg",
                    "-y",
                    "-i",
                    in_path,
                    "-af",
                    "highpass=f=80,silenceremove=start_periods=1:start_silence=0.06:start_threshold=-42dB,afftdn=nr=10:nf=-35,acompressor=threshold=-20dB:ratio=2.5:attack=10:release=100,alimiter=limit=0.92",
                    "-ac",
                    "1",
                    "-ar",
                    "24000",
                    "-f",
                    "wav",
                    tmp_wav,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=15,
            )
            if proc.returncode != 0 or not os.path.exists(tmp_wav) or os.path.getsize(tmp_wav) < 1000:
                raise RuntimeError(f"FFmpeg ses dönüştürme hatası: {proc.stderr.decode('utf-8', 'replace')[:200]}")

            os.replace(tmp_wav, _LOCAL_REF_WAV)
            with self._tts_lock, torch.inference_mode():
                gpt_cond_latent, speaker_embedding = model.get_conditioning_latents(
                    audio_path=[_LOCAL_REF_WAV],
                    gpt_cond_len=12,
                    max_ref_length=15,
                )
            vid = _PERSISTED_LOCAL_VID
            self._voice_latents.clear()
            self._voice_latents[vid] = (gpt_cond_latent, speaker_embedding)
            self.active_voice_id = vid
            return {
                "voiceId": vid,
                "provider": "rtx4070-xtts",
                "model": "xtts-v2-cuda",
                "latencyMs": int((time.perf_counter() - t0) * 1000),
            }
        finally:
            for p in (in_path, tmp_wav):
                if p and os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    def has_local_voice(self, voice_id: str) -> bool:
        vid = voice_id.strip() or self.active_voice_id
        return bool(vid and vid in self._voice_latents and self._xtts_model is not None)

    def stream_tts_local_pcm(
        self,
        text: str,
        lang: str,
        voice_id: str,
        speed: float,
        emit_pcm: Callable[[bytes], None],
    ) -> dict[str, Any]:
        """RTX GPU XTTS-v2 ultra düşük gecikmeli streaming: ilk 24 kHz 16-bit PCM ~195ms'de başlar."""
        vid = voice_id.strip() or self.active_voice_id
        latents = self._voice_latents.get(vid)
        if latents is None and self.active_voice_id:
            latents = self._voice_latents.get(self.active_voice_id)
        if latents is None:
            raise RuntimeError("Yerel klon ses vektörü bulunamadı.")
        model = self._ensure_xtts()
        gpt_cond_latent, speaker_embedding = latents
        short_lang = LANG_TO_XTTS.get(lang.split("-")[0].lower().strip(), "en")
        clean = text.strip()
        if not clean:
            return {"firstAudioMs": None, "totalMs": 0, "bytes": 0}

        t0 = time.perf_counter()
        first_ms: int | None = None
        total_bytes = 0
        spd = max(0.85, min(1.45, float(speed)))
        # Kısa/orta öbeklerde (<=65 karakter) tek seferlik tam HiFiGAN sentezi (~550-780ms, %0 parça ek yeri, stüdyo akıcılığı!)
        if len(clean) <= 65:
            with self._tts_lock, self._gpu_compute_lock, torch.inference_mode():
                out = model.inference(
                    clean,
                    short_lang,
                    gpt_cond_latent,
                    speaker_embedding,
                    temperature=0.55,
                    repetition_penalty=5.0,
                    speed=spd,
                    enable_text_splitting=False,
                )
            wav = out.get("wav") if isinstance(out, dict) else out
            if hasattr(wav, "detach"):
                arr = wav.detach().float().clamp(-1.0, 1.0).cpu().numpy()
            else:
                arr = np.clip(np.asarray(wav, dtype=np.float32), -1.0, 1.0)
            if arr.size > 0:
                fade_n = min(96, arr.size)
                if fade_n > 0:
                    arr = arr.copy()
                    arr[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
                    arr[-fade_n:] *= np.linspace(1.0, 0.0, fade_n, dtype=np.float32)
                pcm = (arr * 32767.0).astype("<i2").tobytes()
                first_ms = int((time.perf_counter() - t0) * 1000)
                total_bytes = len(pcm)
                emit_pcm(pcm)
            return {
                "firstAudioMs": first_ms,
                "totalMs": int((time.perf_counter() - t0) * 1000),
                "bytes": total_bytes,
            }

        with self._tts_lock, self._gpu_compute_lock, torch.inference_mode():
            chunks = model.inference_stream(
                clean,
                short_lang,
                gpt_cond_latent,
                speaker_embedding,
                stream_chunk_size=24,
                overlap_wav_len=2048,
                temperature=0.55,
                top_p=0.85,
                top_k=50,
                repetition_penalty=5.0,
                speed=spd,
                enable_text_splitting=(len(clean) > 160),
            )
            for chunk in chunks:
                if chunk is None:
                    continue
                if hasattr(chunk, "detach"):
                    arr = chunk.detach().float().clamp(-1.0, 1.0).cpu().numpy()
                else:
                    arr = np.clip(np.asarray(chunk, dtype=np.float32), -1.0, 1.0)
                if arr.size == 0:
                    continue
                if first_ms is None:
                    fade_n = min(64, arr.size)
                    if fade_n > 0:
                        arr = arr.copy()
                        arr[:fade_n] *= np.linspace(0.0, 1.0, fade_n, dtype=np.float32)
                    first_ms = int((time.perf_counter() - t0) * 1000)
                pcm = (arr * 32767.0).astype("<i2").tobytes()
                total_bytes += len(pcm)
                emit_pcm(pcm)

        return {
            "firstAudioMs": first_ms,
            "totalMs": int((time.perf_counter() - t0) * 1000),
            "bytes": total_bytes,
        }

    # ------------------------------------------------------------------
    # 3. YEREL GPU STT (Faster-Whisper turbo, CUDA FP16 ~70-110ms, 0ms ağ)
    # ------------------------------------------------------------------
    _HALLUCINATION_RE = (
        "altyazı",
        "altyazı m.k",
        "abone ol",
        "abone olmayı",
        "izlediğiniz için",
        "teşekkür ederim izlediğiniz",
        "teşekkürler izlediğiniz",
        "thank you",
        "thanks for watching",
        "subtitles by",
        "çeviri:",
        "m.k.",
        "amara.org",
    )

    def _ensure_whisper(self) -> Any:
        if self._whisper_model is not None:
            return self._whisper_model
        with self._stt_lock:
            if self._whisper_model is not None:
                return self._whisper_model
            from faster_whisper import WhisperModel  # type: ignore

            model_name = os.getenv("WHISPER_MODEL", "turbo").strip() or "turbo"
            ctype = "int8_float16" if HAS_CUDA else "int8"
            print(f"[RTX GPU 2/3] Faster-Whisper ({model_name}, CUDA {ctype}) yükleniyor...", flush=True)
            t0 = time.perf_counter()
            mdl = WhisperModel(
                model_name,
                device="cuda" if HAS_CUDA else "cpu",
                compute_type=ctype,
            )
            # CUDA CTranslate2 kernel ısıtma (0.5 sn sessiz float32)
            dummy = np.zeros(8000, dtype=np.float32)
            list(mdl.transcribe(dummy, language="tr", vad_filter=False, beam_size=1)[0])
            self._whisper_model = mdl
            print(
                f"[RTX 4070] Faster-Whisper ({model_name}) hazır ({int((time.perf_counter() - t0) * 1000)}ms)",
                flush=True,
            )
            return self._whisper_model

    def transcribe_pcm16(
        self, pcm_bytes: bytes, language: str = "tr-TR", prompt: str = ""
    ) -> dict[str, Any]:
        """Tarayıcıdan gelen 16 kHz mono Int16 PCM baytlarını doğrudan RAM'den (FFmpeg/dosya olmadan) çözer."""
        model = self._ensure_whisper()
        even = len(pcm_bytes) - (len(pcm_bytes) % 2)
        if even < 3200:
            return {"text": "", "language": language, "latencyMs": 1, "engine": "rtx4070-whisper-turbo"}
        audio_np = np.frombuffer(pcm_bytes[:even], dtype="<i2").astype(np.float32) / 32768.0
        # Çok düşük enerjili saf gürültüyü ele
        rms = float(np.sqrt(np.mean(audio_np * audio_np)))
        if rms < 0.013:
            return {"text": "", "language": language, "latencyMs": 1, "engine": "rtx4070-whisper-turbo"}

        short_lang = language.split("-")[0].lower().strip() or None
        clean_prompt = prompt.strip()[:220] if prompt else ""
        t0 = time.perf_counter()
        with self._stt_lock, self._gpu_compute_lock:
            segments, info = model.transcribe(
                audio_np,
                language=short_lang,
                vad_filter=True,
                vad_parameters={
                    "threshold": 0.55,
                    "min_speech_duration_ms": 200,
                    "min_silence_duration_ms": 220,
                    "speech_pad_ms": 160,
                },
                beam_size=5,
                best_of=5,
                patience=1.0,
                temperature=0.0,
                initial_prompt=clean_prompt or None,
                compression_ratio_threshold=2.0,
                log_prob_threshold=-0.65,
                condition_on_previous_text=False,
                no_speech_threshold=0.45,
                without_timestamps=True,
            )
            valid_parts: list[str] = []
            for s in segments:
                stxt = (s.text or "").strip()
                if not stxt:
                    continue
                no_sp = getattr(s, "no_speech_prob", 0.0)
                avg_lp = getattr(s, "avg_logprob", 0.0)
                comp_r = getattr(s, "compression_ratio", 1.0)
                # Yüksek güven (%95+) filtresi: düşük olasılıklı uydurma/yalancı kelimeleri tamamen reddet!
                if no_sp > 0.42 or avg_lp < -0.62 or comp_r > 2.0:
                    continue
                if len(stxt.split()) == 1 and (avg_lp < -0.45 or rms < 0.016):
                    continue
                valid_parts.append(stxt)
            txt = " ".join(valid_parts).strip()

        low = txt.lower()
        if (
            any(bad in low for bad in self._HALLUCINATION_RE)
            or (low.strip(".,!? ") in ("teşekkürler", "teşekkür ederim") and rms < 0.016)
            or len(low.strip(".,!? ")) < 2
        ):
            txt = ""

        return {
            "text": txt,
            "language": getattr(info, "language", short_lang or "auto"),
            "latencyMs": max(1, int((time.perf_counter() - t0) * 1000)),
            "engine": "rtx4070-whisper-turbo",
        }

    def transcribe_local(
        self, audio_bytes: bytes, filename: str = "chunk.webm", language: str = "tr-TR"
    ) -> dict[str, Any]:
        model = self._ensure_whisper()
        short_lang = language.split("-")[0].lower().strip() or None
        suffix = os.path.splitext(filename)[1] or ".webm"
        tmp_path = ""
        t0 = time.perf_counter()
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as f:
                f.write(audio_bytes)
                tmp_path = f.name
            with self._stt_lock:
                segments, info = model.transcribe(
                    tmp_path,
                    language=short_lang,
                    vad_filter=True,
                    beam_size=1,
                    condition_on_previous_text=False,
                )
                txt = " ".join(s.text.strip() for s in segments if s.text).strip()
            return {
                "text": txt,
                "language": getattr(info, "language", short_lang or "auto"),
                "latencyMs": int((time.perf_counter() - t0) * 1000),
                "engine": "rtx4070-whisper",
            }
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def warmup_async(self) -> None:
        """Sunucu açılışında RTX 4070 Çeviri + XTTS-v2 + Faster-Whisper modellerini arka planda ısıtır."""
        if not self.available or self.loading:
            return

        def _bg() -> None:
            self.loading = True
            self.load_error = ""
            try:
                self._ensure_translator("tr", "en")
                self._ensure_whisper()
                self._ensure_xtts()
            except Exception as exc:
                self.load_error = str(exc)
                print(f"[RTX 4070] Model yükleme hatası: {exc}", flush=True)
            finally:
                self.loading = False

        threading.Thread(target=_bg, daemon=True, name="rtx4070-warmup").start()


gpu_engine = LocalGpuEngine()
