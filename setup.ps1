# Instalacja narzędzia. Uruchom raz w PowerShell z folderu narzędzia:
#   powershell -ExecutionPolicy Bypass -File .\setup.ps1
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

if ($PSScriptRoot.Length -gt 60) {
    Write-Warning "Sciezka folderu jest dluga ($($PSScriptRoot.Length) znakow). Windows ma limit 260 znakow na sciezke - najlepiej przenies narzedzie np. do C:\QuietHours"
}

function Find-Python {
    $candidates = @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("python"))
    foreach ($cand in $candidates) {
        try {
            $exe = $cand[0]
            $extra = @()
            if ($cand.Count -gt 1) { $extra = $cand[1..($cand.Count - 1)] }
            $ver = & $exe @extra -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver -and ([version]$ver -ge [version]"3.11")) { return ,$cand }
        } catch { }
    }
    return $null
}

$py = Find-Python
if (-not $py) {
    Write-Host "Nie znaleziono Pythona 3.11 lub nowszego."
    Write-Host "Zainstaluj go z https://www.python.org/downloads/ (zaznacz 'Add python.exe to PATH') i uruchom setup.ps1 ponownie."
    exit 1
}
$exe = $py[0]
$extra = @()
if ($py.Count -gt 1) { $extra = $py[1..($py.Count - 1)] }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Tworze srodowisko Pythona (.venv)..."
    & $exe @extra -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Nie udalo sie utworzyc .venv" }
}
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

Write-Host "Instaluje pakiety..."
& $venvPy -m pip install --upgrade pip
& $venvPy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Instalacja pakietow nie powiodla sie" }

New-Item -ItemType Directory -Force -Path "models" | Out-Null
$base = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
foreach ($f in @("kokoro-v1.0.onnx", "voices-v1.0.bin")) {
    $dest = Join-Path "models" $f
    if (-not (Test-Path $dest)) {
        Write-Host "Pobieram model glosu: $f (to moze potrwac kilka minut)..."
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest -Uri "$base/$f" -OutFile $dest
    }
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Utworzono plik .env - wpisz w nim ANTHROPIC_API_KEY i PANEL_PASSWORD."
}

Write-Host ""
Write-Host "Gotowe."
Write-Host "Test bez kosztow (krotki film demo):  .\.venv\Scripts\python.exe -m app generate --demo"
Write-Host "Start panelu:                         .\start.ps1"
Write-Host "Autostart z Windows (jako admin):     .\install-autostart.ps1"
