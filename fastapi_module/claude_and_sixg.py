import time
from typing import Any, Literal
import httpx
from fastapi import HTTPException
from .config import settings

LANG_NAMES: dict[str, str] = {
    "tr-TR": "Turkish",
    "tr": "Turkish",
    "en-US": "English",
    "en-GB": "English",
    "en": "English",
    "de-DE": "German",
    "de": "German",
    "fr-FR": "French",
    "fr": "French",
    "es-ES": "Spanish",
    "es": "Spanish",
    "ar-SA": "Arabic",
    "ar": "Arabic",
}


async def translate_speech(
    text: str,
    source_lang: str = "tr-TR",
    target_lang: str = "en-US",
    mode: Literal["draft", "final"] = "final",
    context: str = "",
) -> dict[str, Any]:
    """Claude API (claude-sonnet-5-5) ile düşük gecikmeli, bağlamlı delta konuşma çevirisi."""
    if not settings.ANTHROPIC_API_KEY:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY eksik (.env dosyasını doldurun).",
        )

    clean = text.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Çevrilecek metin boş olamaz.")

    src = LANG_NAMES.get(source_lang, source_lang)
    tgt = LANG_NAMES.get(target_lang, target_lang)

    system_prompt = (
        "You are an ultra-low-latency simultaneous voice translator. "
        "The user is still mid-sentence (possibly SOV word order). "
        "Translate only the partial phrase naturally without inventing unstated endings. "
        "Return ONLY the translated text, no quotes or notes."
        if mode == "draft"
        else "You are a simultaneous real-time voice translator. "
        "Translate ONLY the NEW segment into natural, grammatically accurate target language "
        "(properly handling SOV/SVO reordering). If prior context is given, keep tense and subject "
        "consistent with it, but DO NOT repeat the prior context. "
        "Return ONLY the translation of the new segment, no quotes or explanations."
    )

    user_content = (
        f"Prior context (already translated, do NOT repeat): {context.strip()}\n"
        f"Translate ONLY this new segment from {src} to {tgt}:\n{clean}"
        if context and context.strip()
        else f"Translate from {src} to {tgt}:\n{clean}"
    )

    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(
            settings.ANTHROPIC_API_URL,
            headers={
                "Content-Type": "application/json",
                "x-api-key": settings.ANTHROPIC_API_KEY,
                "anthropic-version": "2023-06-01",
            },
            json={
                "model": settings.ANTHROPIC_MODEL,
                "max_tokens": 96 if mode == "draft" else 256,
                "system": system_prompt,
                "messages": [{"role": "user", "content": user_content}],
            },
        )

    if resp.status_code >= 400:
        raise HTTPException(
            status_code=resp.status_code,
            detail=f"Claude API hatası (HTTP {resp.status_code}): {resp.text}",
        )

    payload = resp.json()
    blocks = payload.get("content", [])
    translated = " ".join(
        b.get("text", "") for b in blocks if b.get("type") == "text" and b.get("text")
    ).strip()

    if not translated:
        raise HTTPException(status_code=502, detail="Claude API boş çeviri döndürdü.")

    return {
        "originalText": clean,
        "translatedText": translated,
        "model": settings.ANTHROPIC_MODEL,
        "mode": mode,
        "latencyMs": int((time.perf_counter() - started) * 1000),
    }


async def transmit_to_sixg(
    text: str,
    source: str = "voice_translation",
    raw_media_kb: int = 1200,
    target_phone: str = "",
) -> dict[str, Any]:
    """Grup 9 - 6G Simülasyon servisine POST /api/6g/transmit çağrısı."""
    endpoint = f"{settings.SIXG_API_URL}/api/6g/transmit"
    started = time.perf_counter()

    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            endpoint,
            json={
                "source": source,
                "text": text,
                "raw_media_kb": raw_media_kb,
                "target_phone": target_phone.strip(),
            },
        )

    try:
        data: Any = resp.json()
    except Exception:
        data = resp.text

    return {
        "endpoint": endpoint,
        "ok": resp.is_success,
        "status": resp.status_code,
        "latencyMs": int((time.perf_counter() - started) * 1000),
        "data": data,
    }
