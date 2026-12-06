# YT Downloader

A desktop YouTube downloader built with PySide6 and yt-dlp.

## Features

- Single videos, playlists, batch imports, and playlist splitting
- Parallel download queue with pause, resume, retry, cancel, and restore after restart
- Video quality selection, MP3/M4A/Opus audio extraction, thumbnails, and subtitles
- SponsorBlock, filename templates, presets, download archive, and rate limiting
- Proxy and browser/cookies.txt support
- Optional aria2c transfers
- Local ffmpeg and Deno installation helpers with SHA-256 verification
- Multiple themes, font scaling, logs, help, and power actions after the queue finishes

## Run from source

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python yt_gui.py
```

On Windows PowerShell, activate the virtual environment with:

```powershell
.venv\Scripts\Activate.ps1
```

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
python -m ruff check .
```

## Build a Windows executable

PyInstaller does not cross-compile, so build the `.exe` on Windows. The quickest local route is to double-click `build_windows.bat`. A GitHub Actions workflow is also included at `.github/workflows/build-windows.yml` and uploads the executable as an artifact.

Manual build on Windows:

```powershell
pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean yt_downloader.spec
```

The executable is written to `dist/YTDownloader.exe`.

## Privacy and responsible use

Download only content you have the right to save. Proxy credentials and cookie settings are stored in the per-user settings file; on POSIX systems the app restricts that file to owner-only permissions. Cookies can grant access to your YouTube session, so protect `cookies.txt` like a password.

## Troubleshooting

- If YouTube asks you to sign in or confirm you are not a bot, configure browser cookies or a `cookies.txt` file in Settings.
- If merging or audio conversion fails, use **Install ffmpeg** in the app or set a custom ffmpeg path.
- If some formats are missing, install Deno from the app banner or install Node.js 20+.
- Check the in-app log viewer for yt-dlp and ffmpeg messages.
