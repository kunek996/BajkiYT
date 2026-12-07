# Uruchamia panel i automatyczne generowanie w tym oknie (Ctrl+C zatrzymuje).
Set-Location -Path $PSScriptRoot
& (Join-Path $PSScriptRoot ".venv\Scripts\python.exe") -m app serve
