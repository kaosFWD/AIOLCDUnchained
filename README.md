# Kraken Elite GUI

Standalone GUI to drive NZXT Kraken Elite/Z3 displays with animated GIF/PNG playlists and customizable overlays sourced from Libre/OpenHardwareMonitor.

## Features
- Select and reorder multiple GIF/PNG files; control playback speed (0.1x–3x) and rotation (0/90/180/270).
- Overlay editor: add metrics, choose sensor type/filter or ID, set label, format, color, font size, and on-screen position.
- Metrics read from LibreHardwareMonitor/OpenHardwareMonitor (launcher bundled in `OpenHardwareMonitor/`). Button in the GUI starts it.
- Saves settings to `overlay_config.json`. One-file EXE build via PyInstaller.

## Quick start (dev)
```powershell
pip install -r requirements.txt --upgrade
python kraken_gui.py
```

## Build standalone EXE
```powershell
.\build_gui.ps1
```
Result: `dist\KrakenEliteGUI.exe`. Make sure OpenHardwareMonitor is running (or start it from the GUI) so sensors are available.

## Minimal usage (CLI)
Ensure NZXT CAM / other proprietary software is closed, then:
```powershell
python writeGif.py path/to/your/file.gif
```

## Development notes
Python 3.11 required. q565_rust wheel is included in the repo; PyInstaller build bundles required assets (`fonts/`, `OpenHardwareMonitor/`, `icon_app.ico`).

## License
MIT
