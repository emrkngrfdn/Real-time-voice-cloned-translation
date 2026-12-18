import os
from pathlib import Path
from dotenv import load_dotenv

# Kök dizindeki .env dosyasını yükle (ekibin ana projesinde kendi .env'ini otomatik okur)
_ROOT_ENV = Path(__file__).resolve().parent.parent / ".env"
if _ROOT_ENV.exists():
    load_dotenv(_ROOT_ENV)
else:
    load_dotenv()


def _parse_list(val: str | None, fallback: list[str]) -> list[str]:
    if not val or not val.strip():
        return fallback
    return [item.strip() for item in val.split(",") if item.strip()]


class Settings:
    # 1. NCVAV Santral API
    NCVAV_API_URL: str = os.getenv("NCVAV_API_URL", "https://capi.ncvav.com").rstrip("/")
    NCVAV_TOKEN: str = os.getenv("NCVAV_TOKEN", "").strip()
    NCVAV_USERNAME: str = os.getenv("NCVAV_USERNAME", "").strip()
    NCVAV_PASSWORD: str = os.getenv("NCVAV_PASSWORD", "").strip()
    NCVAV_WEBHOOK_TOKEN: str = os.getenv("NCVAV_WEBHOOK_TOKEN", "").strip()

    # 2. Santral WebRTC / SIP
    SIP_WSS_URL: str = os.getenv("SIP_WSS_URL", "wss://cls.ncvav.com:4443/ws").strip()
    SIP_DOMAIN: str = os.getenv("SIP_DOMAIN", "cls.ncvav.com").strip()
    STUN_SERVERS: list[str] = _parse_list(
        os.getenv("STUN_SERVERS"), ["stun:stun.l.google.com:19302"]
    )

    # 3. Claude API
    ANTHROPIC_API_KEY: str = os.getenv("ANTHROPIC_API_KEY", "").strip()
    ANTHROPIC_MODEL: str = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5").strip()
    ANTHROPIC_API_URL: str = os.getenv(
        "ANTHROPIC_API_URL", "https://api.anthropic.com/v1/messages"
    ).strip()

    # 4. Fish Audio (Ücretsiz s2.1-pro-free Anlık Ses Klonlama + ~90ms TTS)
    FISH_API_KEY: str = os.getenv("FISH_API_KEY", "").strip()
    FISH_MODEL_ID: str = os.getenv("FISH_MODEL_ID", "s2.1-pro-free").strip()
    FISH_DEFAULT_VOICE_ID: str = os.getenv("FISH_DEFAULT_VOICE_ID", "").strip()

    # 5. Cartesia Sonic (Alternatif Ses Klonlama + ~80ms TTS)
    CARTESIA_API_KEY: str = os.getenv("CARTESIA_API_KEY", "").strip()
    CARTESIA_MODEL_ID: str = os.getenv("CARTESIA_MODEL_ID", "sonic-3.6").strip()
    CARTESIA_API_VERSION: str = os.getenv("CARTESIA_API_VERSION", "2026-08-14").strip()
    CARTESIA_DEFAULT_VOICE_ID: str = os.getenv("CARTESIA_DEFAULT_VOICE_ID", "").strip()

    # 6. Grup 9 - 6G Simülasyon Servisi
    SIXG_API_URL: str = os.getenv("SIXG_API_URL", "https://grup9.solveline.com.tr").rstrip("/")
    SIXG_WS_URL: str = os.getenv(
        "SIXG_WS_URL", "wss://grup9.solveline.com.tr/ws/6g/stream"
    ).strip()

    @classmethod
    def has_ncvav_credentials(cls) -> bool:
        return bool(cls.NCVAV_TOKEN or (cls.NCVAV_USERNAME and cls.NCVAV_PASSWORD))

    @classmethod
    def has_anthropic_key(cls) -> bool:
        return bool(cls.ANTHROPIC_API_KEY)

    @classmethod
    def has_fish_key(cls) -> bool:
        return bool(cls.FISH_API_KEY)

    @classmethod
    def has_cartesia_key(cls) -> bool:
        return bool(cls.CARTESIA_API_KEY)


settings = Settings()
