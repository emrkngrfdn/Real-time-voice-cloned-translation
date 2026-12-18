"""Sıfır dış bağımlılıklı yerel test sunucusu (Python 3.11 stdlib).
Kullanım: python local_preview/server.py
Adres: http://localhost:8090
"""
from __future__ import annotations

import asyncio
import base64
from collections import OrderedDict
import email.parser
import email.policy
import http.client
import importlib.util
import json
import os
import queue
import re
import select
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

try:
    import websockets  # type: ignore
except ImportError:
    websockets = None

# RTX 4070 Yerel GPU Motoru (.venv ile CUDA varsa otomatik aktif olur)
try:
    _gpu_spec = importlib.util.spec_from_file_location(
        "gpu_engine", Path(__file__).resolve().parent / "gpu_engine.py"
    )
    assert _gpu_spec and _gpu_spec.loader
    _gpu_mod = importlib.util.module_from_spec(_gpu_spec)
    _gpu_spec.loader.exec_module(_gpu_mod)
    gpu_engine = _gpu_mod.gpu_engine
except Exception:
    gpu_engine = None

ROOT = Path(__file__).resolve().parent.parent
HTML_FILE = Path(__file__).resolve().parent / "index.html"


def load_env_file() -> dict[str, str]:
    env_map: dict[str, str] = {}
    env_path = ROOT / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env_map[k.strip()] = v.strip()
    return env_map


ENV = load_env_file()
_VOICE_STATE_FILE = Path.home() / ".cache" / "grup9_voice_state.json"


def _load_persisted_voice() -> tuple[str, str]:
    try:
        if _VOICE_STATE_FILE.exists():
            data = json.loads(_VOICE_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                vid = str(data.get("voiceId", "")).strip()
                prov = str(data.get("provider", "")).strip().lower()
                if vid:
                    return vid, prov
    except Exception:
        pass
    return "", ""


def _save_persisted_voice(vid: str, provider: str) -> None:
    if not vid:
        return
    try:
        _VOICE_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        _VOICE_STATE_FILE.write_text(
            json.dumps({"voiceId": vid, "provider": provider}, ensure_ascii=False),
            encoding="utf-8",
        )
    except Exception:
        pass


_env_voice_id = (
    ENV.get("FISH_DEFAULT_VOICE_ID", "").strip()
    or ENV.get("CARTESIA_DEFAULT_VOICE_ID", "").strip()
)
_persisted_vid, _persisted_prov = _load_persisted_voice()
ACTIVE_VOICE_ID = _env_voice_id or _persisted_vid
ACTIVE_VOICE_PROVIDER = (
    ("fish" if ENV.get("FISH_API_KEY", "").strip() else ("cartesia" if ENV.get("CARTESIA_API_KEY", "").strip() else ""))
    if _env_voice_id
    else (_persisted_prov or ("fish" if ENV.get("FISH_API_KEY", "").strip() else ("cartesia" if ENV.get("CARTESIA_API_KEY", "").strip() else "")))
)


def refresh_env() -> dict[str, str]:
    global ENV
    ENV = load_env_file()
    return ENV


_SSL_CTX = ssl.create_default_context()


class _HttpsKeepAlivePool:
    """Thread-safe keep-alive HTTPS bağlantı havuzu (TCP_NODELAY + socket liveness kontrolü)."""

    def __init__(self, host: str, port: int = 443, max_idle: int = 4, max_age: float = 45.0) -> None:
        self.host = host
        self.port = port
        self.max_age = max_age
        self._pool: queue.LifoQueue[tuple[http.client.HTTPSConnection, float]] = queue.LifoQueue(maxsize=max_idle)
        self._warming = False

    def _new_conn(self, timeout: float = 15.0) -> http.client.HTTPSConnection:
        raw = socket.create_connection((self.host, self.port), timeout=timeout)
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        tls = _SSL_CTX.wrap_socket(raw, server_hostname=self.host)
        conn = http.client.HTTPSConnection(self.host, self.port, timeout=timeout)
        conn.sock = tls
        return conn

    @staticmethod
    def _is_alive(conn: http.client.HTTPSConnection) -> bool:
        sock = getattr(conn, "sock", None)
        if sock is None:
            return False
        try:
            r, _, _ = select.select([sock], [], [], 0)
            if r:
                # Veri beklenmiyorsa okunabilir olması EOF/kapanış demektir
                return False
            return True
        except Exception:
            return False

    def checkout(self, timeout: float = 15.0) -> http.client.HTTPSConnection:
        now = time.monotonic()
        while True:
            try:
                conn, created_at = self._pool.get_nowait()
            except queue.Empty:
                return self._new_conn(timeout=timeout)
            if (now - created_at) <= self.max_age and self._is_alive(conn):
                conn.timeout = timeout
                if getattr(conn, "sock", None) is not None:
                    try:
                        conn.sock.settimeout(timeout)
                    except Exception:
                        pass
                return conn
            try:
                conn.close()
            except Exception:
                pass

    def checkin(self, conn: http.client.HTTPSConnection | None) -> None:
        if conn is None or getattr(conn, "sock", None) is None:
            return
        try:
            self._pool.put_nowait((conn, time.monotonic()))
        except queue.Full:
            try:
                conn.close()
            except Exception:
                pass

    def warm(self) -> None:
        if self._warming or not self._pool.empty():
            return
        self._warming = True
        try:
            conn = self._new_conn(timeout=8.0)
            self.checkin(conn)
        except Exception:
            pass
        finally:
            self._warming = False


_CLAUDE_POOL = _HttpsKeepAlivePool("api.anthropic.com")
_FISH_HTTP_POOL = _HttpsKeepAlivePool("api.fish.audio")
_AUDIO_CACHE_LOCK = threading.Lock()
_CLONED_AUDIO_CACHE: OrderedDict[tuple[str, str, float], bytes] = OrderedDict()
_AUDIO_CACHE_MAX = 80
_LAST_TEMP_FISH_VOICE_ID = ""

# Dedicated background asyncio event loop for warm Fish Audio WebSocket pool
_BG_LOOP = asyncio.new_event_loop()


def _run_bg_loop() -> None:
    asyncio.set_event_loop(_BG_LOOP)
    _BG_LOOP.run_forever()


threading.Thread(target=_run_bg_loop, daemon=True, name="fish-ws-loop").start()


def _norm_audio_key(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\wçğıöşüÇĞİÖŞÜ\s]", "", text.lower())).strip()


def _audio_cache_get(vid: str, text: str, speed: float) -> bytes | None:
    key = (vid, _norm_audio_key(text), round(speed, 2))
    with _AUDIO_CACHE_LOCK:
        data = _CLONED_AUDIO_CACHE.get(key)
        if data is not None:
            _CLONED_AUDIO_CACHE.move_to_end(key)
        return data


def _audio_cache_put(vid: str, text: str, speed: float, pcm: bytes) -> None:
    if not vid or not pcm or len(pcm) > 800_000:
        return
    key = (vid, _norm_audio_key(text), round(speed, 2))
    with _AUDIO_CACHE_LOCK:
        _CLONED_AUDIO_CACHE[key] = pcm
        _CLONED_AUDIO_CACHE.move_to_end(key)
        while len(_CLONED_AUDIO_CACHE) > _AUDIO_CACHE_MAX:
            _CLONED_AUDIO_CACHE.popitem(last=False)


class _StdlibFishWs:
    """Harici paket gerektirmeyen saf Python stdlib RFC 6455 WebSocket istemcisi."""

    def __init__(self, fish_key: str, model: str, timeout: float = 12.0) -> None:
        raw = socket.create_connection(("api.fish.audio", 443), timeout=timeout)
        try:
            raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
        self._sock = _SSL_CTX.wrap_socket(raw, server_hostname="api.fish.audio")
        self._sock.settimeout(timeout)
        self._rx_buf = bytearray()
        self._send_lock = threading.Lock()
        self.closed = False

        ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET /v1/tts/live HTTP/1.1\r\n"
            f"Host: api.fish.audio\r\n"
            f"Upgrade: websocket\r\n"
            f"Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {ws_key}\r\n"
            f"Sec-WebSocket-Version: 13\r\n"
            f"Authorization: Bearer {fish_key}\r\n"
            f"model: {model}\r\n"
            f"User-Agent: Mozilla/5.0\r\n\r\n"
        ).encode("utf-8")
        self._sock.sendall(req)

        hdr = bytearray()
        while b"\r\n\r\n" not in hdr:
            chunk = self._sock.recv(4096)
            if not chunk:
                self.close()
                raise RuntimeError("Fish WS el sıkışması kapandı")
            hdr.extend(chunk)
        sep = hdr.index(b"\r\n\r\n") + 4
        status_line = bytes(hdr[:sep]).decode("utf-8", "replace").splitlines()[0]
        if "101" not in status_line:
            self.close()
            raise RuntimeError(f"Fish WS reddedildi: {status_line}")
        if len(hdr) > sep:
            self._rx_buf.extend(hdr[sep:])

    def is_alive(self) -> bool:
        if self.closed:
            return False
        try:
            r, _, _ = select.select([self._sock], [], [], 0)
            return not bool(r)
        except Exception:
            return False

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            raise RuntimeError("WebSocket kapalı")
        mask = os.urandom(4)
        n = len(payload)
        if n < 126:
            hdr = struct.pack("!BB", 0x80 | opcode, 0x80 | n)
        elif n < 65536:
            hdr = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, n)
        else:
            hdr = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, n)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        with self._send_lock:
            self._sock.sendall(hdr + mask + masked)

    def send_binary(self, payload: bytes) -> None:
        self._send_frame(0x2, payload)

    def _read_exact(self, n: int) -> bytes:
        while len(self._rx_buf) < n:
            chunk = self._sock.recv(8192)
            if not chunk:
                raise EOFError("Fish WS kapandı")
            self._rx_buf.extend(chunk)
        out = bytes(self._rx_buf[:n])
        del self._rx_buf[:n]
        return out

    def recv_frame(self) -> tuple[int, bytes]:
        while True:
            b0, b1 = self._read_exact(2)
            op = b0 & 0x0F
            masked = bool(b1 & 0x80)
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read_exact(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read_exact(8))[0]
            mk = self._read_exact(4) if masked else b""
            data = self._read_exact(n) if n else b""
            if masked:
                data = bytes(b ^ mk[i & 3] for i, b in enumerate(data))
            if op == 0x9:  # Ping -> otomatik Pong
                try:
                    self._send_frame(0xA, data)
                except Exception:
                    pass
                continue
            return op, data

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        try:
            self._sock.close()
        except Exception:
            pass


