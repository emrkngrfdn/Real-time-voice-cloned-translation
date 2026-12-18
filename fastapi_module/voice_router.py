import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Literal
from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .claude_and_sixg import translate_speech, transmit_to_sixg
from .config import settings
from .ncvav_client import ncvav_client
from .phrase_cache import phrase_cache
from .speech_server import (
    clone_voice,
    get_speech_capabilities,
    synthesize_speech_audio,
    transcribe_audio_bytes,
)

router = APIRouter(prefix="/api", tags=["voice-webrtc-translation"])

_RECENT_EVENTS: list[dict[str, Any]] = []


class CreateExtensionBody(BaseModel):
    displayname: str | None = None
    extension: str = Field(..., pattern=r"^\d+$")
    password: str = Field(..., min_length=4)
    codecs: str = "alaw,ulaw"
    pickupgroup: str = "DEFAULT"
    recordings: Literal["yes", "no"] = "yes"
    webrtc: Literal["yes", "no"] = "yes"
    callpermission: Literal["0", "1", "2", "3"] = "0"
    callwaiting: Literal["yes", "no"] = "no"


class TranslateBody(BaseModel):
    text: str
    sourceLang: str = "tr-TR"
    targetLang: str = "en-US"
    mode: Literal["draft", "final"] = "final"
    context: str = ""


class TranslateAndTransmitBody(BaseModel):
    text: str
    sourceLang: str = "tr-TR"
    targetLang: str = "en-US"
    rawMediaKb: int = 1200
    targetPhone: str = ""
    skipSixG: bool = False
    context: str = ""


class SixGTransmitBody(BaseModel):
    source: Literal["voice_translation", "lip_reading"] = "voice_translation"
    text: str
    raw_media_kb: int = 1200
    target_phone: str = ""


class HangupBody(BaseModel):
    uniqueid: str


class RedirectBody(BaseModel):
    uniqueid: str
    redirectexten: str
    application: str = ""


class AddPhraseBody(BaseModel):
    labelTr: str = Field(..., min_length=1, max_length=160)


class ServerTtsBody(BaseModel):
    text: str
    lang: str = "en-US"
    rate: float = 1.0
    voiceId: str = ""


@router.get("/config/webrtc")
async def get_webrtc_config() -> dict[str, Any]:
    caps = get_speech_capabilities()
    return {
        "wssUrl": settings.SIP_WSS_URL,
        "sipDomain": settings.SIP_DOMAIN,
        "stunServers": settings.STUN_SERVERS,
        "sixGWsUrl": settings.SIXG_WS_URL,
        "sixGApiUrl": settings.SIXG_API_URL,
        "apiConfigured": settings.has_ncvav_credentials(),
        "claudeConfigured": settings.has_anthropic_key(),
        **caps,
    }


@router.get("/health")
async def health(checkNcvav: bool = Query(default=False)) -> dict[str, Any]:
    ncvav_info = None
    if checkNcvav and settings.has_ncvav_credentials():
        ncvav_info = await ncvav_client.post("info/compinfo")
    return {
        "ok": True,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "sipWssUrl": settings.SIP_WSS_URL,
        "sipDomain": settings.SIP_DOMAIN,
        "sixGApiUrl": settings.SIXG_API_URL,
        "sixGWsUrl": settings.SIXG_WS_URL,
        "apiConfigured": settings.has_ncvav_credentials(),
        "claudeConfigured": settings.has_anthropic_key(),
        **get_speech_capabilities(),
        "cacheHits": phrase_cache.cache_hits,
        "claudeHits": phrase_cache.claude_hits,
        "ncvavInfo": ncvav_info,
    }


@router.get("/extensions")
async def list_extensions(extension: str = "") -> dict[str, Any]:
    data = await ncvav_client.post("extensions/extensionlist", {"extension": extension})
    return {"ok": True, "data": data}


@router.post("/extensions", status_code=201)
async def create_extension(body: CreateExtensionBody) -> dict[str, Any]:
    data = await ncvav_client.post(
        "extensions/extensionadd",
        {
            "displayname": body.displayname or f"Dahili {body.extension}",
            "extension": body.extension,
            "password": body.password,
            "codecs": body.codecs,
            "pickupgroup": body.pickupgroup,
            "recordings": body.recordings,
            "voicemail": "no",
            "voice_email": "",
            "vmtexttomail": "no",
            "webrtc": body.webrtc,
            "callpermission": body.callpermission,
            "callwaiting": body.callwaiting,
        },
    )
    return {"ok": True, "data": data}


@router.delete("/extensions/{extension}")
async def delete_extension(extension: str) -> dict[str, Any]:
    data = await ncvav_client.post("extensions/extensiondel", {"extension": extension})
    return {"ok": True, "data": data}


@router.get("/extensions/status")
async def extension_status(extension: str = "") -> dict[str, Any]:
    reg = await ncvav_client.post("extensions/extensionregstatus", {"extension": extension})
    talk = await ncvav_client.post("extensions/extensiontalk", {"extension": extension})
    return {
        "ok": True,
        "registerstatus": (reg or {}).get("registerstatus", []) if isinstance(reg, dict) else [],
        "extensionstalk": (talk or {}).get("extensionstalk", []) if isinstance(talk, dict) else [],
    }


@router.post("/calls/hangup")
async def hangup_call(body: HangupBody) -> dict[str, Any]:
    data = await ncvav_client.post("call/hangup", {"uniqueid": body.uniqueid})
    return {"ok": True, "data": data}


@router.post("/calls/redirect")
async def redirect_call(body: RedirectBody) -> dict[str, Any]:
    data = await ncvav_client.post(
        "call/redirect",
        {
            "uniqueid": body.uniqueid,
            "redirectexten": body.redirectexten,
            "application": body.application,
        },
    )
    return {"ok": True, "data": data}


