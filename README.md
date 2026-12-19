<div align="center">

<img src="assets/icon.png" alt="YT Downloader icon" width="96">

# YT Downloader

**A polished desktop downloader for videos, playlists, albums, and audio — powered by yt-dlp.**

Queue, schedule, and fine-tune every download from a clean graphical interface,<br>
with exact format control, subtitles, SponsorBlock, and 17 themes.

[![Latest release](https://img.shields.io/github/v/release/mrbarca22/yt_downloader?label=release&color=2ea44f)](https://github.com/mrbarca22/yt_downloader/releases/latest)
[![Downloads](https://img.shields.io/github/downloads/mrbarca22/yt_downloader/total?color=blue)](https://github.com/mrbarca22/yt_downloader/releases)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![PySide6](https://img.shields.io/badge/UI-PySide6-41cd52)](https://doc.qt.io/qtforpython-6/)
[![yt-dlp](https://img.shields.io/badge/engine-yt--dlp-red)](https://github.com/yt-dlp/yt-dlp)
[![Windows build](https://github.com/mrbarca22/yt_downloader/actions/workflows/build-windows.yml/badge.svg)](https://github.com/mrbarca22/yt_downloader/actions/workflows/build-windows.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

[**⬇ Download for Windows**](https://github.com/mrbarca22/yt_downloader/releases/latest/download/YTDownloader.exe) · [Feature tour](#feature-tour) · [Run from source](#run-from-source) · [Releases](#releases) · [Troubleshooting](#troubleshooting)

</div>

---

## Download

**Windows:** download [`YTDownloader.exe`](https://github.com/mrbarca22/yt_downloader/releases/latest/download/YTDownloader.exe) from the [latest release](https://github.com/mrbarca22/yt_downloader/releases/latest) and run it — Python is not required.

The executable is not code-signed, so Windows SmartScreen may warn before the first run. You can verify the download against the `YTDownloader.exe.sha256` checksum published with each release.

![YT Downloader main window with a running playlist, a scheduled download, and the estimated playlist total](docs/screenshots/main-window.png)

*The download queue: a playlist downloading item 3 of 10, a scheduled nightly job, a completed job, and one on hold.*

- Every job shows status, progress, downloaded/total size, speed, ETA, and playlist position. Pause, resume, retry, cancel, rename, hold, split a playlist into separate jobs, or open the output folder from the action bar or right-click menu.
- For playlists, the **Size** column always shows the current item, while the details under the queue keep the playlist total visible (`Playlist: 1.7 GB / ~5.3 GB`). The total starts as an estimate from the selected items' durations and gets more accurate as real item sizes arrive — it never disappears mid-download.
- Tick **Add paused** to stage downloads On hold and start them later, set how many downloads run in parallel, and optionally shut down/sleep when everything finishes. Unfinished jobs are restored next time you open the app.

## Highlights

| | |
|---|---|
| 🎬 **Any yt-dlp site** | Single videos, playlists, albums, batches, and hand-picked playlist items |
| 🗂 **Real queue** | Pause, resume, retry, cancel, hold, rename, split playlists, restore after restart |
| 📊 **Honest sizes** | Per-item progress, speed, ETA, and an estimated playlist total that refines as items land |
| 🎚 **Exact formats** | Quality cap or an exact format (codec, container, size) after Fetch Info; audio as MP3 / M4A / Opus |
| 💬 **Subtitles & covers** | Any offered subtitle language incl. auto-captions; thumbnails saved or embedded |
| ⏰ **Scheduling** | One-off start times or a repeating daily window, even across midnight |
| 🚫 **SponsorBlock** | Remove or chapter-mark sponsor / intro / outro segments |
| 🌐 **Proxy & cookies** | HTTP/SOCKS5 proxy, browser cookies or `cookies.txt`, download archive, rate limits |
| ⚡ **aria2c & helpers** | Multi-connection transfers; in-app ffmpeg/Deno install with SHA-256 verification |
| 🎨 **17 themes** | Dark and light themes, font scaling, presets, clipboard autofill |

## Feature tour

### Pick exactly the playlist items you want

![Playlist tab with ticked items, durations, a range field, and two items already queued](docs/screenshots/playlist-selection.png)

*Fetch Info on a playlist opens the Playlist tab: 5 of 10 items ticked, 2 already queued.*

- Tick items individually, type a range like `3-5,7-8`, filter by title, or use Select All / None / Invert. The header shows how many are selected and their total duration, and **Export...** saves or copies the selected URLs/titles.
- Your ticks are remembered for the next session. Items already sent to the queue grey out with `✓ queued` so they can't be queued twice; closing the playlist card resets those marks so you can pick from scratch.
- **Queue Selected** adds the ticked items as one playlist job. Fetch Info stays fast by probing only the first usable item, so quality/format sizes come from that item.

### Quality, exact format, audio, and subtitles

![Quality and subtitles dialog with an exact 1080p format selected over a 720p quality cap and English/Persian subtitles ticked](docs/screenshots/job-options.png)

*Per-job options: quality cap, exact format with size, audio-only output, and subtitle languages.*

- **Fetch Info** fills in the real qualities and exact formats (codec, container, approximate size) for that link. **Quality** is a maximum height; **Format: Auto** follows it, but picking an exact format always wins — above, Quality says 720p yet the exact 1080p format is what will download.
- The same dialog opens for a queued job (**Quality / Subtitles...**) while it is waiting, paused, held, or scheduled, so you can change your mind without re-adding it. A running job just needs pausing first.
- **Audio only** extracts MP3, M4A, or Opus instead of video. Tick any subtitle languages the site offers, including auto-generated captions; English/Persian defaults, thumbnail saving/embedding, and extra languages live in **Settings → General**.

### Schedule downloads for later

![Schedule dialog with separate date, hour, minute, and AM/PM boxes for a one-off start, and a daily 2:00 AM–7:00 AM window below](docs/screenshots/schedule-dialog.png)

*Start once at a date and time — separate calendar, hour, minute, and AM/PM boxes, each with its own steppers — or only inside a repeating daily window such as 2:00 AM–7:00 AM.*

- Use **Schedule...** before adding a download, or schedule/reschedule a queued job from its right-click menu or action bar. Daily windows may cross midnight (11:00 PM–7:00 AM): jobs pause at the end of the window and resume in the next one.
- Overdue one-off jobs and in-window daily jobs start when the app is next opened. Pausing or holding a scheduled job by hand is respected — it will not auto-resume until you **Start Now** (which clears the schedule) or reschedule it.
- The app must stay open or minimized for schedules to fire; YT Downloader does not wake a sleeping or powered-off computer.

### Cookies, duplicates, and SponsorBlock

![Settings Cookies and Filters tab with browser cookies, download archive, and SponsorBlock categories](docs/screenshots/settings-cookies-filters.png)

*Settings → Cookies & Filters: sign-in cookies, skip-already-downloaded archive, and SponsorBlock.*

- For sign-in checks or age-restricted videos, use cookies from your browser or a `cookies.txt` file (the file wins if both are set). Treat cookie files like passwords and never share them.
- The download archive remembers finished video IDs, so re-running a playlist skips what you already have.
- SponsorBlock can remove sponsor/intro/outro and other segments from the file, or only mark them as chapters — pick the categories you care about.
- **Settings → Presets** saves named snapshots of your download settings (folder, subtitles, naming, SponsorBlock, …) for one-click recall; theme, proxy, and cookies are deliberately not part of a preset.

### Network: proxy, retries, and aria2c

![Settings Network tab with resume, retries, proxy field, speed limit, and aria2c connections](docs/screenshots/settings-network.png)

*Settings → Network: resume partial downloads, retry counts, HTTP/SOCKS5 proxy, speed limit, and aria2c.*

- Route only this app through an HTTP or SOCKS5 proxy (for example a local v2rayN/Nekoray/Clash port); leave it blank for a direct connection. Invalid proxy/cookie settings are rejected with a clear error instead of silently falling back.
- Partial downloads resume where they left off, with separate retry counts for downloads and fragments, plus an optional speed limit.
- If aria2c is installed, transfers can use multiple connections. **Settings → Tools** keeps yt-dlp updates, ffmpeg/Deno installation (SHA-256 verified), and dependency checks in one place, and **Settings → Naming** controls filename templates, playlist numbering, and per-playlist folders.

### Themes and everyday touches

![Four of the built-in themes: Graphite Pro, Ivory Pro, Emerald Studio, and Sapphire Light](docs/screenshots/themes.png)

*Four of the 17 built-in themes, dark and light.*

- Pick from 17 themes and scale the font with the **A- / A+** buttons (or in Settings, with live preview) — the layout stays readable from a small window to maximized.
- **Batch...** queues many URLs at once, and optional clipboard autofill puts a copied link into the empty URL box when the window is focused — it never starts a download by itself.
- Pressing **Download** before Fetch Info asks whether to grab the best available quality or fetch info first, so you never download the wrong format by accident.

<details>
<summary><strong>More screenshots</strong> — Options tab, batch import, presets, naming, tools, and general settings</summary>

### Options tab

![Options tab with save folder, parallel downloads, and thumbnail choices](docs/screenshots/options-tab.png)

*The Options tab: where downloads go, how many run at once, and thumbnail handling.*

Set the save folder (with quick drive shortcuts on Windows/WSL), the parallel-download limit, and whether thumbnails are saved or embedded. The **Advanced** sub-tab adds playlist item ranges, a custom file name, trim/clip times, and subtitle/SponsorBlock toggles for the next download.

### Batch import

![Batch import dialog with several sample URLs and a live URL count](docs/screenshots/batch-import.png)

*Batch... queues many links in one go.*

Paste one URL per line or load a `.txt` file; blank lines, comments, and duplicates are ignored, and the counter shows how many valid links will be queued with the current quality/format options.

### Settings → Presets

![Settings Presets tab with saved preset names and Load, Update, New, Rename, Delete buttons](docs/screenshots/settings-presets.png)

*Named snapshots of your download settings.*

Save setups like "Course downloads" or "Music (MP3)" and recall them in one click. A preset covers folder, formats, subtitles, naming, and SponsorBlock — theme, font size, proxy, and cookies are deliberately left out.

### Settings → Naming

![Settings Naming tab with channel-title naming, playlist numbering, prefix, custom template tokens, and a live preview](docs/screenshots/settings-naming.png)

*Filename templates with a live preview.*

Choose a naming style (title, channel–title, date–title, or a custom yt-dlp template built from token buttons), playlist numbering, per-playlist folders, and a prefix/suffix — the preview shows the exact result before you save.

### Settings → Tools

![Settings Tools tab with yt-dlp update, dependency check, ffmpeg and Deno install buttons, and tool status](docs/screenshots/settings-tools.png)

*Keep the engine and helpers up to date from inside the app.*

Update yt-dlp, check dependencies, install ffmpeg/Deno (SHA-256 verified), view the app log, or point the app at a custom ffmpeg path if automatic detection misses it.

### Settings → General

![Settings General tab with theme, font scale, default folder, parallel workers, audio format, and subtitle defaults](docs/screenshots/settings-general.png)

*Appearance and everyday defaults.*

Pick the theme and font scale with live preview, set the default folder, parallel workers and Fetch Info lookups, the default audio format, subtitle languages, thumbnail defaults, and clipboard autofill.

</details>

## How it works

```mermaid
flowchart LR
    UI["🖥 PySide6 interface<br/>URL · options · queue"] --> Q["🗂 Download queue<br/>jobs · schedule · restore"]
    Q --> CORE["⚙ ytcore<br/>yt-dlp integration"]
    CORE --> YT["🌐 yt-dlp<br/>formats · subtitles · SponsorBlock"]
    YT --> FF["🎞 ffmpeg<br/>merge · audio · thumbnails"]
    FF --> OUT["📁 Your files"]
    Q -. "progress · speed · ETA" .-> UI
```

YT Downloader separates the interface from the download engine. The GUI collects the URL and options, validates the important settings, and sends each job to a background queue. The queue runs yt-dlp with the selected format, subtitle, proxy, cookie, and post-processing options, then reports progress back to the interface. The window stays responsive while downloads run, and unfinished jobs can be restored after a restart instead of being lost.

## Reliability and safety

- Settings and saved jobs are written atomically to reduce corruption risk.
- Sensitive settings and job files use owner-only permissions on POSIX systems.
- Helper downloads for ffmpeg and Deno require SHA-256 verification.
- Pause and cancel requests are checked during post-processing, not only during transfer.
- Download logs are kept per job for troubleshooting.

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

## Releases

Every release ships a ready-to-run Windows executable plus its SHA-256 checksum — no Python needed:

| File | What it is |
|---|---|
| [`YTDownloader.exe`](https://github.com/mrbarca22/yt_downloader/releases/latest/download/YTDownloader.exe) | The app, built on Windows by GitHub Actions |
| `YTDownloader.exe.sha256` | Checksum to verify your download |

See the [latest release](https://github.com/mrbarca22/yt_downloader/releases/latest) for notes, or the full [release history](https://github.com/mrbarca22/yt_downloader/releases) and [CHANGELOG.md](CHANGELOG.md).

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

---

<div align="center">

Built with [PySide6](https://doc.qt.io/qtforpython-6/) and [yt-dlp](https://github.com/yt-dlp/yt-dlp) · [MIT License](LICENSE)

</div>