class _WarmStdlibFishPool:
    """Saf stdlib Fish Audio WebSocket bağlantısını önceden ısıtır (0ms WS connect)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ws: _StdlibFishWs | None = None
        self._created_at = 0.0
        self._key = ""
        self._model = ""
        self._warming = False

    def _is_usable(self, fish_key: str, model: str) -> bool:
        if self._ws is None or self._ws.closed:
            return False
        if self._key != fish_key or self._model != model:
            return False
        if (time.monotonic() - self._created_at) > 18.0:
            return False
        return self._ws.is_alive()

    def warm(self, fish_key: str, model: str) -> None:
        if not fish_key:
            return
        with self._lock:
            if self._warming or self._is_usable(fish_key, model):
                return
            self._warming = True
            old = self._ws
            self._ws = None
        if old is not None:
            old.close()
        new_ws: _StdlibFishWs | None = None
        try:
            new_ws = _StdlibFishWs(fish_key, model, timeout=12.0)
        except Exception:
            new_ws = None
        with self._lock:
            if new_ws is not None and self._ws is None:
                self._ws = new_ws
                self._created_at = time.monotonic()
                self._key = fish_key
                self._model = model
                new_ws = None
            self._warming = False
        if new_ws is not None:
            new_ws.close()

    def checkout(self, fish_key: str, model: str) -> _StdlibFishWs:
        ws: _StdlibFishWs | None = None
        old: _StdlibFishWs | None = None
        with self._lock:
            if self._is_usable(fish_key, model):
                ws = self._ws
                self._ws = None
            elif self._ws is not None:
                old = self._ws
                self._ws = None
        if old is not None:
            old.close()
        if ws is None:
            ws = _StdlibFishWs(fish_key, model, timeout=12.0)
        threading.Thread(target=self.warm, args=(fish_key, model), daemon=True).start()
        return ws


_STDLIB_FISH_WS_POOL = _WarmStdlibFishPool()


def schedule_fish_warm() -> None:
    env = refresh_env()
    fish_key = env.get("FISH_API_KEY", "").strip()
    model = env.get("FISH_MODEL_ID", "s2.1-pro-free").strip()
    if fish_key:
        threading.Thread(target=_STDLIB_FISH_WS_POOL.warm, args=(fish_key, model), daemon=True).start()


def start_connection_warmer() -> None:
    """Arka planda Anthropic ve Fish Audio TLS/WS bağlantılarını sürekli sıcak tutar."""

    def _loop() -> None:
        while True:
            try:
                env = refresh_env()
                if env.get("ANTHROPIC_API_KEY", "").strip():
                    _CLAUDE_POOL.warm()
                fk = env.get("FISH_API_KEY", "").strip()
                fm = env.get("FISH_MODEL_ID", "s2.1-pro-free").strip()
                if fk:
                    _FISH_HTTP_POOL.warm()
                    _STDLIB_FISH_WS_POOL.warm(fk, fm)
            except Exception:
                pass
            time.sleep(16.0)

    threading.Thread(target=_loop, daemon=True, name="conn-warmer").start()


def _delete_old_fish_model(old_vid: str, fish_key: str) -> None:
    if not old_vid or not fish_key:
        return
    try:
        req = urllib.request.Request(
            f"https://api.fish.audio/model/{old_vid}",
            method="DELETE",
            headers={"Authorization": f"Bearer {fish_key}", "User-Agent": "Mozilla/5.0"},
        )
        with urllib.request.urlopen(req, timeout=8):
            pass
    except Exception:
        pass


def _prewarm_local_xtts_phrases(vid: str, speed: float = 1.2) -> None:
    """RTX 4070 XTTS-v2 ile sık/acil kalıpların klon sesini arka planda RAM'e alır (0ms)."""
    if gpu_engine is None or not gpu_engine.has_local_voice(vid):
        return
    for phrase in [
        "Emergency help is needed.",
        "Hello, how are you?",
        "Thank you very much.",
        "Please wait a moment.",
    ]:
        if ACTIVE_VOICE_ID != vid:
            return
        if _audio_cache_get(vid, phrase, speed) is not None:
            continue
        buf = bytearray()
        try:
            gpu_engine.stream_tts_local_pcm(phrase, "en-US", vid, speed, buf.extend)
            if buf:
                _audio_cache_put(vid, phrase, speed, bytes(buf))
        except Exception:
            break


def _prewarm_quick_phrases_pcm(vid: str, fish_key: str, model: str, speed: float = 1.2) -> None:
    """Ses klonlandığında sık/acil kalıpların klonlanmış 24kHz PCM sesini arka planda RAM'e alır (0ms)."""
    if not vid or not fish_key:
        return
    sample_phrases = [
        "Emergency help is needed.",
        "Hello, how are you?",
        "Thank you very much.",
        "Please wait a moment.",
        "I understand.",
        "Sorry, could you repeat that?",
    ]
    for phrase in sample_phrases:
        if ACTIVE_VOICE_ID != vid:
            return
        if _audio_cache_get(vid, phrase, speed) is not None:
            continue
        buf = bytearray()
        try:
            _stream_fish_pcm(phrase, vid, fish_key, model, speed, buf.extend)
            if buf:
                _audio_cache_put(vid, phrase, speed, bytes(buf))
        except Exception:
            break


