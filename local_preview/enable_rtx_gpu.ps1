$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvCfg = Join-Path $RepoRoot ".venv\pyvenv.cfg"
$VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvCfg)) {
    Write-Error ".venv\pyvenv.cfg bulunamadi: $VenvCfg"
    exit 1
}

function Find-Python311 {
    try {
        $out = & py -3.11 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path $out.Trim())) {
            return $out.Trim()
        }
    } catch {}
    $candidates = @(
        "$env:LocalAppData\Programs\Python\Python311\python.exe",
        "$env:ProgramFiles\Python311\python.exe"
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

$Py311Exe = Find-Python311

if (-not $Py311Exe) {
    Write-Host "Python 3.11 kurulu degil. .venv icindeki hazir RTX GPU (CUDA) paketlerini kullanmak icin Python 3.11.9 indiriliyor..." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        & winget install -e --id Python.Python.3.11 --scope user --accept-package-agreements --accept-source-agreements
        $Py311Exe = Find-Python311
    }
}

if (-not $Py311Exe) {
    $installer = Join-Path $env:TEMP "python-3.11.9-amd64.exe"
    $targetDir = "$env:LocalAppData\Programs\Python\Python311"
    $url = "https://www.python.org/ftp/python/3.11.9/python-3.11.9-amd64.exe"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
            & curl.exe -fL -sS $url -o $installer
            if ($LASTEXITCODE -ne 0) { throw "curl indirimi basarisiz ($LASTEXITCODE)" }
        } else {
            Invoke-WebRequest -Uri $url -OutFile $installer -UseBasicParsing
        }
        Write-Host "Python 3.11.9 sessiz kullanici kurulumu yapiliyor ($targetDir)..." -ForegroundColor Yellow
        $proc = Start-Process -FilePath $installer -ArgumentList "/quiet", "InstallAllUsers=0", "PrependPath=0", "Include_test=0", "Include_doc=0", "TargetDir=$targetDir" -Wait -PassThru
        if ($proc.ExitCode -ne 0) {
            throw "Python 3.11.9 kurulum kodu: $($proc.ExitCode)"
        }
        $Py311Exe = Find-Python311
    } finally {
        if (Test-Path $installer) {
            Remove-Item $installer -Force -ErrorAction SilentlyContinue
        }
    }
}

if (-not $Py311Exe) {
    Write-Error "Python 3.11 bulunamadi veya kurulamadi."
    exit 1
}

$Py311Home = Split-Path -Parent $Py311Exe
$cfgContent = @"
home = $Py311Home
include-system-site-packages = false
version = 3.11.9
executable = $Py311Exe
command = $Py311Exe -m venv $RepoRoot\.venv
"@
[System.IO.File]::WriteAllText($VenvCfg, $cfgContent, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ".venv guncellendi -> $Py311Exe" -ForegroundColor Green

& $VenvPy -c "import torch; print('CUDA:', torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'NONE')"
Write-Host "`nHazir! Sunucuyu yerel RTX GPU (250-350ms) modunda baslatmak icin:" -ForegroundColor Cyan
Write-Host "  .\.venv\Scripts\python.exe local_preview\server.py" -ForegroundColor White
