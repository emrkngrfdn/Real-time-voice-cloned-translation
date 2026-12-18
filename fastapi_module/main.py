"""Bağımsız FastAPI çalıştırıcı (API + derlenmiş React arayüzünü tek porttan sunar).

Çalıştırma:
    uvicorn fastapi_module.main:app --host 0.0.0.0 --port 8000
"""
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from .voice_router import router as voice_router

app = FastAPI(title="Grup 9 — Santral WebRTC & Canlı Çeviri Modülü")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(voice_router)

_DIST_DIR = Path(__file__).resolve().parent.parent / "client" / "dist"
if _DIST_DIR.exists():
    app.mount("/", StaticFiles(directory=str(_DIST_DIR), html=True), name="frontend")