def _stream_claude_sse(system_prompt: str, user_msg: str, api_key: str, model: str, url: str):
    """Claude Haiku streaming SSE üzerinden token delta'ları üretir (global keep-alive + prompt cache)."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "api.anthropic.com"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/v1/messages"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    payload = json.dumps(
        {
            "model": model,
            "max_tokens": 160,
            "stream": True,
            "system": [
                {
                    "type": "text",
                    "text": system_prompt,
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": user_msg}],
        }
    ).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "Connection": "keep-alive",
    }
    use_pool = host == "api.anthropic.com" and port == 443 and parsed.scheme == "https"
    conn = None
    resp = None
    for attempt in range(2):
        if use_pool:
            conn = _CLAUDE_POOL.checkout(timeout=20.0)
        else:
            conn = (
                http.client.HTTPSConnection(host, port, timeout=20)
                if parsed.scheme == "https"
                else http.client.HTTPConnection(host, port, timeout=20)
            )
        try:
            conn.request("POST", path, body=payload, headers=headers)
            resp = conn.getresponse()
            break
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            conn = None
            if attempt == 1:
                raise
    assert conn is not None and resp is not None
    try:
        if resp.status >= 400:
            err = resp.read().decode("utf-8", "replace")
            raise RuntimeError(f"Claude API ({resp.status}): {err}")
        for raw_line in resp:
            line = raw_line.decode("utf-8", "replace").strip()
            if not line.startswith("data: "):
                continue
            data_str = line[6:]
            if data_str == "[DONE]":
                break
            try:
                ev = json.loads(data_str)
            except Exception:
                continue
            if ev.get("type") == "content_block_delta":
                delta = (ev.get("delta") or {}).get("text", "")
                if delta:
                    yield delta
            elif ev.get("type") == "message_stop":
                break
        if not resp.isclosed():
            resp.read()
        if use_pool:
            _CLAUDE_POOL.checkin(conn)
            conn = None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _call_claude_keepalive(url: str, payload: bytes, api_key: str) -> dict:
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or "api.anthropic.com"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    path = parsed.path or "/v1/messages"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    headers = {
        "Content-Type": "application/json",
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "Connection": "keep-alive",
    }
    use_pool = host == "api.anthropic.com" and port == 443 and parsed.scheme == "https"
    for attempt in range(2):
        conn = (
            _CLAUDE_POOL.checkout(timeout=20.0)
            if use_pool
            else (
                http.client.HTTPSConnection(host, port, timeout=20)
                if parsed.scheme == "https"
                else http.client.HTTPConnection(host, port, timeout=20)
            )
        )
        try:
            conn.request("POST", path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status >= 400:
                if use_pool:
                    _CLAUDE_POOL.checkin(conn)
                raise urllib.error.HTTPError(
                    url, resp.status, resp.reason, resp.headers, None  # type: ignore[arg-type]
                )
            if use_pool:
                _CLAUDE_POOL.checkin(conn)
            else:
                conn.close()
            return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError:
            raise
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            if attempt == 1:
                raise
    raise RuntimeError("Claude bağlantısı kurulamadı")


def _mp_pack(v: object) -> bytes:
    if v is None:
        return b"\xc0"
    if isinstance(v, bool):
        return b"\xc3" if v else b"\xc2"
    if isinstance(v, int):
        if 0 <= v <= 127:
            return bytes([v])
        if 0 <= v <= 0xFFFF:
            return b"\xcd" + struct.pack(">H", v)
        return b"\xd2" + struct.pack(">i", v)
    if isinstance(v, float):
        return b"\xcb" + struct.pack(">d", v)
    if isinstance(v, str):
        b = v.encode("utf-8")
        n = len(b)
        if n <= 31:
            return bytes([0xA0 | n]) + b
        if n <= 255:
            return b"\xd9" + bytes([n]) + b
        return b"\xda" + struct.pack(">H", n) + b
    if isinstance(v, dict):
        n = len(v)
        h = bytes([0x80 | n]) if n <= 15 else b"\xde" + struct.pack(">H", n)
        return h + b"".join(_mp_pack(k) + _mp_pack(val) for k, val in v.items())
    raise TypeError(f"Unsupported msgpack type: {type(v)}")


def _mp_unpack(buf: bytes, off: int = 0) -> tuple[object, int]:
    b = buf[off]
    off += 1
    if b <= 0x7F:
        return b, off
    if 0x80 <= b <= 0x8F:
        n = b & 0x0F
        d = {}
        for _ in range(n):
            k, off = _mp_unpack(buf, off)
            val, off = _mp_unpack(buf, off)
            d[k] = val
        return d, off
    if 0x90 <= b <= 0x9F:
        n = b & 0x0F
        arr = []
        for _ in range(n):
            val, off = _mp_unpack(buf, off)
            arr.append(val)
        return arr, off
    if 0xA0 <= b <= 0xBF:
        n = b & 0x1F
        return buf[off : off + n].decode("utf-8", "replace"), off + n
    if b == 0xC0:
        return None, off
    if b == 0xC2:
        return False, off
    if b == 0xC3:
        return True, off
    if b == 0xC4:
        n = buf[off]
        return buf[off + 1 : off + 1 + n], off + 1 + n
    if b == 0xC5:
        n = struct.unpack(">H", buf[off : off + 2])[0]
        return buf[off + 2 : off + 2 + n], off + 2 + n
    if b == 0xC6:
        n = struct.unpack(">I", buf[off : off + 4])[0]
        return buf[off + 4 : off + 4 + n], off + 4 + n
    if b == 0xCA:
        return struct.unpack(">f", buf[off : off + 4])[0], off + 4
    if b == 0xCB:
        return struct.unpack(">d", buf[off : off + 8])[0], off + 8
    if b == 0xCC:
        return buf[off], off + 1
    if b == 0xCD:
        return struct.unpack(">H", buf[off : off + 2])[0], off + 2
    if b == 0xCE:
        return struct.unpack(">I", buf[off : off + 4])[0], off + 4
    if b == 0xD9:
        n = buf[off]
        return buf[off + 1 : off + 1 + n].decode("utf-8", "replace"), off + 1 + n
    if b == 0xDA:
        n = struct.unpack(">H", buf[off : off + 2])[0]
        return buf[off + 2 : off + 2 + n].decode("utf-8", "replace"), off + 2 + n
    if b == 0xDE:
        n = struct.unpack(">H", buf[off : off + 2])[0]
        off += 2
        d = {}
        for _ in range(n):
            k, off = _mp_unpack(buf, off)
            val, off = _mp_unpack(buf, off)
            d[k] = val
        return d, off
    raise ValueError(f"Unsupported msgpack byte: {hex(b)}")


def _stream_fish_ws_pcm(
    text: str, vid: str, fish_key: str, model: str, speed: float, write_chunk
) -> None:
    """Sıcak stdlib WebSocket havuzundan 24kHz 16-bit PCM akışı."""
    _stream_fish_stdlib_ws_pcm(text, vid, fish_key, model, speed, write_chunk)


def _stream_fish_stdlib_ws_pcm(
    text: str, vid: str, fish_key: str, model: str, speed: float, write_chunk
) -> None:
    """Saf Python stdlib sıcak WebSocket havuzundan 24kHz 16-bit PCM akışı."""
    ws = _STDLIB_FISH_WS_POOL.checkout(fish_key, model)
    try:
        ws.send_binary(
            _mp_pack(
                {
                    "event": "start",
                    "request": {
                        "text": "",
                        "format": "pcm",
                        "sample_rate": 24000,
                        "latency": "balanced",
                        "chunk_length": 100,
                        "reference_id": vid,
                        "prosody": {"speed": float(speed), "volume": 0},
                    },
                }
            )
        )
        ws.send_binary(_mp_pack({"event": "text", "text": text + " "}))
        ws.send_binary(_mp_pack({"event": "flush"}))
        ws.send_binary(_mp_pack({"event": "stop"}))
        while True:
            op, data = ws.recv_frame()
            if op == 0x8:
                break
            if op == 0x2 and data:
                msg, _ = _mp_unpack(data)
                if isinstance(msg, dict):
                    ev = msg.get("event")
                    if ev == "audio":
                        audio = msg.get("audio")
                        if isinstance(audio, (bytes, bytearray)) and audio:
                            write_chunk(bytes(audio))
                    elif ev == "finish":
                        break
    finally:
        ws.close()


def _stream_fish_http_pcm(
    text: str, vid: str, fish_key: str, model: str, speed: float, write_chunk
) -> None:
    """Global keep-alive HTTP havuzu üzerinden 24kHz 16-bit PCM Fish Audio akışı."""
    payload = json.dumps(
        {
            "text": text,
            "reference_id": vid,
            "format": "pcm",
            "sample_rate": 24000,
            "chunk_length": 100,
            "latency": "balanced",
            "prosody": {"speed": float(speed), "volume": 0},
        }
    ).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {fish_key}",
        "Content-Type": "application/json",
        "model": model,
        "User-Agent": "Mozilla/5.0",
        "Connection": "keep-alive",
    }
    conn = None
    resp = None
    for attempt in range(2):
        conn = _FISH_HTTP_POOL.checkout(timeout=20.0)
        try:
            conn.request("POST", "/v1/tts", body=payload, headers=headers)
            resp = conn.getresponse()
            break
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            conn = None
            if attempt == 1:
                raise
    assert conn is not None and resp is not None
    try:
        if resp.status >= 400:
            err_txt = resp.read().decode("utf-8", "replace")
            _FISH_HTTP_POOL.checkin(conn)
            conn = None
            raise RuntimeError(f"Fish Audio HTTP ({resp.status}): {err_txt}")

        leftover = b""
        while True:
            chunk = resp.read(4096)
            if not chunk:
                break
            buf = leftover + chunk
            even = len(buf) - (len(buf) % 2)
            leftover = buf[even:]
            if even > 0:
                write_chunk(buf[:even])
        _FISH_HTTP_POOL.checkin(conn)
        conn = None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _stream_fish_pcm(
    text: str, vid: str, fish_key: str, model: str, speed: float, write_chunk
) -> None:
    """Önce sıcak stdlib WebSocket dener, başarısız olursa keep-alive HTTP 24kHz PCM'e düşer."""
    emitted = False

    def _wrapped(ch: bytes) -> None:
        nonlocal emitted
        if ch:
            emitted = True
            write_chunk(ch)

    try:
        _stream_fish_stdlib_ws_pcm(text, vid, fish_key, model, speed, _wrapped)
        if emitted:
            return
    except Exception:
        if emitted:
            return
    _stream_fish_http_pcm(text, vid, fish_key, model, speed, _wrapped)


