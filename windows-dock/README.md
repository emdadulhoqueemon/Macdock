# Floating Dock for Windows

A small PyQt6 dock for Windows 10/11. It uses one painted window, runs process scans in a background worker every five seconds, and only runs its animation timer when needed.

## Setup

1. Install Python 3.10 or newer for Windows. From PowerShell, in this folder:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install --upgrade pip
   .\.venv\Scripts\python.exe -m pip install PyQt6 psutil pywin32
   .\.venv\Scripts\python.exe main.py
   ```

2. Right-click the dock to add or remove an app or exit. You can also drop `.exe` or `.lnk` files onto the dock. The folder containing `apps.json` must be writable for changes to persist. To run without a console window, use `.\.venv\Scripts\pythonw.exe main.py`.
3. Edit `apps.json` while the dock is closed if you want custom names or icons. Each entry contains `name`, `path` (an executable or shortcut) and `icon` (a PNG or ICO path, or an empty string to use the Windows file icon). Windows environment variables such as `%WINDIR%` are supported. JSON requires backslashes in paths to be doubled. Restart the dock after manual edits.

## Notes

- The glass appearance is translucent, not a true Windows backdrop blur. The shadow is painted rather than dynamically blurred, to reduce overhead.
- Memory below 50 MB is a target, not a guarantee: Python, Qt, Windows, DPI, loaded icons, and installed versions all affect it. Measure the dock's private working set on the target PC.
- Process indicators are refreshed approximately every five seconds. Process matching uses the resolved executable path; if Windows denies access to that path it falls back to the executable name, which can occasionally cause false matches. Some shortcuts, Store apps, launchers, and apps that delegate to another process cannot be reliably identified.
- Clicking tries to focus a visible top-level window belonging to a matching process. If none is found, the pinned file is launched. Windows may prevent focus stealing, and some applications require a different activation mechanism. The status scan can be briefly stale after startup or launch.
- The dock anchors to the primary screen's available area, above a visible taskbar. The number of pins is limited by screen width. This prototype does not implement true background blur, multi-monitor placement, command-line arguments, or startup registration.
