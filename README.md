# Real-Time Voice-Cloned - Translation

Ultra-low-latency **real-time speech-to-speech translation with instant voice cloning** — supporting both a **100% local NVIDIA CUDA GPU pipeline** (zero API cost, privacy-first) and optional cloud fallbacks (**Claude**, **Fish Audio**, **Cartesia Sonic**), plus a full **WebRTC/SIP browser softphone** and **6G semantic communication** integration module.

> **Built for real conversations:** Speak naturally in Turkish (or English, German, French, Spanish, Arabic) and hear the translated speech streamed back in **your own cloned voice**.

---

## Features

- **100% Local GPU Mode (`local_preview/`)** — Tested on NVIDIA RTX 4070 (8 GB VRAM):
  - **STT:** `Faster-Whisper` (`turbo`, CUDA `int8_float16`) directly from 16 kHz PCM in RAM (no disk I/O, built-in VAD & hallucination filtering)
  - **Translation:** `Helsinki-NLP/opus-mt-tc-big-tr-en` & `en-tr` (FP16 CUDA, ~25–45 ms) with optional **Claude** streaming fallback for multi-language & self-repair translation
  - **Voice Cloning & Streaming TTS:** `XTTS-v2` (CUDA 24 kHz PCM streaming, ~180–260 ms time-to-first-audio; single-pass HiFiGAN synthesis for short utterances)
  - **Instant Phrase & Audio Cache:** `<1 ms` emergency/quick phrase translation cache + RAM PCM audio cache
- **Cloud Voice & LLM Backends (Optional):**
  - **Claude API** streaming SSE token piping directly into a warm **Fish Audio** RFC 6455 WebSocket (`s2.1-pro-free`)
  - **Cartesia Sonic** alternative instant voice cloning & TTS
- **WebRTC / SIP Softphone Stack (`client/` + `server/` / `fastapi_module/`):**
  - Browser-based SIP calling via `JsSIP`
  - Drop-in **FastAPI** router (`from fastapi_module import voice_router`) or **Node.js/TypeScript** proxy
  - Optional 6G semantic transmission & SMS fallback integration

---

## Architecture

```mermaid
flowchart LR
    Mic["Microphone (16 kHz PCM)"] --> STT["STT\nFaster-Whisper (CUDA)\nor Web Speech API"]
    STT --> Cache{"Phrase Cache\n(<1 ms)"}
    Cache -- hit --> TTS
    Cache -- miss --> MT["Translation\nOPUS-MT FP16 (CUDA)\nor Claude SSE"]
    MT --> TTS["Voice-Cloned TTS\nXTTS-v2 (CUDA 24 kHz)\nor Fish Audio WS / Cartesia"]
    TTS --> Speaker["Streaming Audio Output\n+ Live Subtitles"]
    MT -. optional .-> SixG["6G SemCom / SMS Fallback"]
```

---

## Repository Structure

| Path | Description |
| :--- | :--- |
| `local_preview/server.py` | Zero-external-dependency Python 3.11 HTTP/streaming server (`http://localhost:8090`) |
| `local_preview/gpu_engine.py` | Local CUDA engine (`Faster-Whisper` + `OPUS-MT` + `XTTS-v2` streaming) |
| `local_preview/index.html` | Single-page real-time voice cloning & live translation UI |
| `local_preview/requirements-gpu.txt` | Optional local CUDA GPU Python dependencies |
| `local_preview/enable_rtx_gpu.ps1` | Windows helper to point `.venv` at Python 3.11 and verify CUDA |
| `fastapi_module/` | Drop-in FastAPI router (`voice_router`), phrase cache, STT/TTS & NCVAV client |
| `client/` | React + TypeScript + Vite WebRTC/SIP softphone frontend (`JsSIP`) |
| `server/` | Node.js + TypeScript Express proxy for SIP/WebRTC & Claude |
| `deploy/` | Nginx reverse proxy config, systemd unit & Ubuntu setup script |
| `tests/smoke_test.py` | Offline unit/syntax checks & optional `--live` integration test |

---

## Quick Start — Local Voice-Cloned Translation Studio (`local_preview/`)

### Prerequisites
- **Python 3.11** (recommended for CUDA/XTTS-v2 compatibility)
- **FFmpeg** installed and available in `PATH` (used to clean & resample voice cloning samples to 24 kHz mono WAV)
- **Optional (for local GPU mode):** NVIDIA GPU with CUDA (>= 8 GB VRAM recommended)

### 1. Clone & configure environment

```bash
git clone https://github.com/emrkngrfdn/Real-time-voice-cloned-translation.git
cd Real-time-voice-cloned-translation
cp .env.example .env
```

- **Local GPU mode** works with zero API keys (for TR ↔ EN + local XTTS-v2 voice cloning).
- **Cloud mode** requires at least one of: `ANTHROPIC_API_KEY` (Claude translation), `FISH_API_KEY` (Fish Audio voice cloning/TTS), or `CARTESIA_API_KEY`.