def _pipe_claude_to_fish_pcm(
    system_prompt: str,
    user_msg: str,
    api_key: str,
    claude_model: str,
    claude_url: str,
    vid: str,
    fish_key: str,
    fish_model: str,
    speed: float,
    is_repair: bool,
    emit_json,
    emit_pcm,
) -> dict:
    """Claude Haiku token akışını saf stdlib sıcak Fish Audio WebSocket'ine canlı borular (Token Piping)."""
    t0 = time.perf_counter()
    use_fish_ws = bool(vid and fish_key and ACTIVE_VOICE_PROVIDER != "cartesia")

    token_q: queue.Queue[str | None] = queue.Queue()
    claude_err: list[Exception] = []
    ttft_ms: list[int] = []
    full_tokens: list[str] = []

    def _claude_worker() -> None:
        try:
            for delta in _stream_claude_sse(system_prompt, user_msg, api_key, claude_model, claude_url):
                if not ttft_ms:
                    ttft_ms.append(int((time.perf_counter() - t0) * 1000))
                full_tokens.append(delta)
                token_q.put(delta)
        except Exception as exc:
            claude_err.append(exc)
        finally:
            token_q.put(None)

    threading.Thread(target=_claude_worker, daemon=True).start()

    ws: _StdlibFishWs | None = None
    if use_fish_ws:
        try:
            ws = _STDLIB_FISH_WS_POOL.checkout(fish_key, fish_model)
            if not is_repair:
                ws.send_binary(
                    _mp_pack(
                        {
                            "event": "start",
                            "request": {
                                "text": "",
                                "format": "pcm",
                                "sample_rate": 24000,
                                "latency": "balanced",
                                "chunk_length": 100,
                                "reference_id": vid,
                                "prosody": {"speed": float(speed), "volume": 0},
                            },
                        }
                    )
                )
        except Exception:
            if ws is not None:
                ws.close()
            ws = None

    pcm_buf = bytearray()
    first_audio_ms: list[int] = []
    repair_ok = False
    ws_started = bool(ws is not None and not is_repair)

    def _ws_reader_worker() -> None:
        if ws is None:
            return
        try:
            while not ws.closed:
                op, data = ws.recv_frame()
                if op == 0x8:
                    break
                if op == 0x2 and data:
                    msg, _ = _mp_unpack(data)
                    if isinstance(msg, dict):
                        ev = msg.get("event")
                        if ev == "audio":
                            audio = msg.get("audio")
                            if isinstance(audio, (bytes, bytearray)) and audio:
                                if not first_audio_ms:
                                    first_audio_ms.append(int((time.perf_counter() - t0) * 1000))
                                b = bytes(audio)
                                pcm_buf.extend(b)
                                emit_pcm(b)
                        elif ev == "finish":
                            break
        except Exception:
            pass

    reader_thread: threading.Thread | None = None
    if ws_started:
        reader_thread = threading.Thread(target=_ws_reader_worker, daemon=True)
        reader_thread.start()

    pending_text = ""
    sent_words = 0
    early_flushed = False
    repair_prefix = ""
    repair_decided = not is_repair

    def _start_ws_late() -> None:
        nonlocal ws_started, reader_thread
        if ws is not None and not ws_started:
            ws.send_binary(
                _mp_pack(
                    {
                        "event": "start",
                        "request": {
                            "text": "",
                            "format": "pcm",
                            "sample_rate": 24000,
                            "latency": "balanced",
                            "chunk_length": 100,
                            "reference_id": vid,
                            "prosody": {"speed": float(speed), "volume": 0},
                        },
                    }
                )
            )
            ws_started = True
            reader_thread = threading.Thread(target=_ws_reader_worker, daemon=True)
            reader_thread.start()

    try:
        while True:
            delta = token_q.get()
            if delta is None:
                break
            if not repair_decided:
                repair_prefix += delta
                stripped = repair_prefix.lstrip()
                if stripped.startswith("[OK]"):
                    repair_ok = True
                    repair_decided = True
                    break
                if len(stripped) < 4 and "[OK]".startswith(stripped):
                    continue
                repair_decided = True
                delta = stripped
                try:
                    _start_ws_late()
                except Exception:
                    pass

            if repair_ok:
                continue
            emit_json({"type": "delta", "text": delta, "repaired": is_repair})
            if ws is not None and ws_started:
                pending_text += delta
                if any(ch in pending_text for ch in (" ", ",", ".", "!", "?", ";", ":")):
                    try:
                        ws.send_binary(_mp_pack({"event": "text", "text": pending_text}))
                        sent_words += len(pending_text.split())
                        pending_text = ""
                        if not early_flushed and sent_words >= 2:
                            ws.send_binary(_mp_pack({"event": "flush"}))
                            early_flushed = True
                    except Exception:
                        pass

        if not repair_decided and repair_prefix.strip():
            stripped = repair_prefix.strip()
            if stripped == "[OK]":
                repair_ok = True
            else:
                emit_json({"type": "delta", "text": stripped, "repaired": is_repair})
                try:
                    _start_ws_late()
                except Exception:
                    pass
                pending_text += stripped

        if claude_err:
            raise claude_err[0]

        final_text = "".join(full_tokens).strip()
        if final_text == "[OK]":
            repair_ok = True

        if ws is not None and ws_started and not repair_ok:
            try:
                if pending_text.strip():
                    tail = pending_text.strip()
                    if not re.search(r"[.!?]$", tail):
                        tail += "."
                    ws.send_binary(_mp_pack({"event": "text", "text": tail + " "}))
                elif final_text and not re.search(r"[.!?]$", final_text):
                    ws.send_binary(_mp_pack({"event": "text", "text": ". "}))
                ws.send_binary(_mp_pack({"event": "flush"}))
                ws.send_binary(_mp_pack({"event": "stop"}))
            except Exception:
                pass
            if reader_thread is not None:
                reader_thread.join(timeout=8.0)
    finally:
        if ws is not None:
            ws.close()

    final_text = "" if repair_ok else "".join(full_tokens).strip()
    if use_fish_ws and not pcm_buf and final_text and not repair_ok:
        tts_txt = final_text if re.search(r"[.!?]$", final_text) else (final_text + ".")

        def _http_chunk_cb(ch: bytes) -> None:
            if not first_audio_ms:
                first_audio_ms.append(int((time.perf_counter() - t0) * 1000))
            pcm_buf.extend(ch)
            emit_pcm(ch)

        try:
            _stream_fish_http_pcm(tts_txt, vid, fish_key, fish_model, speed, _http_chunk_cb)
        except Exception:
            pass

    if final_text and pcm_buf and not is_repair:
        _audio_cache_put(vid, final_text, speed, bytes(pcm_buf))

    return {
        "translatedText": final_text,
        "okNoRepair": repair_ok,
        "repaired": bool(is_repair and not repair_ok and final_text),
        "claudeTtftMs": ttft_ms[0] if ttft_ms else int((time.perf_counter() - t0) * 1000),
        "firstAudioMs": first_audio_ms[0] if first_audio_ms else None,
        "totalMs": int((time.perf_counter() - t0) * 1000),
        "hasPcm": bool(pcm_buf),
    }


def _open_fish_tts_response(
    text: str, vid: str, fish_key: str, model: str, speed: float = 1.2
) -> http.client.HTTPResponse:
    payload = json.dumps(
        {
            "text": text,
            "reference_id": vid,
            "format": "mp3",
            "mp3_bitrate": 64,
            "chunk_length": 120,
            "latency": "balanced",
            "prosody": {"speed": float(speed), "volume": 0},
        }
    ).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {fish_key}",
        "Content-Type": "application/json",
        "model": model,
        "User-Agent": "Mozilla/5.0",
        "Connection": "keep-alive",
    }
    for attempt in range(2):
        conn = _FISH_HTTP_POOL.checkout(timeout=20.0)
        try:
            conn.request("POST", "/v1/tts", body=payload, headers=headers)
            return conn.getresponse()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            if attempt == 1:
                raise
    raise RuntimeError("Fish Audio bağlantısı kurulamadı")


