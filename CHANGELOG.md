# Changelog

## Unreleased

## 2.1.2 - 2026-12-19

- Schedule times now have separate hour and minute boxes, each with its own steppers, plus an AM/PM selector — no need to click the hour or minute section before adjusting it. Applies to the one-off start time and both daily-window times.
- The selected radio button in the Schedule dialog is now clearly visible in every theme.

## 2.1.1 - 2026-12-19

- The Schedule dialog's one-off mode now has separate **Date** and **Time** boxes: pick the date from the calendar popup and set the time with its own stepper box instead of typing it into a combined date/time field. Date/time and radio-button text are now styled consistently across all themes.

## 2.1.0 - 2026-12-19

- Playlist jobs now keep a downloaded / estimated-total size in the details under the queue (for example `Playlist: 1.8 GB / ~5.2 GB`) while the Size column stays current-item only. Fetch Info stays fast: the initial total is estimated from the selected items' durations and the one probed item at the chosen quality/format (192 kbps output for audio-only), then refined with real item sizes as downloads start and finish. The estimate survives restarts and is recalculated or dropped when quality/format/audio changes.
- Added full download scheduling: start once at a date/time, or download only inside a repeating daily window (including windows crossing midnight such as 23:00–07:00). Scheduled jobs pause at the window end and resume in the next window; manual pause/hold is respected, Start Now clears the schedule, and schedules survive restarts. The app must stay open or minimized for schedules to fire.
- The Windows build workflow can now publish a GitHub Release with `YTDownloader.exe` plus a SHA-256 checksum when a `v*` tag is pushed or a release tag is entered on manual dispatch; artifact-only builds remain available.

### Earlier unreleased work included in this release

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
- Removing a playlist job from the queue (or clearing it once finished) now frees the playlist items it covered, so re-adding the same playlist offers them again instead of claiming they are already queued. Jobs queued from the playlist card remember their exact items; older jobs fall back to their yt-dlp items spec. Closing the playlist card still clears all its queued marks at once.
- Held downloads are now labelled "On hold" instead of "Skipped", and the action to start one is "Start" instead of "Unskip" (holding one is "Hold" instead of "Skip"), so a staged download no longer reads as a failed one.
- Selected queue rows now use a readable text colour on every theme: light themes get dark text on the pale selection tint instead of white, and nordic (whose dark on-accent was unreadable on its teal tint) gets light text.
- In a normal (non-maximized) window the URL card is compact: the "Video or playlist" label sits next to the link field and the thumbnail preview shrinks to 96x54, so the page fits without scrolling. Maximized windows keep the roomy layout unchanged.
- The Quality and Format tooltips now explain their relationship: an exact format wins over Quality, and Quality applies only when Format is set to Auto.