### 2. Run (Cloud / Zero-Install stdlib mode)

No `pip install` required if you only want cloud backends:

```bash
python local_preview/server.py
```

Open **http://localhost:8090** in Chrome/Edge.

### 3. Run with Local NVIDIA CUDA GPU (Recommended)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

# Install PyTorch with CUDA first (adjust cu121/cu124 for your driver)
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
pip install -r local_preview/requirements-gpu.txt

python local_preview/server.py
```

On first launch, models download automatically into HuggingFace/user cache (`~/.cache/grup9_xtts_v2` for XTTS-v2) and warm up asynchronously in the background.

Open **http://localhost:8090**, record a short clean voice sample (5–12 seconds) to clone your voice, and start speaking!

---

## Full WebRTC / SIP Softphone Stack (`client/` + `server/` or `fastapi_module/`)

### Node.js Development Mode (Frontend + Express Proxy)

```bash
npm install
npm run install:all
npm run dev
```

- Frontend: `http://localhost:5173`
- Backend API Proxy: `http://localhost:3001`

### Drop-in FastAPI Integration

```bash
pip install -r fastapi_module/requirements.txt
```

```python
from fastapi_module import voice_router

app.include_router(voice_router)
```

For production Ubuntu 24.04 deployment behind Nginx (HTTPS/WSS is required for browser microphone/WebRTC access), see [deploy/nginx-grup9-voice.conf](deploy/nginx-grup9-voice.conf) and [deploy/setup_ubuntu.sh](deploy/setup_ubuntu.sh).

---

## Environment Variables (`.env.example`)

| Variable | Purpose | Required? |
| :--- | :--- | :--- |
| `LOCAL_PREVIEW_PORT` | Port for `local_preview/server.py` (default `8090`) | No |
| `WHISPER_MODEL` | Faster-Whisper model size (default `turbo`) | No |
| `ANTHROPIC_API_KEY` | Claude API key for cloud translation & self-repair | Cloud mode |
| `ANTHROPIC_MODEL` | Claude model ID | No |
| `FISH_API_KEY` | Fish Audio API key for cloud voice cloning & WS TTS | Optional |
| `FISH_MODEL_ID` | Fish Audio model (default `s2.1-pro-free`) | No |
| `CARTESIA_API_KEY` | Cartesia Sonic API key (alternative TTS/cloning) | Optional |
| `NCVAV_TOKEN` / `NCVAV_USERNAME`+`PASSWORD` | NCVAV SIP PBX REST API credentials | WebRTC mode |
| `SIP_WSS_URL` / `SIP_DOMAIN` | WebRTC SIP server endpoints | WebRTC mode |
| `SIXG_API_URL` / `SIXG_WS_URL` | Optional 6G SemCom simulation endpoints | Optional |

---

## Testing

Run offline structure, Python syntax, `.gitignore` safety, and `<5 ms` phrase cache checks:

```bash
python tests/smoke_test.py
```

Run live integration checks against a running server:

```bash
python tests/smoke_test.py --live http://127.0.0.1:8090
```

---

## Privacy & Security

- **Zero secret leaks:** `.env`, local virtualenvs (`.venv/`), caches, and recorded audio files (`*.wav`, `*.mp3`, `*.webm`) are excluded via `.gitignore`.
- **Local-first processing:** In CUDA GPU mode, speech recognition, translation, and voice-cloned synthesis all run locally on your machine with zero audio leaving your network.
- **No persistent transcript storage:** Subtitles and STT buffers are kept in memory only.

---

## Türkçe Hızlı Başlangıç

1. Depoyu klonlayın ve `.env` dosyasını oluşturun:
   ```bash
   git clone https://github.com/emrkngrfdn/Real-time-voice-cloned-translation.git
   cd Real-time-voice-cloned-translation
   cp .env.example .env
   ```
2. **Yerel NVIDIA GPU (RTX 4070 vb.) ile ücretsiz & hızlı çalıştırma:**
   - Python 3.11 + FFmpeg kurulu olduğundan emin olun.
   - Sanal ortam oluşturup `torch` (CUDA) ve `local_preview/requirements-gpu.txt` paketlerini kurun.
   - `python local_preview/server.py` komutunu çalıştırıp **http://localhost:8090** adresini açın.
   - Mikrofondan 5–12 saniyelik temiz bir ses örneği kaydedip kendi sesinizi klonlayın ve canlı çeviriye başlayın.
3. **Bulut modu (GPU olmadan):** `.env` dosyasına `ANTHROPIC_API_KEY` ve opsiyonel olarak `FISH_API_KEY` / `CARTESIA_API_KEY` ekleyip doğrudan `python local_preview/server.py` çalıştırın.
4. **Test:** `python tests/smoke_test.py`

---

## License

Released under the [MIT License](LICENSE).
