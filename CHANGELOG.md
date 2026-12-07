# Changelog

## Unreleased

- Hardened settings validation for audio format, naming preset, and cookie browser choices.
- Restricted settings, jobs, presets, and log files to owner-only permissions on POSIX systems.
- Made proxy handling fail closed when a proxy URL is malformed or unsupported.
- Required configured SHA-256 checksums for downloaded helper binaries.
- Made download output snapshots thread-safe.
- Added postprocessor cancellation checks for pause/cancel between postprocessing steps.
- Avoided an extra dependency check when starting a yt-dlp update.
- Added release documentation and a PyInstaller spec for Windows builds.
- Polished the main layout, labels, tooltips, empty state, focus styles, and primary-button contrast across themes.
- Made clipboard URL autofill run on startup and when the URL field receives focus, and enabled it by default.
- Added a Size column to the download queue showing downloaded / total size for each item.
- Added a one-click Windows build script and a GitHub Actions workflow for producing `YTDownloader.exe`.
- Rewrote the README with structured installation, usage, build, development, privacy, and troubleshooting sections.
- Expanded the README functional descriptions for download modes, queue control, formats, network options, reliability, and interface behavior.
- Fixed Deno checksum parsing for Windows PowerShell-style `.sha256sum` files.
- Added broader yt-dlp site support with extractor display and generic playlist/album detection.
- Added exact-format selection after Fetch Info and in per-job options.
- Playlist selections now persist between sessions.
- Added a separate Fetch Info concurrency limit and a unified Tools updater for yt-dlp, ffmpeg, and Deno.
- Renamed held downloads to clearer Skip/Unskip actions.
- Added Graphite Pro, Emerald Studio, Ivory Pro, and Sapphire Light themes.
