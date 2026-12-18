$ErrorActionPreference = "Stop"

$ProjectDir = Split-Path -Parent $PSScriptRoot
$Server = "root@185.86.153.187"
$RemoteDir = "/root/santral-webrtc"

Write-Host "[1/2] Yerel smoke testi calistiriliyor..." -ForegroundColor Cyan
$py = "$env:LOCALAPPDATA\Programs\Python\Python311\python.exe"
if (Test-Path $py) {
    & $py "$ProjectDir\tests\smoke_test.py"
} else {
    python "$ProjectDir\tests\smoke_test.py"
}

Write-Host "`n[2/2] Klasor sunucuya gonderiliyor: $Server`:$RemoteDir" -ForegroundColor Cyan
Write-Host "(Sifre istendiginde sunucu root sifresini girin)" -ForegroundColor Yellow
scp -r "$ProjectDir" "$Server`:$RemoteDir"

Write-Host "`nYukleme tamamlandi! Simdi sunucuda su komutlari calistirin:" -ForegroundColor Green
Write-Host "  ssh $Server"
Write-Host "  cd $RemoteDir && python3 tests/smoke_test.py"
Write-Host "  curl -sS -X POST https://capi.ncvav.com/info/compinfo -H 'Content-Type: application/json' -H `"token: `$(grep '^NCVAV_TOKEN=' .env | cut -d= -f2)`" -d '{}'"
