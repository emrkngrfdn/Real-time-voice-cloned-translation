import json
import re
import time
from pathlib import Path
from typing import Any

_CUSTOM_FILE = Path(__file__).resolve().parent / "custom_phrases.json"

QUICK_PHRASES: list[dict[str, Any]] = [
    {
        "id": "emergency-help",
        "labelTr": "Acil yardım gerekiyor",
        "category": "emergency",
        "translations": {
            "tr": "Acil yardım gerekiyor",
            "en": "Emergency help is needed",
            "de": "Dringende Hilfe wird benötigt",
            "fr": "Besoin d'aide d'urgence",
            "es": "Se necesita ayuda de emergencia",
            "ar": "مطلوب مساعدة طارئة",
        },
    },
    {
        "id": "share-location",
        "labelTr": "Konumumu paylaşıyorum",
        "category": "emergency",
        "translations": {
            "tr": "Konumumu paylaşıyorum",
            "en": "I am sharing my location",
            "de": "Ich teile meinen Standort",
            "fr": "Je partage ma position",
            "es": "Estoy compartiendo mi ubicación",
            "ar": "أشارك موقعي الآن",
        },
    },
    {
        "id": "i-am-safe",
        "labelTr": "Güvendeyim, iyiyim",
        "category": "emergency",
        "translations": {
            "tr": "Güvendeyim, iyiyim",
            "en": "I am safe, I am okay",
            "de": "Ich bin in Sicherheit, mir geht es gut",
            "fr": "Je suis en sécurité, je vais bien",
            "es": "Estoy a salvo, estoy bien",
            "ar": "أنا بأمان وبخير",
        },
    },
    {
        "id": "can-you-hear",
        "labelTr": "Beni duyabiliyor musunuz?",
        "category": "call",
        "translations": {
            "tr": "Beni duyabiliyor musunuz?",
            "en": "Can you hear me?",
            "de": "Können Sie mich hören?",
            "fr": "Pouvez-vous m'entendre ?",
            "es": "¿Puede oírme?",
            "ar": "هل تسمعني؟",
        },
    },
    {
        "id": "wait-moment",
        "labelTr": "Bir dakika bekleyin",
        "category": "call",
        "translations": {
            "tr": "Bir dakika bekleyin",
            "en": "Please wait a moment",
            "de": "Bitte warten Sie einen Moment",
            "fr": "Veuillez patienter un instant",
            "es": "Por favor, espere un momento",
            "ar": "يرجى الانتظار لحظة",
        },
    },
    {
        "id": "hello-how",
        "labelTr": "Merhaba, nasılsınız?",
        "category": "call",
        "translations": {
            "tr": "Merhaba, nasılsınız?",
            "en": "Hello, how are you?",
            "de": "Hallo, wie geht es Ihnen?",
            "fr": "Bonjour, comment allez-vous ?",
            "es": "Hola, ¿cómo está?",
            "ar": "مرحباً، كيف حالك؟",
        },
    },
]

BUILTIN_WORDS: list[dict[str, str]] = [
    {"tr": "selam", "en": "Hello", "de": "Hallo", "fr": "Salut", "es": "Hola", "ar": "مرحباً"},
    {"tr": "merhaba", "en": "Hello", "de": "Hallo", "fr": "Bonjour", "es": "Hola", "ar": "مرحباً"},
    {"tr": "alo", "en": "Hello", "de": "Hallo", "fr": "Allô", "es": "Hola", "ar": "ألو"},
    {"tr": "deneme", "en": "Testing", "de": "Test", "fr": "Test", "es": "Prueba", "ar": "اختبار"},
    {"tr": "ses kontrol", "en": "Audio check", "de": "Audiotest", "fr": "Test audio", "es": "Prueba de audio", "ar": "فحص الصوت"},
    {"tr": "beni duyuyor musun", "en": "Can you hear me?", "de": "Hörst du mich?", "fr": "Tu m'entends ?", "es": "¿Me oyes?", "ar": "هل تسمعني؟"},
    {"tr": "evet", "en": "Yes", "de": "Ja", "fr": "Oui", "es": "Sí", "ar": "نعم"},
    {"tr": "hayır", "en": "No", "de": "Nein", "fr": "Non", "es": "No", "ar": "لا"},
    {"tr": "tamam", "en": "Okay", "de": "Okay", "fr": "D'accord", "es": "De acuerdo", "ar": "حسناً"},
    {"tr": "teşekkürler", "en": "Thank you", "de": "Danke", "fr": "Merci", "es": "Gracias", "ar": "شكراً"},
    {"tr": "nasılsın", "en": "How are you?", "de": "Wie geht es dir?", "fr": "Comment ça va ?", "es": "¿Cómo estás?", "ar": "كيف حالك؟"},
    {"tr": "iyiyim", "en": "I am fine", "de": "Mir geht es gut", "fr": "Je vais bien", "es": "Estoy bien", "ar": "أنا بخير"},
    {"tr": "yardım edin", "en": "Please help", "de": "Bitte helfen Sie", "fr": "Aidez-moi s'il vous plaît", "es": "Por favor ayude", "ar": "الرجاء المساعدة"},
    {"tr": "acil durum", "en": "Emergency", "de": "Notfall", "fr": "Urgence", "es": "Emergencia", "ar": "حالة طوارئ"},
]


