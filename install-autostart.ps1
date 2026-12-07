# Rejestruje zadanie w Harmonogramie zadan: narzedzie startuje razem z Windows,
# dziala w tle (takze bez zalogowanego uzytkownika) i restartuje sie po awarii.
# Uruchom w PowerShell jako administrator:
#   powershell -ExecutionPolicy Bypass -File .\install-autostart.ps1
# Usuniecie: Unregister-ScheduledTask -TaskName QuietHoursStudio -Confirm:$false
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Najpierw uruchom setup.ps1" }
if (-not (Test-Path (Join-Path $root ".env"))) { throw "Brak pliku .env - uruchom setup.ps1 i uzupelnij .env" }

$taskName = "QuietHoursStudio"
$action = New-ScheduledTaskAction -Execute $python -Argument "-m app serve" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $taskName
Write-Host "Zadanie '$taskName' zarejestrowane i uruchomione."
Write-Host "Panel: http://127.0.0.1:8080 (port i adres zmienisz w pliku .env). Log: data\studio.log"
Write-Host "Restart po zmianie ustawien: Stop-ScheduledTask $taskName; Start-ScheduledTask $taskName"