def parse_multipart_clip(raw_body: bytes, content_type: str) -> tuple[bytes, str, str, str, str]:
    """Stdlib multipart/form-data ayrıştırıcı (clip dosyası + name + provider alanı)."""
    header_block = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = email.parser.BytesParser(policy=email.policy.default).parsebytes(header_block + raw_body)
    clip_bytes = b""
    clip_filename = "sample.webm"
    clip_ctype = "audio/webm"
    name = "Grup9-User"
    provider = ""
    if msg.is_multipart():
        for part in msg.iter_parts():
            field_name = part.get_param("name", header="content-disposition")
            if field_name == "clip":
                clip_bytes = part.get_payload(decode=True) or b""
                clip_filename = part.get_filename() or "sample.webm"
                clip_ctype = part.get_content_type() or "audio/webm"
            elif field_name == "name":
                payload = part.get_payload(decode=True) or b""
                decoded = payload.decode("utf-8", errors="ignore").strip()
                if decoded:
                    name = decoded
            elif field_name == "provider":
                payload = part.get_payload(decode=True) or b""
                provider = payload.decode("utf-8", errors="ignore").strip().lower()
    return clip_bytes, clip_filename, clip_ctype, name, provider


def build_multipart_body(
    fields: dict[str, str], files: list[tuple[str, str, bytes, str]]
) -> tuple[bytes, str]:
    """Stdlib multipart/form-data oluşturucu."""
    boundary = f"----Grup9Boundary{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    for field_name, filename, data, ctype in files:
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
            + data
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"

# Mevcut ServerPhraseCache modülünü doğrudan yükle
_spec = importlib.util.spec_from_file_location(
    "phrase_cache", ROOT / "fastapi_module" / "phrase_cache.py"
)
assert _spec and _spec.loader
_pc_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pc_mod)
phrase_cache = _pc_mod.phrase_cache

LANG_NAMES = {
    "tr-TR": "Turkish",
    "en-US": "English",
    "de-DE": "German",
    "fr-FR": "French",
    "es-ES": "Spanish",
    "ar-SA": "Arabic",
}


