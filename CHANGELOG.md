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
- Fixed Format dropdown display: shorter format labels and a popup that widens to fit the longest item instead of truncating it.
- Added a custom app icon (assets/icon.png and assets/icon.ico); the Windows executable and the main window now use it.
- Widened the Audio Format combo so mp3/m4a/opus display fully instead of being clipped.
- Fixed the save-folder picker: the "New Folder" rename editor no longer clips the typed name halfway (the app-wide text-field padding was taller than a file-list row).
- Settings numeric fields (font scale, parallel workers, info lookups, retries, speed limit, aria2c connections) are now fixed drop-down lists instead of spin boxes, and scrolling over them no longer changes their values by accident.
- Fixed playlist selections being lost when the same playlist is re-pasted in another YouTube link form (e.g. a watch?v=...&list=... link after a playlist?list=... link): saved ticks are now keyed by the playlist ID instead of the raw link text.
- Splitting a playlist now survives a restart: items already sent to the queue are remembered and come back greyed out on the next fetch instead of ticked again (closing the playlist card clears the queued marks so the playlist can be picked from scratch).
- Compacted the main page so it scrolls much less: the playlist list is capped at ~5 rows (it scrolls inside itself), page margins/spacing are tighter, and the queue table starts shorter (it still grows with the window).
- The playlist now lives on its own Playlist tab next to the Queue tab (like the original project) instead of stretching the main page: it opens automatically when a playlist is fetched and goes away when it is closed or a single video is fetched. Its ticks, queued marks and split behaviour are unchanged, and its list grows with the window again.
- Options moved onto its own tab next to Queue and Playlist, so the main page no longer scrolls even on short screens: the per-download choices (Quality, Format, Audio Format, Audio Only, Treat as Playlist) stay visible in a slim strip under the URL card, the rest (save folder, Parallel, thumbnails, Advanced) lives on the Options tab, and the overall progress bar sits in a fixed footer that is always visible. The Format combo is narrower (230px) since its popup already widens on its own.
- Reviewed all 13 original themes for contrast and readability: fixed dimmed/empty text, primary-button text on hover/pressed, and near-duplicate themes; also fixed the same empty-text contrast in Ivory Pro and Sapphire Light.
- Removed the last bit of main-page scrolling on short screens: the tab area now takes the leftover room instead of demanding its full preferred height (so the page only scrolls when the window cannot even fit the minimums), the page margins/spacing are a touch tighter, and the queue table starts 10px shorter. Measured with the ffmpeg warning banner showing, the page fits at 1366x768 both empty (697px of 712px) and with a playlist open (681px of 712px).
- Pressing Download before Fetch Info now asks first: download with the best available quality, or fetch the info so quality and format can be picked. No question appears for audio-only downloads (no quality to pick) or when Add paused is ticked (the choice can still be made before it starts).
- Added an "Add paused" option in the strip: new downloads wait in the queue as Skipped instead of starting right away, and Unskip starts them. The choice is remembered between sessions, and quality/format can still be changed while a job has not started.
- The Quality and Format tooltips now explain their relationship: an exact format wins over Quality, and Quality applies only when Format is set to Auto.
