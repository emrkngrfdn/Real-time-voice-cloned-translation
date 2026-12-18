#!/usr/bin/env bash
set -euo pipefail

# Grup 9 (grup9.solveline.com.tr - Ubuntu 24.04) Sunucu Kurulum Betigi
echo "[1/4] Sistem paketleri kontrol ediliyor (ffmpeg, python3-venv)..."
sudo apt-get update -y
sudo apt-get install -y ffmpeg python3-venv python3-pip

echo "[2/4] Python sanal ortam ve FastAPI/Whisper/Edge-TTS paketleri kuruluyor..."
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r fastapi_module/requirements.txt

echo "[3/4] Frontend derleniyor (Node.js mevcutsa)..."
if command -v npm >/dev/null 2>&1; then
  npm install --prefix client
  npm run build --prefix client
else
  echo "UYARI: Sunucuda npm bulunamadi; client/dist klasorunu ayri derleyip kopyalayabilirsiniz."
fi

echo "[4/4] Kurulum tamamlandi."
echo "Sonraki adim: .env dosyasina NCVAV_TOKEN ve ANTHROPIC_API_KEY girip systemd servisini baslatin:"
echo "  sudo cp deploy/grup9-voice.service /etc/systemd/system/"
echo "  sudo systemctl daemon-reload && sudo systemctl enable --now grup9-voice"