def call_claude(text: str, source_lang: str, target_lang: str, context: str = "") -> dict:
    env = refresh_env()
    api_key = env.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("ANTHROPIC_API_KEY .env dosyasında eksik.")

    model = env.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip()
    url = env.get("ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages").strip()
    src = LANG_NAMES.get(source_lang, source_lang)
    tgt = LANG_NAMES.get(target_lang, target_lang)

    user_msg = (
        f"Prior context (already translated, do NOT repeat): {context.strip()}\n"
        f"Translate ONLY this new segment from {src} to {tgt}:\n{text}"
        if context.strip()
        else f"Translate from {src} to {tgt}:\n{text}"
    )

    payload = json.dumps(
        {
            "model": model,
            "max_tokens": 256,
            "system": [
                {
                    "type": "text",
                    "text": (
                        "Literal real-time voice translator. Translate ONLY what was spoken into natural target language (SOV/SVO). "
                        "NEVER invent, extrapolate, complete, or answer questions. Output ONLY the translation."
                    ),
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            "messages": [{"role": "user", "content": user_msg}],
        }
    ).encode("utf-8")

    t0 = time.perf_counter()
    body = _call_claude_keepalive(url, payload, api_key)

    blocks = body.get("content", [])
    translated = " ".join(
        b.get("text", "") for b in blocks if b.get("type") == "text" and b.get("text")
    ).strip()
    return {
        "originalText": text,
        "translatedText": translated,
        "model": model,
        "latencyMs": int((time.perf_counter() - t0) * 1000),
    }


def call_sixg(text: str, target_phone: str = "") -> tuple[dict | None, str | None]:
    base = ENV.get("SIXG_API_URL", "https://grup9.solveline.com.tr").rstrip("/")
    url = f"{base}/api/6g/transmit"
    payload = json.dumps(
        {
            "source": "voice_translation",
            "text": text,
            "raw_media_kb": 1200,
            "target_phone": target_phone.strip(),
        }
    ).encode("utf-8")
    t0 = time.perf_counter()
    req = urllib.request.Request(
        url, data=payload, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return {
                "ok": 200 <= resp.status < 300,
                "status": resp.status,
                "latencyMs": int((time.perf_counter() - t0) * 1000),
                "data": raw,
            }, None
    except Exception as exc:
        return None, f"6G servisine ulaşılamadı ({exc})"


def _sync_local_voice() -> None:
    global ACTIVE_VOICE_ID, ACTIVE_VOICE_PROVIDER
    if gpu_engine is not None and gpu_engine.has_local_voice(""):
        if not ACTIVE_VOICE_ID or ACTIVE_VOICE_ID.startswith("rtx4070-"):
            ACTIVE_VOICE_ID = gpu_engine.active_voice_id
            ACTIVE_VOICE_PROVIDER = "rtx4070-xtts"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_json(self, code: int, data: object) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        if self.path == "/" or self.path.startswith("/index.html"):
            html = HTML_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path.startswith("/api/config/webrtc"):
            env = refresh_env()
            _sync_local_voice()
            has_gpu = bool(gpu_engine and gpu_engine.available)
            has_fish = bool(env.get("FISH_API_KEY", "").strip())
            has_cartesia = bool(env.get("CARTESIA_API_KEY", "").strip())
            gpu_st = gpu_engine.status() if gpu_engine is not None else {}
            provider = (
                "rtx4070-xtts"
                if has_gpu
                else ("fish" if has_fish else ("cartesia" if has_cartesia else None))
            )
            self._send_json(
                200,
                {
                    "wssUrl": env.get("SIP_WSS_URL", "wss://cls.ncvav.com:4443/ws"),
                    "sipDomain": env.get("SIP_DOMAIN", "cls.ncvav.com"),
                    "sixGWsUrl": env.get("SIXG_WS_URL", "wss://grup9.solveline.com.tr/ws/6g/stream"),
                    "sixGApiUrl": env.get("SIXG_API_URL", "https://grup9.solveline.com.tr"),
                    "apiConfigured": bool(env.get("NCVAV_TOKEN")),
                    "claudeConfigured": bool(env.get("ANTHROPIC_API_KEY")),
                    "voiceCloningAvailable": bool(has_gpu or has_fish or has_cartesia),
                    "voiceCloningProvider": provider,
                    "activeClonedVoiceId": ACTIVE_VOICE_ID or None,
                    **gpu_st,
                },
            )
            return

        if self.path.startswith("/api/health"):
            env = refresh_env()
            _sync_local_voice()
            has_gpu = bool(gpu_engine and gpu_engine.available)
            has_fish = bool(env.get("FISH_API_KEY", "").strip())
            has_cartesia = bool(env.get("CARTESIA_API_KEY", "").strip())
            gpu_st = gpu_engine.status() if gpu_engine is not None else {}
            provider = (
                "rtx4070-xtts"
                if has_gpu
                else ("fish" if has_fish else ("cartesia" if has_cartesia else None))
            )
            self._send_json(
                200,
                {
                    "ok": True,
                    "mode": "rtx4070-local" if has_gpu else "local-preview",
                    "apiConfigured": bool(env.get("NCVAV_TOKEN")),
                    "claudeConfigured": bool(env.get("ANTHROPIC_API_KEY")),
                    "voiceCloningAvailable": bool(has_gpu or has_fish or has_cartesia),
                    "voiceCloningProvider": provider,
                    "cacheHits": phrase_cache.cache_hits,
                    "claudeHits": phrase_cache.claude_hits,
                    **gpu_st,
                },
            )
            return

        if self.path.startswith("/api/phrases"):
            self._send_json(200, {"ok": True, "phrases": phrase_cache.list_quick_phrases()})
            return

        if self.path.startswith("/api/speech/tts?"):
            env = refresh_env()
            fish_key = env.get("FISH_API_KEY", "").strip()
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            text = (qs.get("text", [""])[0] or "").strip()
            vid = (qs.get("voiceId", [""])[0] or ACTIVE_VOICE_ID or "").strip()
            if not fish_key or not vid or not text:
                self._send_json(400, {"ok": False, "error": "Eksik TTS parametresi."})
                return
            try:
                resp = _open_fish_tts_response(
                    text, vid, fish_key, env.get("FISH_MODEL_ID", "s2.1-pro-free")
                )
                if resp.status >= 400:
                    err_txt = resp.read().decode("utf-8", "replace")
                    self._send_json(resp.status, {"ok": False, "error": err_txt})
                    return
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while True:
                    chunk = resp.read(2048)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except BrokenPipeError:
                pass
            except Exception as exc:
                try:
                    self._send_json(502, {"ok": False, "error": str(exc)})
                except Exception:
                    pass
            return

        self._send_json(404, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        global ACTIVE_VOICE_ID, ACTIVE_VOICE_PROVIDER, _LAST_TEMP_FISH_VOICE_ID
        if self.path.startswith("/api/speech/stt-pcm"):
            if gpu_engine is None or not gpu_engine.available:
                self._send_json(503, {"ok": False, "error": "Yerel RTX 4070 STT hazır değil."})
                return
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            lang = (qs.get("lang", ["tr-TR"])[0] or "tr-TR").strip()
            prompt = (qs.get("prompt", [""])[0] or "").strip()
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw_pcm = self.rfile.read(length) if length > 0 else b""
            if not raw_pcm:
                self._send_json(200, {"ok": True, "text": "", "latencyMs": 0})
                return
            try:
                res = gpu_engine.transcribe_pcm16(raw_pcm, lang, prompt=prompt)
                self._send_json(200, {"ok": True, **res})
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)})
            return

        if self.path == "/api/speech/stt":
            if gpu_engine is None or not gpu_engine.available:
                self._send_json(503, {"ok": False, "error": "Yerel GPU STT hazır değil."})
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b""
            ctype = self.headers.get("Content-Type", "multipart/form-data")
            clip_bytes, clip_filename, _, lang, _ = parse_multipart_clip(raw_body, ctype)
            if not clip_bytes:
                self._send_json(400, {"ok": False, "error": "Ses verisi boş."})
                return
            try:
                res = gpu_engine.transcribe_local(clip_bytes, clip_filename, lang or "tr-TR")
                self._send_json(200, {"ok": True, **res})
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)})
            return

        if self.path == "/api/speech/clone":
            env = refresh_env()
            has_gpu = bool(gpu_engine and gpu_engine.available)
            fish_key = env.get("FISH_API_KEY", "").strip()
            cartesia_key = env.get("CARTESIA_API_KEY", "").strip()
            if not has_gpu and not fish_key and not cartesia_key:
                self._send_json(
                    503,
                    {"ok": False, "error": "Ses klonlama için RTX 4070 CUDA veya FISH_API_KEY / CARTESIA_API_KEY gerekir."},
                )
                return

            length = int(self.headers.get("Content-Length", "0") or 0)
            raw_body = self.rfile.read(length) if length > 0 else b""
            ctype = self.headers.get("Content-Type", "multipart/form-data")

            clip_bytes, clip_filename, clip_ctype, name, req_provider = parse_multipart_clip(raw_body, ctype)
            use_local_gpu = has_gpu and req_provider != "fish"

            if use_local_gpu:
                if not clip_bytes:
                    self._send_json(400, {"ok": False, "error": "Klonlama için ses örneği boş."})
                    return
                try:
                    res = gpu_engine.clone_voice_local(clip_bytes, clip_filename)
                    vid = res["voiceId"]
                    ACTIVE_VOICE_ID = vid
                    ACTIVE_VOICE_PROVIDER = "rtx4070-xtts"
                    _save_persisted_voice(vid, ACTIVE_VOICE_PROVIDER)
                    self._send_json(200, {"ok": True, **res})
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": f"RTX 4070 klonlama hatası: {exc}"})
                return

            if fish_key:
                if not clip_bytes:
                    self._send_json(400, {"ok": False, "error": "Klonlama için ses örneği boş."})
                    return
                mp_body, mp_ctype = build_multipart_body(
                    {
                        "type": "tts",
                        "title": name,
                        "visibility": "private",
                        "train_mode": "fast",
                    },
                    [("voices", clip_filename, clip_bytes, clip_ctype)],
                )
                req = urllib.request.Request(
                    "https://api.fish.audio/model",
                    data=mp_body,
                    method="POST",
                    headers={
                        "Authorization": f"Bearer {fish_key}",
                        "Content-Type": mp_ctype,
                        "User-Agent": "Mozilla/5.0",
                    },
                )
                try:
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    vid = str(data.get("_id") or data.get("id") or "").strip()
                    if not vid:
                        self._send_json(502, {"ok": False, "error": f"Fish Audio _id dönmedi: {data}"})
                        return
                    prev_temp = _LAST_TEMP_FISH_VOICE_ID
                    _LAST_TEMP_FISH_VOICE_ID = vid
                    ACTIVE_VOICE_ID = vid
                    ACTIVE_VOICE_PROVIDER = "fish"
                    _save_persisted_voice(vid, ACTIVE_VOICE_PROVIDER)
                    fish_model = env.get("FISH_MODEL_ID", "s2.1-pro-free")
                    schedule_fish_warm()
                    if prev_temp and prev_temp != vid:
                        threading.Thread(
                            target=_delete_old_fish_model, args=(prev_temp, fish_key), daemon=True
                        ).start()
                    threading.Thread(
                        target=_prewarm_quick_phrases_pcm,
                        args=(vid, fish_key, fish_model, 1.2),
                        daemon=True,
                    ).start()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "voiceId": vid,
                            "provider": "fish",
                            "model": fish_model,
                        },
                    )
                except urllib.error.HTTPError as err:
                    self._send_json(err.code, {"ok": False, "error": err.read().decode("utf-8", "replace")})
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": str(exc)})
                return

            req = urllib.request.Request(
                "https://api.cartesia.ai/voices/clone/clip",
                data=raw_body,
                method="POST",
                headers={
                    "X-API-Key": cartesia_key,
                    "Cartesia-Version": env.get("CARTESIA_API_VERSION", "2026-08-14"),
                    "Content-Type": ctype,
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                vid = str(data.get("id") or data.get("voice_id") or "").strip()
                if not vid:
                    self._send_json(502, {"ok": False, "error": f"Cartesia voice_id dönmedi: {data}"})
                    return
                ACTIVE_VOICE_ID = vid
                ACTIVE_VOICE_PROVIDER = "cartesia"
                _save_persisted_voice(vid, ACTIVE_VOICE_PROVIDER)
                self._send_json(200, {"ok": True, "voiceId": vid, "provider": "cartesia"})
            except urllib.error.HTTPError as err:
                self._send_json(err.code, {"ok": False, "error": err.read().decode("utf-8", "replace")})
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)})
            return

        try:
            body = self._read_json()
        except Exception:
            self._send_json(400, {"ok": False, "error": "Geçersiz JSON"})
            return

        if self.path == "/api/stream-translate-speak":
            env = refresh_env()
            _sync_local_voice()
            text = str(body.get("text", "")).strip()
            src = str(body.get("sourceLang", "tr-TR"))
            tgt = str(body.get("targetLang", "en-US"))
            ctx = str(body.get("context", ""))
            source_ctx = str(body.get("sourceContext", "")).strip()[-200:]
            glossary = str(body.get("glossary", "")).strip()[:200]
            raw_alts = body.get("alternatives")
            alternatives: list[str] = []
            if isinstance(raw_alts, list):
                seen_alts: set[str] = set()
                for alt in raw_alts:
                    s_alt = str(alt or "").strip()
                    low_alt = s_alt.lower()
                    if s_alt and low_alt not in seen_alts:
                        seen_alts.add(low_alt)
                        alternatives.append(s_alt)
                        if len(alternatives) >= 4:
                            break
            phone = str(body.get("targetPhone", ""))
            vid = str(body.get("voiceId") or ACTIVE_VOICE_ID or "").strip()
            trans_engine = str(body.get("transEngine", "auto")).strip().lower()
            repair = body.get("repair") if isinstance(body.get("repair"), dict) else None
            try:
                speed = max(0.8, min(1.6, float(body.get("speed", 1.2))))
            except Exception:
                speed = 1.2

            if not text and not repair:
                self._send_json(400, {"ok": False, "error": "Metin boş olamaz"})
                return

            fish_key = env.get("FISH_API_KEY", "").strip()
            fish_model = env.get("FISH_MODEL_ID", "s2.1-pro-free").strip()
            api_key = env.get("ANTHROPIC_API_KEY", "").strip()
            claude_model = env.get("ANTHROPIC_MODEL", "claude-haiku-4-5-20251001").strip()
            claude_url = env.get("ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages").strip()

            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Sample-Rate", "24000")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            write_lock = threading.Lock()
            broken = False

            def _write_frame(ftype: int, payload: bytes) -> None:
                nonlocal broken
                if broken or not payload:
                    return
                with write_lock:
                    try:
                        self.wfile.write(struct.pack(">BI", ftype, len(payload)) + payload)
                        self.wfile.flush()
                    except Exception:
                        broken = True

            def _emit_json(obj: dict) -> None:
                _write_frame(1, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

            def _emit_pcm(pcm: bytes) -> None:
                _write_frame(2, pcm)

            t0 = time.perf_counter()

            def _stream_audio_for_text(spoken_text: str) -> tuple[bool, int | None, bool]:
                """Öncelik: 1) RAM 0ms Audio Cache, 2) RTX 4070 XTTS-v2 (~200ms), 3) Sıcak Fish WS."""
                if not vid or not spoken_text.strip():
                    return False, None, False
                tts_txt = spoken_text.strip()
                if not re.search(r"[.!?]$", tts_txt):
                    tts_txt += "."
                cached_pcm = _audio_cache_get(vid, spoken_text, speed)
                if cached_pcm is not None:
                    fa = max(1, int((time.perf_counter() - t0) * 1000))
                    _emit_pcm(cached_pcm)
                    return True, fa, True

                # 2) RTX 4070 Yerel XTTS-v2 Streaming (~180-250ms TTFA, 0ms internet!)
                if gpu_engine is not None and gpu_engine.has_local_voice(vid):
                    buf = bytearray()
                    fa_holder: list[int] = []

                    def _on_local_ch(ch: bytes) -> None:
                        if not fa_holder:
                            fa_holder.append(int((time.perf_counter() - t0) * 1000))
                        buf.extend(ch)
                        _emit_pcm(ch)

                    try:
                        gpu_engine.stream_tts_local_pcm(tts_txt, tgt, vid, speed, _on_local_ch)
                        if buf:
                            _audio_cache_put(vid, spoken_text, speed, bytes(buf))
                            return True, (fa_holder[0] if fa_holder else int((time.perf_counter() - t0) * 1000)), False
                    except Exception as exc:
                        print(f"[RTX XTTS Hata] {exc}", flush=True)

                # 3) Fish Audio (WebSocket veya stdlib HTTP 24kHz PCM)
                if fish_key and ACTIVE_VOICE_PROVIDER != "cartesia":
                    buf = bytearray()
                    fa_holder2: list[int] = []

                    def _on_fish_ch(ch: bytes) -> None:
                        if not fa_holder2:
                            fa_holder2.append(int((time.perf_counter() - t0) * 1000))
                        buf.extend(ch)
                        _emit_pcm(ch)

                    try:
                        _stream_fish_pcm(tts_txt, vid, fish_key, fish_model, speed, _on_fish_ch)
                        if buf:
                            _audio_cache_put(vid, spoken_text, speed, bytes(buf))
                            return True, (fa_holder2[0] if fa_holder2 else int((time.perf_counter() - t0) * 1000)), False
                    except Exception as exc:
                        print(f"[Fish TTS Hata] {exc}", flush=True)
                return False, None, False

            try:
                # 1) Normal modda once <1ms PhraseCache + 0ms Klon Ses RAM Cache kontrolu
                allow_cache = not repair and len(alternatives) <= 1 and not glossary
                cached_trans = phrase_cache.lookup(text, src, tgt) if allow_cache else None
                if cached_trans is not None:
                    phrase_cache.cache_hits += 1
                    _emit_json({"type": "delta", "text": cached_trans, "repaired": False})
                    has_pcm, first_audio_ms, from_cache = _stream_audio_for_text(cached_trans)
                    threading.Thread(target=call_sixg, args=(cached_trans, phone), daemon=True).start()
                    _emit_json(
                        {
                            "type": "done",
                            "ok": True,
                            "engine": "audio-cache" if from_cache else ("rtx4070" if (gpu_engine and gpu_engine.has_local_voice(vid)) else "cache"),
                            "translatedText": cached_trans,
                            "repaired": False,
                            "okNoRepair": False,
                            "claudeTtftMs": 1,
                            "firstAudioMs": first_audio_ms,
                            "totalMs": max(1, int((time.perf_counter() - t0) * 1000)),
                            "hasPcm": has_pcm,
                        }
                    )
                    return

                # 2) RTX 4070 YEREL GPU HIZLI HATTI (~45ms çeviri + ~280ms XTTS-v2 ilk ses!)
                use_local_tr = (
                    not repair
                    and trans_engine != "claude"
                    and gpu_engine is not None
                    and gpu_engine.can_translate_locally(src, tgt)
                )
                if use_local_tr:
                    local_tr = gpu_engine.translate_local(text, src, tgt)
                    if local_tr and local_tr.get("translatedText"):
                        tr_text = local_tr["translatedText"]
                        tr_ms = local_tr["latencyMs"]
                        phrase_cache.remember(text, tr_text, src, tgt)
                        _emit_json({"type": "delta", "text": tr_text, "repaired": False})
                        has_pcm, first_audio_ms, from_cache = _stream_audio_for_text(tr_text)
                        threading.Thread(target=call_sixg, args=(tr_text, phone), daemon=True).start()
                        _emit_json(
                            {
                                "type": "done",
                                "ok": True,
                                "engine": "audio-cache" if from_cache else "rtx4070",
                                "translatedText": tr_text,
                                "repaired": False,
                                "okNoRepair": False,
                                "claudeTtftMs": tr_ms,
                                "firstAudioMs": first_audio_ms,
                                "totalMs": max(1, int((time.perf_counter() - t0) * 1000)),
                                "hasPcm": has_pcm,
                            }
                        )
                        return

                if not api_key:
                    _emit_json({"type": "error", "error": "ANTHROPIC_API_KEY .env dosyasında eksik."})
                    return

                src_name = LANG_NAMES.get(src, src)
                tgt_name = LANG_NAMES.get(tgt, tgt)

                if repair:
                    prev_orig = str(repair.get("prevOrig", "")).strip()
                    prev_trans = str(repair.get("prevTranslated", "")).strip()
                    full_orig = str(repair.get("fullOrig", text)).strip()
                    repair_cues = {
                        "en-US": "Sorry, I mean",
                        "tr-TR": "Pardon, yani",
                        "de-DE": "Entschuldigung, ich meine",
                        "fr-FR": "Pardon, je veux dire",
                        "es-ES": "Perdón, quiero decir",
                        "ar-SA": "عفواً، أقصد",
                    }
                    cue = repair_cues.get(tgt, "Sorry, I mean")
                    sys_prompt = (
                        "You are a simultaneous voice interpreter doing natural self-repair. "
                        "You already spoke an early translation aloud to the listener based on a partial utterance. "
                        "Now compare it against the speaker's actual completed/revised sentence. "
                        "If the earlier translation ALREADY conveys the accurate meaning (even if worded slightly differently), "
                        "reply with EXACTLY [OK] and nothing else. "
                        "ONLY if there is a contradiction, negation flip (e.g. will vs won't, yes vs no), wrong number/time/subject, "
                        "or substantially changed meaning, reply with a concise natural spoken self-correction in "
                        f"{tgt_name} starting with \"{cue}, ...\" that fixes ONLY the corrected part naturally. "
                        "Return ONLY [OK] or the short spoken self-correction, no quotes or commentary."
                    )
                    user_msg = (
                        f"Earlier partial ({src_name}): {prev_orig}\n"
                        f"Already spoken aloud ({tgt_name}): {prev_trans}\n"
                        f"Actual completed ({src_name}): {full_orig}"
                    )
                else:
                    sys_prompt = (
                        f"Strict simultaneous {src_name}->{tgt_name} voice interpreter. "
                        "Translate ONLY what the speaker said into natural spoken speech. "
                        "NEVER invent words, answer questions, or complete unfinished sentences; return empty for noise. "
                        "Fix obvious ASR phonetic errors (e.g. 'ekliyor' vs 'bekliyor') using N-best alternatives, context, or glossary. "
                        "Output ONLY the translation."
                    )
                    ctx_parts: list[str] = []
                    if glossary:
                        ctx_parts.append(f"Domain/glossary hints: {glossary}")
                    if source_ctx:
                        ctx_parts.append(f"Recent spoken {src_name} context (already translated, do NOT repeat): {source_ctx}")
                    if ctx.strip():
                        ctx_parts.append(f"Prior {tgt_name} translation (do NOT repeat): {ctx.strip()}")
                    if len(alternatives) > 1:
                        alt_lines = "\n".join(f"  {idx + 1}. {alt}" for idx, alt in enumerate(alternatives))
                        ctx_parts.append(
                            f"STT N-best hypotheses (primary first; pick the most coherent one if an ASR phonetic error occurred):\n{alt_lines}"
                        )
                    ctx_header = ("\n".join(ctx_parts) + "\n") if ctx_parts else ""
                    user_msg = (
                        f"{ctx_header}Translate ONLY this new {src_name} segment to {tgt_name}:\n{text}"
                    )

                # Yerel RTX 4070 klon sesi aktifse Claude çevirisini doğrudan RTX 4070 XTTS-v2 ile seslendir!
                if gpu_engine is not None and gpu_engine.has_local_voice(vid):
                    full_toks: list[str] = []
                    ttft_m: int | None = None
                    for delta in _stream_claude_sse(sys_prompt, user_msg, api_key, claude_model, claude_url):
                        if ttft_m is None:
                            ttft_m = int((time.perf_counter() - t0) * 1000)
                        full_toks.append(delta)
                    out_txt = "".join(full_toks).strip()
                    is_ok = bool(repair and out_txt == "[OK]")
                    if is_ok:
                        _emit_json(
                            {
                                "type": "done",
                                "ok": True,
                                "engine": "repair-ok",
                                "translatedText": "",
                                "okNoRepair": True,
                                "repaired": False,
                                "claudeTtftMs": ttft_m or int((time.perf_counter() - t0) * 1000),
                                "firstAudioMs": None,
                                "totalMs": int((time.perf_counter() - t0) * 1000),
                                "hasPcm": False,
                            }
                        )
                        return
                    if out_txt:
                        _emit_json({"type": "delta", "text": out_txt, "repaired": bool(repair)})
                        has_pcm, first_audio_ms, _ = _stream_audio_for_text(out_txt)
                        if not repair:
                            phrase_cache.remember(text, out_txt, src, tgt)
                        threading.Thread(target=call_sixg, args=(out_txt, phone), daemon=True).start()
                    else:
                        has_pcm, first_audio_ms = False, None
                    _emit_json(
                        {
                            "type": "done",
                            "ok": True,
                            "engine": "repair" if repair else "rtx4070",
                            "translatedText": out_txt,
                            "okNoRepair": False,
                            "repaired": bool(repair and out_txt),
                            "claudeTtftMs": ttft_m or int((time.perf_counter() - t0) * 1000),
                            "firstAudioMs": first_audio_ms,
                            "totalMs": int((time.perf_counter() - t0) * 1000),
                            "hasPcm": has_pcm,
                        }
                    )
                    return

                res = _pipe_claude_to_fish_pcm(
                    system_prompt=sys_prompt,
                    user_msg=user_msg,
                    api_key=api_key,
                    claude_model=claude_model,
                    claude_url=claude_url,
                    vid=vid,
                    fish_key=fish_key,
                    fish_model=fish_model,
                    speed=speed,
                    is_repair=bool(repair),
                    emit_json=_emit_json,
                    emit_pcm=_emit_pcm,
                )
                phrase_cache.claude_hits += 1
                if res["translatedText"] and not repair and len(alternatives) <= 1 and len(text.split()) >= 2:
                    phrase_cache.remember(text, res["translatedText"], src, tgt)
                if res["translatedText"] and not res["okNoRepair"]:
                    threading.Thread(target=call_sixg, args=(res["translatedText"], phone), daemon=True).start()

                _emit_json(
                    {
                        "type": "done",
                        "ok": True,
                        "engine": "repair" if res["repaired"] else ("repair-ok" if res["okNoRepair"] else "pipe"),
                        **res,
                    }
                )
            except Exception as exc:
                _emit_json({"type": "error", "error": str(exc)})
            return

        if self.path == "/api/speech/tts-stream":
            env = refresh_env()
            fish_key = env.get("FISH_API_KEY", "").strip()
            vid = str(body.get("voiceId") or ACTIVE_VOICE_ID or "").strip()
            text = str(body.get("text", "")).strip()
            lang = str(body.get("lang", "en-US")).strip()
            try:
                speed = max(0.8, min(1.6, float(body.get("speed", 1.2))))
            except Exception:
                speed = 1.2
            has_local = bool(gpu_engine is not None and gpu_engine.has_local_voice(vid))
            if not text or not vid or (not has_local and not fish_key):
                self._send_json(503, {"ok": False, "error": "Klon ses PCM stream kullanılamıyor."})
                return
            started_headers = False

            def _write_chunk(pcm_bytes: bytes) -> None:
                nonlocal started_headers
                if not started_headers:
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("X-Sample-Rate", "24000")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True
                    started_headers = True
                self.wfile.write(pcm_bytes)
                self.wfile.flush()

            try:
                if has_local:
                    gpu_engine.stream_tts_local_pcm(text, lang, vid, speed, _write_chunk)
                else:
                    _stream_fish_pcm(
                        text, vid, fish_key, env.get("FISH_MODEL_ID", "s2.1-pro-free"), speed, _write_chunk
                    )
                if not started_headers:
                    self._send_json(502, {"ok": False, "error": "Klon ses stream boş döndü."})
            except BrokenPipeError:
                pass
            except Exception as exc:
                if not started_headers:
                    self._send_json(502, {"ok": False, "error": str(exc)})
            return

        if self.path == "/api/speech/tts":
            env = refresh_env()
            fish_key = env.get("FISH_API_KEY", "").strip()
            cartesia_key = env.get("CARTESIA_API_KEY", "").strip()
            vid = str(body.get("voiceId") or ACTIVE_VOICE_ID or "").strip()
            try:
                speed = max(0.8, min(1.6, float(body.get("speed", 1.2))))
            except Exception:
                speed = 1.2

            if fish_key and vid and ACTIVE_VOICE_PROVIDER != "cartesia":
                try:
                    resp = _open_fish_tts_response(
                        str(body.get("text", "")),
                        vid,
                        fish_key,
                        env.get("FISH_MODEL_ID", "s2.1-pro-free"),
                        speed,
                    )
                    mp3 = resp.read()
                    if resp.status >= 400:
                        self._send_json(resp.status, {"ok": False, "error": mp3.decode("utf-8", "replace")})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(mp3)))
                    self.end_headers()
                    self.wfile.write(mp3)
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": str(exc)})
                return

            if not cartesia_key or not vid:
                self._send_json(503, {"ok": False, "error": "Klon ses veya FISH_API_KEY / CARTESIA_API_KEY yok."})
                return
            payload = json.dumps(
                {
                    "model_id": env.get("CARTESIA_MODEL_ID", "sonic-3.6"),
                    "transcript": str(body.get("text", "")),
                    "language": str(body.get("lang", "en-US")).split("-")[0].lower(),
                    "voice": {"mode": "id", "id": vid},
                    "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 24000},
                }
            ).encode("utf-8")
            req = urllib.request.Request(
                "https://api.cartesia.ai/tts/bytes",
                data=payload,
                method="POST",
                headers={
                    "X-API-Key": cartesia_key,
                    "Cartesia-Version": env.get("CARTESIA_API_VERSION", "2026-08-14"),
                    "Content-Type": "application/json",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=20) as resp:
                    wav = resp.read()
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)
            except Exception as exc:
                self._send_json(502, {"ok": False, "error": str(exc)})
            return

        if self.path in ("/api/translate", "/api/translate-and-transmit"):
            text = str(body.get("text", "")).strip()
            src = str(body.get("sourceLang", "tr-TR"))
            tgt = str(body.get("targetLang", "en-US"))
            phone = str(body.get("targetPhone", ""))
            ctx = str(body.get("context", ""))
            if not text:
                self._send_json(400, {"ok": False, "error": "Metin boş olamaz"})
                return

            t0 = time.perf_counter()
            cached = phrase_cache.lookup(text, src, tgt)
            if cached is not None:
                phrase_cache.cache_hits += 1
                engine = "cache"
                translated = cached
                latency = max(1, int((time.perf_counter() - t0) * 1000))
                model = "server-cache"
            else:
                try:
                    res = call_claude(text, src, tgt, ctx)
                except urllib.error.HTTPError as err:
                    self._send_json(
                        err.code,
                        {"ok": False, "error": f"Claude API hatası ({err.code}): {err.read().decode('utf-8', 'replace')}"},
                    )
                    return
                except Exception as exc:
                    self._send_json(502, {"ok": False, "error": str(exc)})
                    return
                phrase_cache.claude_hits += 1
                phrase_cache.remember(text, res["translatedText"], src, tgt)
                engine = "claude"
                translated = res["translatedText"]
                latency = res["latencyMs"]
                model = res["model"]

            sixg, sixg_err = (None, None)
            if self.path == "/api/translate-and-transmit":
                # 6G iletimini arka planda paralel gönder; sesli çeviri akışını bloklama
                threading.Thread(target=call_sixg, args=(translated, phone), daemon=True).start()
                sixg = {"ok": True, "async": True, "latencyMs": 0}

            self._send_json(
                200,
                {
                    "ok": True,
                    "engine": engine,
                    "originalText": text,
                    "translatedText": translated,
                    "model": model,
                    "translateLatencyMs": latency,
                    "sixG": sixg,
                    "sixGError": sixg_err,
                },
            )
            return

        self._send_json(404, {"ok": False, "error": "Not found"})


if __name__ == "__main__":
    if gpu_engine is not None and gpu_engine.available:
        print(f"[RTX 4070] Yerel GPU aktif: {gpu_engine.gpu_name}", flush=True)
        gpu_engine.warmup_async()
    start_connection_warmer()
    port = int(os.getenv("LOCAL_PREVIEW_PORT", "8090"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"[Grup 9 Yerel Önizleme] http://localhost:{port} adresinde çalışıyor", flush=True)
    server.serve_forever()