# ============================================================
# SUNUCU TARAFLI SÖZLÜK / HIZLI İFADE PANOSU
# ============================================================
@router.get("/phrases")
async def list_phrases() -> dict[str, Any]:
    return {
        "ok": True,
        "phrases": phrase_cache.list_quick_phrases(),
        "cacheHits": phrase_cache.cache_hits,
        "claudeHits": phrase_cache.claude_hits,
    }


@router.post("/phrases", status_code=201)
async def add_phrase(body: AddPhraseBody) -> dict[str, Any]:
    item = phrase_cache.add_custom_phrase(body.labelTr)
    return {"ok": True, "phrase": item}


@router.delete("/phrases/{phrase_id}")
async def delete_phrase(phrase_id: str) -> dict[str, Any]:
    removed = phrase_cache.remove_custom_phrase(phrase_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Özel ifade bulunamadı.")
    return {"ok": True}


# ============================================================
# SUNUCU TARAFLI ÇEVİRİ (Önce Server Cache <1ms, sonra Claude)
# ============================================================
@router.post("/translate")
async def translate_only(body: TranslateBody) -> dict[str, Any]:
    t0 = time.perf_counter()
    cached = phrase_cache.lookup(body.text, body.sourceLang, body.targetLang)
    if cached is not None:
        return {
            "ok": True,
            "originalText": body.text.strip(),
            "translatedText": cached,
            "model": "server-cache",
            "engine": "cache",
            "mode": body.mode,
            "latencyMs": max(1, int((time.perf_counter() - t0) * 1000)),
        }

    result = await translate_speech(
        text=body.text,
        source_lang=body.sourceLang,
        target_lang=body.targetLang,
        mode=body.mode,
        context=body.context,
    )
    return {"ok": True, "engine": "claude", **result}


@router.post("/translate-and-transmit")
async def translate_and_transmit(body: TranslateAndTransmitBody) -> dict[str, Any]:
    t0 = time.perf_counter()
    cached = phrase_cache.lookup(body.text, body.sourceLang, body.targetLang)

    if cached is not None:
        phrase_cache.cache_hits += 1
        translation = {
            "originalText": body.text.strip(),
            "translatedText": cached,
            "model": "server-cache",
            "latencyMs": max(1, int((time.perf_counter() - t0) * 1000)),
        }
        engine = "cache"
    else:
        translation = await translate_speech(
            text=body.text,
            source_lang=body.sourceLang,
            target_lang=body.targetLang,
            mode="final",
            context=body.context,
        )
        phrase_cache.claude_hits += 1
        phrase_cache.remember(
            translation["originalText"],
            translation["translatedText"],
            body.sourceLang,
            body.targetLang,
        )
        engine = "claude"

    sixg_res = None
    sixg_err = None
    if not body.skipSixG:
        async def _bg_sixg() -> None:
            try:
                await transmit_to_sixg(
                    text=translation["translatedText"],
                    source="voice_translation",
                    raw_media_kb=body.rawMediaKb,
                    target_phone=body.targetPhone,
                )
            except Exception:
                pass

        asyncio.create_task(_bg_sixg())
        sixg_res = {"ok": True, "async": True, "latencyMs": 0}

    return {
        "ok": True,
        "engine": engine,
        "originalText": translation["originalText"],
        "translatedText": translation["translatedText"],
        "model": translation["model"],
        "translateLatencyMs": translation["latencyMs"],
        "sixG": sixg_res,
        "sixGError": sixg_err,
    }


@router.post("/6g/transmit-proxy")
async def transmit_proxy(body: SixGTransmitBody) -> dict[str, Any]:
    res = await transmit_to_sixg(
        text=body.text,
        source=body.source,
        raw_media_kb=body.raw_media_kb,
        target_phone=body.target_phone,
    )
    return {"ok": res["ok"], **res}


# ============================================================
# SUNUCU TARAFLI SES İŞLEME (Faster-Whisper STT + Edge-TTS)
# ============================================================
@router.post("/speech/stt")
async def server_stt(
    audio: UploadFile = File(...),
    language: str = Form(default="tr-TR"),
) -> dict[str, Any]:
    raw = await audio.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Ses verisi boş.")
    result = await transcribe_audio_bytes(raw, audio.filename or "chunk.webm", language)
    return {"ok": True, **result}


@router.post("/speech/clone")
async def server_voice_clone(
    clip: UploadFile = File(...),
    name: str = Form(default="Grup9-User"),
    language: str = Form(default="tr-TR"),
) -> dict[str, Any]:
    raw = await clip.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Klonlama için ses örneği boş.")
    result = await clone_voice(raw, clip.filename or "sample.webm", name, language)
    return {"ok": True, **result}


@router.post("/speech/tts")
async def server_tts(body: ServerTtsBody) -> Response:
    audio_bytes, media_type = await synthesize_speech_audio(
        body.text, body.lang, body.rate, body.voiceId
    )
    return Response(content=audio_bytes, media_type=media_type)


@router.post("/webhooks/ncvav")
async def ncvav_webhook(request: Request) -> dict[str, Any]:
    payload = await request.json()
    if settings.NCVAV_WEBHOOK_TOKEN:
        incoming = (payload.get("events") or {}).get("urltoken") or request.headers.get(
            "x-urltoken", ""
        )
        if incoming != settings.NCVAV_WEBHOOK_TOKEN:
            raise HTTPException(status_code=401, detail="Geçersiz webhook token.")

    entry = {
        "receivedAt": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
    _RECENT_EVENTS.insert(0, entry)
    del _RECENT_EVENTS[100:]
    return {"ok": True}


@router.get("/events")
async def list_events() -> dict[str, Any]:
    return {"ok": True, "events": _RECENT_EVENTS}
