"""Grup 9 — Sesli Arama & Çeviri Modülü Otomatik Test Betiği.

Kullanım:
  1) Çevrimdışı birim & yapı testi (ekibe göndermeden önce kendi bilgisayarında):
     python tests/smoke_test.py

  2) Canlı sunucu entegrasyon testi (FastAPI ayağa kalktıktan sonra):
     python tests/smoke_test.py --live http://127.0.0.1:8000
     python tests/smoke_test.py --live https://grup9.solveline.com.tr
"""

from __future__ import annotations

import argparse
import json
import py_compile
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

RESULTS: list[tuple[str, bool, str]] = []


def record(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((name, ok, detail))
    icon = "PASS" if ok else "FAIL"
    print(f"[{icon}] {name}: {detail}")


def test_offline_structure() -> None:
    # 1. Kritik dosyaların varlığı
    required_files = [
        ".env.example",
        "LICENSE",
        "README.md",
        "fastapi_module/voice_router.py",
        "fastapi_module/ncvav_client.py",
        "fastapi_module/claude_and_sixg.py",
        "fastapi_module/phrase_cache.py",
        "fastapi_module/speech_server.py",
        "client/src/core/SipPhoneEngine.ts",
        "client/src/core/SixGStreamClient.ts",
        "client/src/core/SpeechToTextEngine.ts",
        "client/src/core/ServerSttRecorder.ts",
        "client/src/core/TextToSpeechEngine.ts",
        "client/src/components/TranslationPanel.tsx",
        "deploy/nginx-grup9-voice.conf",
        "deploy/setup_ubuntu.sh",
    ]
    missing = [f for f in required_files if not (ROOT / f).exists()]
    record(
        "Dosya Yapısı Bütünlüğü",
        len(missing) == 0,
        "Tüm dosyalar mevcut" if not missing else f"Eksik: {', '.join(missing)}",
    )

    # 2. Tüm Python dosyalarının sözdizimi derlemesi
    py_files = [
        *list((ROOT / "fastapi_module").glob("*.py")),
        *list((ROOT / "local_preview").glob("*.py")),
    ]
    compile_errors: list[str] = []
    for pf in py_files:
        try:
            py_compile.compile(str(pf), doraise=True)
        except py_compile.PyCompileError as exc:
            compile_errors.append(f"{pf.name}: {exc}")
    record(
        "Python Sözdizimi (FastAPI + Local Preview)",
        len(compile_errors) == 0,
        f"{len(py_files)} dosya hatasız derlendi" if not compile_errors else "; ".join(compile_errors),
    )

    # 3. ServerPhraseCache (<5ms anlık sözlük + özel ifade) birim testi (sıfır dış bağımlılıkla)
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "phrase_cache", ROOT / "fastapi_module" / "phrase_cache.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ServerPhraseCache = mod.ServerPhraseCache

    cache = ServerPhraseCache()
    t0 = time.perf_counter()
    tr_to_en = cache.lookup("Acil yardım gerekiyor!", "tr-TR", "en-US")
    elapsed_ms = (time.perf_counter() - t0) * 1000
    record(
        "Anlık Sözlük (TR -> EN <5ms)",
        tr_to_en == "Emergency help is needed" and elapsed_ms < 5.0,
        f"'{tr_to_en}' ({elapsed_ms:.3f} ms)",
    )

    en_to_tr = cache.lookup("Hello", "en-US", "tr-TR")
    record(
        "Anlık Sözlük (EN -> TR)",
        en_to_tr in ("selam", "merhaba"),
        f"'Hello' -> '{en_to_tr}'",
    )

    cache.remember("Yarın okula gideceğim", "I will go to school tomorrow", "tr-TR", "en-US")
    remembered = cache.lookup("Yarın okula gideceğim", "tr-TR", "en-US")
    record(
        "Oturum Önbelleği (Remember/Lookup)",
        remembered == "I will go to school tomorrow",
        f"'{remembered}'",
    )

    # 4. .env gizlilik kontrolü (.gitignore içinde .env var mı?)
    gitignore_text = (ROOT / ".gitignore").read_text(encoding="utf-8")
    has_env_ignore = any(line.strip() == ".env" for line in gitignore_text.splitlines())
    record(
        "Güvenlik / KVKK (.gitignore .env)",
        has_env_ignore,
        ".env GitHub'dan hariç tutuluyor" if has_env_ignore else ".gitignore içinde .env yok!",
    )


def _http_json(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, object]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else None
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        return err.code, raw


def test_live_server(base_url: str) -> None:
    base = base_url.rstrip("/")

    # 1. Config testi
    status, data = _http_json(f"{base}/api/config/webrtc")
    ok = status == 200 and isinstance(data, dict) and "wssUrl" in data and "sixGWsUrl" in data
    record("Canlı GET /api/config/webrtc", ok, f"HTTP {status} -> {data}")

    # 2. Health testi
    status, data = _http_json(f"{base}/api/health")
    ok = status == 200 and isinstance(data, dict) and data.get("ok") is True
    record("Canlı GET /api/health", ok, f"HTTP {status}")

    # 3. Sunucu önbellek çeviri testi (API key olmadan bile <5ms geçmeli)
    status, data = _http_json(
        f"{base}/api/translate",
        method="POST",
        body={"text": "Acil yardım gerekiyor", "sourceLang": "tr-TR", "targetLang": "en-US"},
    )
    ok = (
        status == 200
        and isinstance(data, dict)
        and data.get("translatedText") == "Emergency help is needed"
    )
    record("Canlı POST /api/translate (Cache)", ok, f"HTTP {status} -> {data}")

    # 4. Hızlı ifadeler listesi
    status, data = _http_json(f"{base}/api/phrases")
    ok = status == 200 and isinstance(data, dict) and len(data.get("phrases", [])) >= 6
    record("Canlı GET /api/phrases", ok, f"HTTP {status}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Grup 9 Sesli Arama Modülü Test Aracı")
    parser.add_argument(
        "--live",
        metavar="BASE_URL",
        help="Canlı FastAPI sunucusunu test et (ör. http://127.0.0.1:8000)",
    )
    args = parser.parse_args()

    print("=== Grup 9 Sesli Arama & Çeviri Modülü Testleri ===")
    test_offline_structure()

    if args.live:
        print(f"\n--- Canlı Sunucu Testi: {args.live} ---")
        test_live_server(args.live)

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    total = len(RESULTS)
    print(f"\nSonuç: {passed}/{total} test geçti.")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
