$ErrorActionPreference = "Stop"

Write-Host "Pulizia build precedente..."
Remove-Item -Recurse -Force "build","dist" -ErrorAction SilentlyContinue

Write-Host "Costruzione eseguibile standalone con PyInstaller..."
python -m PyInstaller `
    --onefile `
    --noconsole `
    --name KrakenEliteGUI `
    --icon icon_app.ico `
    --hidden-import q565_rust `
    --collect-all q565_rust `
    --add-data "fonts;fonts" `
    --add-data "frames;frames" `
    --add-data "OpenHardwareMonitor;OpenHardwareMonitor" `
    kraken_gui.py

Write-Host "`nBuild completata. L'exe è in dist\\KrakenEliteGUI.exe"