def _short_lang(code: str) -> str:
    return code.split("-")[0].lower().strip()


def _norm(text: str) -> str:
    cleaned = re.sub(r"[.!?,;]+$", "", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned)


class ServerPhraseCache:
    """Sunucu taraflı <1ms anlık sözlük, oturum önbelleği ve hızlı ifade deposu."""

    def __init__(self) -> None:
        self._session_cache: dict[str, str] = {}
        self._builtin_index: dict[str, dict[str, str]] = {}
        self.cache_hits = 0
        self.claude_hits = 0

        for entry in BUILTIN_WORDS:
            for lang, phrase in entry.items():
                self._builtin_index.setdefault(f"{lang}:{_norm(phrase)}", entry)
        for item in QUICK_PHRASES:
            for lang, phrase in item["translations"].items():
                self._builtin_index.setdefault(f"{lang}:{_norm(phrase)}", item["translations"])

    def lookup(self, text: str, source_lang: str, target_lang: str) -> str | None:
        src = _short_lang(source_lang)
        tgt = _short_lang(target_lang)
        norm = _norm(text)
        if not norm:
            return None
        if src == tgt:
            return text.strip()

        key = f"{src}->{tgt}:{norm}"
        if key in self._session_cache:
            return self._session_cache[key]

        builtin = self._builtin_index.get(f"{src}:{norm}")
        if builtin and tgt in builtin:
            return builtin[tgt]
        return None

    def remember(
        self, original_text: str, translated_text: str, source_lang: str, target_lang: str
    ) -> None:
        src = _short_lang(source_lang)
        tgt = _short_lang(target_lang)
        norm = _norm(original_text)
        if not norm or not translated_text.strip():
            return
        self._session_cache[f"{src}->{tgt}:{norm}"] = translated_text.strip()
        if len(self._session_cache) > 500:
            oldest = next(iter(self._session_cache))
            del self._session_cache[oldest]

    def list_quick_phrases(self) -> list[dict[str, Any]]:
        return [*QUICK_PHRASES, *self._load_custom()]

    def add_custom_phrase(self, label_tr: str) -> dict[str, Any]:
        clean = label_tr.strip()
        custom = self._load_custom()
        item = {
            "id": f"custom-{int(time.time() * 1000)}",
            "labelTr": clean,
            "category": "custom",
            "translations": {"tr": clean},
        }
        custom.append(item)
        self._save_custom(custom)
        return item

    def remove_custom_phrase(self, phrase_id: str) -> bool:
        custom = self._load_custom()
        filtered = [p for p in custom if p.get("id") != phrase_id]
        if len(filtered) == len(custom):
            return False
        self._save_custom(filtered)
        return True

    @staticmethod
    def _load_custom() -> list[dict[str, Any]]:
        if not _CUSTOM_FILE.exists():
            return []
        try:
            data = json.loads(_CUSTOM_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    @staticmethod
    def _save_custom(items: list[dict[str, Any]]) -> None:
        _CUSTOM_FILE.write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
        )


phrase_cache = ServerPhraseCache()
