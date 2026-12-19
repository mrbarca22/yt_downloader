# YT Downloader

[![Latest release](https://img.shields.io/github/v/release/mrbarca22/yt_downloader)](https://github.com/mrbarca22/yt_downloader/releases/latest)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

YT Downloader is a desktop application for downloading videos, playlists, albums, and audio from sites supported by yt-dlp with a clean graphical interface. It is built with **PySide6** and powered by **yt-dlp**, with a focus on queue management, format control, reliability, and everyday usability.

## Download

**Windows:** download [`YTDownloader.exe`](https://github.com/mrbarca22/yt_downloader/releases/latest/download/YTDownloader.exe) from the [latest release](https://github.com/mrbarca22/yt_downloader/releases/latest) and run it — Python is not required.

The executable is not code-signed, so Windows SmartScreen may warn before the first run. You can verify the download against the `YTDownloader.exe.sha256` checksum published with each release.

![YT Downloader main window with a running playlist, a scheduled download, and the estimated playlist total](docs/screenshots/main-window.png)

*The queue shows per-item size, speed, and ETA, while the details under the queue keep the estimated playlist total visible.*

![Schedule dialog with a daily 02:00–07:00 download window](docs/screenshots/schedule-dialog.png)

*Schedule a download once, or let it run only inside a repeating daily window.*

## Highlights

- Download single videos, playlists, albums, batches, and selected playlist items from yt-dlp-supported sites
- Manage downloads in a queue with pause, resume, retry, cancel, restore, and scheduling support
- See per-item progress, downloaded/total size, speed, ETA, and an estimated playlist total
- Choose video quality, pick an exact format after Fetch Info, or extract audio as MP3, M4A, or Opus
- Download subtitles and thumbnails
- Use SponsorBlock, filename templates, presets, download archives, and rate limits
- Connect through a proxy or use browser cookies / `cookies.txt` when needed
- Optionally use aria2c for transfers
- Install local ffmpeg and Deno helpers with SHA-256 verification
- Keep playlist selections between sessions, limit parallel info lookups, and customize the interface with 17 themes and font scaling

## How it works

YT Downloader separates the interface from the download engine. The GUI collects the URL and options, validates the important settings, and sends each job to a background queue. The queue runs yt-dlp with the selected format, subtitle, proxy, cookie, and post-processing options, then reports progress back to the interface.

This design keeps the window responsive while downloads run. If the app is closed with unfinished jobs, those jobs can be restored later instead of being lost.

## Download modes

- **Single video:** paste one video URL, fetch its information if needed, choose a format, and start the download.
- **Playlist:** fetch the playlist, select the items you want, and download them as one queued job.
- **Batch input:** add multiple URLs when you need to queue several videos at once.
- **Audio extraction:** download audio-only output as MP3, M4A, or Opus.
- **Clipboard autofill:** when enabled, a copied YouTube link can fill the empty URL field on startup or when the field receives focus.

## Queue and job control

The queue is the main control center for active work. Each row shows the job title, status, progress bar, downloaded/total size, speed, ETA, playlist position, and output folder.

Jobs can be paused, resumed, retried, cancelled, removed, renamed, held for later, or scheduled. Playlist jobs also show the current item so long downloads are easier to follow. Tick **Add paused** to stage downloads without starting them (they wait On hold until you Start them); while a job has not started yet, its quality and format can still be changed. Removing a playlist job from the queue (or clearing it once finished) also frees its items, so re-adding the same playlist offers them again instead of claiming they are already queued.

For playlist jobs, the **Size** column always shows the current item, while the details under the queue keep the playlist total visible, for example `Downloading item 3 of 10 • Playlist: 1.8 GB / ~5.2 GB`. Fetch Info stays fast by probing only the first usable item: the initial total is estimated from the selected items' durations and that item's size at the chosen quality or exact format (audio-only uses the 192 kbps output rate). Real item sizes replace estimates as downloads start and finish, so the total gets more accurate and never disappears. If there is no basis for an estimate, only downloaded-so-far is shown.

## Scheduling

Use **Schedule...** in the options strip before adding a download, or right-click a queued download (or use its action-bar buttons) to **Schedule... / Reschedule...**, **Start Now**, or **Cancel Schedule**.

- **Start once:** pick a date and time; overdue jobs start when the app is next opened.
- **Daily window:** pick a start and end time, including windows crossing midnight such as 23:00–07:00. Jobs run only inside the window, pause at the end, and resume in the next window.
- Pausing or holding a scheduled job by hand is respected: it will not auto-resume until you Start Now (which clears the schedule) or reschedule it. The parallel-download limit and queue order still apply, and the **When finished** power action waits for scheduled jobs.
- Schedules are saved with unfinished jobs and survive restarts, but the app must stay open or minimized for them to fire. YT Downloader does not wake a sleeping or powered-off computer.

## Formats and post-processing

Before downloading, **Fetch Info** can inspect available formats, subtitles, and playlist entries. This helps you choose quality deliberately instead of relying only on defaults. Pressing **Download** before Fetch Info asks whether to download with the best available quality or fetch the info first. An exact format always wins over the Quality setting; Quality applies when Format is set to Auto.

Post-processing options include audio conversion, subtitle download, thumbnail handling, SponsorBlock actions, filename templates, presets, download archives, and rate limiting. The Settings Tools page keeps yt-dlp updates, ffmpeg installation, Deno installation, and dependency checks together. ffmpeg is used when streams need to be merged or audio needs to be converted.

## Network and access options

Some videos require a signed-in session, age verification, regional access, or a different network route. YT Downloader supports browser cookies, a `cookies.txt` file, and proxy settings for those cases.

Invalid proxy, cookie, and audio settings are rejected early with clear errors instead of silently falling back to unsafe behavior.

## Reliability and safety

The app is designed to fail clearly and recover gracefully:

- Settings and saved jobs are written atomically to reduce corruption risk.
- Sensitive settings and job files use owner-only permissions on POSIX systems.
- Helper downloads for ffmpeg and Deno require SHA-256 verification.
- Pause and cancel requests are checked during post-processing, not only during transfer.
- Download logs are kept per job for troubleshooting.

## Interface

The interface is built for repeated use: a focused URL area, clear download options, a readable queue, per-job details, logs, settings, help content, themes, and font scaling. The goal is to make common downloads fast while keeping advanced controls available when needed.

## Requirements

- Python 3.10 or newer
- Internet access for downloading media and installing dependencies
- ffmpeg for merging streams and converting audio, unless installed from inside the app
- Deno or Node.js 20+ for the best format coverage on current YouTube pages

## Run from source

Clone the repository and install the runtime dependencies:

```bash
git clone https://github.com/mrbarca22/yt_downloader.git
cd yt_downloader
python -m venv .venv
```

Activate the virtual environment:

```bash
# Linux / macOS / WSL
source .venv/bin/activate
```

```powershell
# Windows PowerShell
.venv\Scripts\Activate.ps1
```

Install dependencies and start the app:

```bash
pip install -r requirements.txt
python yt_gui.py
```

## Usage

1. Paste a media URL supported by yt-dlp.
2. Use **Fetch Info** when you want to inspect formats, subtitles, or playlist items before downloading.
3. Choose the output folder, quality, audio mode, subtitles, and any advanced options you need.
4. Start the download and monitor it in the queue.
5. Use the job actions to pause, resume, retry, cancel, rename, or open the destination folder.

For playlists or albums, fetch the list first when you want to select specific items or split the work into smaller jobs. Your ticks are remembered for the next session. For repeated downloads, save your preferred options as a preset.

## Windows executable

PyInstaller does not cross-compile, so the Windows `.exe` must be built on Windows or through a Windows CI runner.

### GitHub Actions

This repository includes a workflow at `.github/workflows/build-windows.yml`.

For a normal build:

1. Open the repository on GitHub.
2. Go to **Actions**.
3. Select **Build Windows executable**.
4. Click **Run workflow** and leave the release tag empty.
5. When the run finishes, download the **YTDownloader-windows** artifact.

The artifact contains `YTDownloader.exe` and `YTDownloader.exe.sha256`.

To publish a GitHub Release, either push a version tag such as `v2.1.0`, or run the workflow manually and enter that tag. The workflow builds the executable on Windows, creates its SHA-256 checksum, and publishes both files on the release with notes taken from `CHANGELOG.md`. Only the release job receives `contents: write` permission; the build job is read-only.

### Local Windows build

On Windows, double-click:

```text
build_windows.bat
```

The script creates a build environment, installs dependencies, and writes the executable to:

```text
dist\YTDownloader.exe
```

Manual build:

```powershell
pip install -r requirements-dev.txt
pyinstaller --noconfirm --clean yt_downloader.spec
```

Python is required to build the executable. After the executable is built, Python is not required to run it.

## Development

Install development dependencies:

```bash
pip install -r requirements-dev.txt
```

Run tests and linting:

```bash
python -m pytest
python -m ruff check .
```

## Project structure

```text
yt_gui.py          Application entry point
main_window.py     Main window and download workflow
widgets.py         Queue table and reusable widgets
dialogs.py         Settings and helper dialogs
dlqueue.py         Download queue and job lifecycle
ytcore.py          yt-dlp integration and dependency helpers
settings.py        Settings, presets storage, and job persistence
theme.py           Themes and stylesheet generation
tests/             Automated tests
```

## Privacy and responsible use

Download only content you have the right to save.

Proxy settings and cookie-related settings are stored in the per-user settings file. On POSIX systems, the app restricts sensitive settings and job files to owner-only permissions. Browser cookies and `cookies.txt` can grant access to a signed-in YouTube session, so treat them like passwords and do not share them.

## Troubleshooting

### YouTube asks for sign-in or bot confirmation

Configure browser cookies or a `cookies.txt` file in **Settings**, then retry the download.

### Merging or audio conversion fails

Use **Install ffmpeg** in the app, or set a custom ffmpeg path in Settings.

### Some formats are missing

Install Deno from the app banner or install Node.js 20+, then fetch the video information again.

### A download is slow or incomplete

Check the in-app log viewer for yt-dlp and ffmpeg messages. Large playlists, throttling, proxy quality, and temporary network issues can affect speed and completion.

## License

YT Downloader is released under the [MIT License](LICENSE).
