"""Settings persistence, validation and logging setup (Qt-free so it is unit-testable)."""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

APP_DIR_NAME = "yt_downloader_gui"
_LEGACY_SETTINGS_FILE = Path.home() / ".config" / APP_DIR_NAME / "settings.json"


def _config_dir() -> Path:
    """Per-user config dir following each platform's convention (no Qt dependency)."""
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP_DIR_NAME


SETTINGS_FILE = _config_dir() / "settings.json"
PLAYLIST_SELECTIONS_FILE = SETTINGS_FILE.parent / "playlist_selections.json"
LOG_FILE = SETTINGS_FILE.parent / "app.log"
DEFAULT_OUTPUT_DIR = str(Path.home() / "Downloads" / "YTDownloader")

# SponsorBlock segment categories yt-dlp understands (the first five are the default selection).
SPONSORBLOCK_CATEGORIES = (
    "sponsor", "selfpromo", "interaction", "intro", "outro", "preview", "filler", "music_offtopic",
)
DEFAULT_SPONSORBLOCK_CATEGORIES = "sponsor,selfpromo,interaction,intro,outro"

log = logging.getLogger("ytdl.settings")


def _restrict_file_permissions(path: Path) -> None:
    """Best-effort private permissions for files that may hold local paths or proxy settings."""
    if os.name == "posix":
        try:
            path.chmod(0o600)
        except OSError:
            pass


def atomic_write_private_text(path: Path, text: str) -> None:
    """Atomically write text and, on POSIX, keep the result readable only by the owner."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        _restrict_file_permissions(tmp)
        os.replace(tmp, path)
        _restrict_file_permissions(path)
    except OSError:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def setup_logging() -> None:
    """Log to a rotating file in the config dir (and stderr when not frozen)."""
    root = logging.getLogger("ytdl")
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        fh = logging.handlers.RotatingFileHandler(
            LOG_FILE, maxBytes=512_000, backupCount=2, encoding="utf-8"
        )
        fh.setFormatter(fmt)
        root.addHandler(fh)
        _restrict_file_permissions(LOG_FILE)
    except OSError:
        pass
    if not getattr(sys, "frozen", False):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        root.addHandler(sh)
    install_crash_hooks()


def _handle_uncaught_exception(exc_type, exc_value, exc_tb) -> None:
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_tb)
        return
    logging.getLogger("ytdl.crash").critical(
        "Uncaught exception", exc_info=(exc_type, exc_value, exc_tb)
    )
    sys.__excepthook__(exc_type, exc_value, exc_tb)


def _handle_thread_exception(args: threading.ExceptHookArgs) -> None:
    if args.exc_type is not None and issubclass(args.exc_type, SystemExit):
        return
    tname = args.thread.name if args.thread else "unknown"
    logging.getLogger("ytdl.crash").critical(
        "Uncaught exception in thread %s",
        tname,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )


def install_crash_hooks() -> None:
    """Capture uncaught main-thread and worker-thread exceptions into app.log."""
    sys.excepthook = _handle_uncaught_exception
    threading.excepthook = _handle_thread_exception


def default_settings() -> dict:
    """The single source of truth for every setting key and its default value."""
    return {
        "theme": "dark",
        "output_dir": DEFAULT_OUTPUT_DIR,
        "workers": 3,
        "fetch_workers": 2,
        "font_scale": 0,
        "audio_only": False,
        "add_paused": False,  # stage new downloads paused (Skipped) instead of starting them
        "audio_format": "mp3",
        "save_thumbnail": True,
        "embed_thumbnail": False,
        "subtitles_en": False,
        "subtitles_fa": False,
        "auto_subtitles": True,
        "extra_sub_langs": "",
        "continuedl": True,
        "retries": 10,
        "fragment_retries": 10,
        "proxy": "",
        "naming_preset": "default",
        "filename_prefix": "",
        "filename_suffix": "",
        "custom_template": "",
        "cookies_from_browser": "none",
        "cookies_file": "",
        "ffmpeg_path": "",  # optional: ffmpeg executable (or its folder); blank = ./bin, then PATH
        "use_archive": False,
        "archive_file": str(SETTINGS_FILE.parent / "download_archive.txt"),
        "ratelimit_kbps": 0,
        "sponsorblock_remove": False,
        "sponsorblock_action": "remove",  # "remove" the segments, or only "mark" them as chapters
        "sponsorblock_categories": DEFAULT_SPONSORBLOCK_CATEGORIES,
        "clipboard_autofill": True,  # fill the empty URL box from a copied link on startup/focus
        "playlist_index_pad": "2",  # "2" -> 01, "auto" -> as many digits as the playlist needs, "off" -> 1
        "playlist_subfolder": True,  # put playlist videos in a folder named after the playlist
        "no_mtime": False,  # keep the download date instead of the video's upload date
        "use_aria2c": False,  # let aria2c do the transfers (multi-connection); needs aria2c on PATH
        "aria2c_connections": 6,  # connections per server (aria2c -x / -s)
    }


def load_settings() -> dict:
    defaults = default_settings()
    data: object = None
    for candidate in (SETTINGS_FILE, _LEGACY_SETTINGS_FILE):
        try:
            if candidate.is_file():
                data = json.loads(candidate.read_text(encoding="utf-8"))
                break
        except (OSError, ValueError) as exc:
            log.warning("Could not read settings %s: %s", candidate, exc)
    if isinstance(data, dict):
        defaults.update({k: v for k, v in data.items() if k in defaults})
        # Migrate legacy single "subtitles" + "sub_langs" keys when new keys are absent.
        if (
            data.get("subtitles") is True
            and "subtitles_en" not in data
            and "subtitles_fa" not in data
        ):
            legacy_langs = [
                x.strip().lower()
                for x in str(data.get("sub_langs", "en,fa")).split(",")
                if x.strip()
            ]
            defaults["subtitles_en"] = "en" in legacy_langs
            defaults["subtitles_fa"] = "fa" in legacy_langs
    return _validate_settings(defaults)


def _as_int(value: object, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _as_bool(value: object, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def _as_str(value: object, default: str) -> str:
    return value if isinstance(value, str) else default


# Keys with a specific range or allowed set; every other key is coerced by its default's type.
_INT_RANGES: dict[str, tuple[int, int]] = {
    "workers": (1, 8),
    "fetch_workers": (1, 6),
    "font_scale": (-2, 6),
    "retries": (0, 25),
    "fragment_retries": (0, 25),
    "ratelimit_kbps": (0, 10_000_000),
    "aria2c_connections": (1, 16),
}
_CHOICES: dict[str, tuple[str, ...]] = {
    "theme": (
        "dark", "light", "slate_mist", "stone_paper", "sage_ash", "cloud_violet",
        "midnight", "aurora", "nordic", "cyberpunk", "ocean", "forest", "rose",
        "graphite_pro", "emerald_studio", "ivory_pro", "sapphire_light",
    ),
    "audio_format": ("mp3", "m4a", "opus"),
    "naming_preset": ("default", "channel_title", "date_title", "custom"),
    "cookies_from_browser": ("none", "chrome", "firefox", "edge", "brave", "opera", "chromium"),
    "sponsorblock_action": ("remove", "mark"),
    "playlist_index_pad": ("2", "auto", "off"),
}
# String settings that fall back to their default when blank.
_NONBLANK_STR = ("output_dir", "archive_file", "audio_format", "naming_preset", "cookies_from_browser")


def _validate_settings(d: dict) -> dict:
    """Coerce every value to the right type/range so a hand-edited file can't crash the app."""
    defaults = default_settings()
    out: dict = {}
    for key, default in defaults.items():
        value = d.get(key, default)
        if key in _CHOICES:
            candidate = value.strip().lower() if isinstance(value, str) else value
            out[key] = candidate if candidate in _CHOICES[key] else default
        elif key in _INT_RANGES:
            lo, hi = _INT_RANGES[key]
            out[key] = _as_int(value, default, lo, hi)
        elif isinstance(default, bool):
            out[key] = _as_bool(value, default)
        else:
            text = _as_str(value, "")
            out[key] = text if text.strip() or key not in _NONBLANK_STR else default
    out["sponsorblock_categories"] = normalize_sponsorblock_categories(out["sponsorblock_categories"])
    return out


def normalize_sponsorblock_categories(value: object) -> str:
    """Comma list of known categories in a fixed order; falls back to the default when none are valid."""
    wanted = {c.strip().lower() for c in str(value or "").split(",")}
    kept = [c for c in SPONSORBLOCK_CATEGORIES if c in wanted]
    return ",".join(kept) if kept else DEFAULT_SPONSORBLOCK_CATEGORIES


def jobs_file() -> Path:
    return SETTINGS_FILE.parent / "jobs.json"


def save_jobs(jobs: list[dict]) -> None:
    """Persist unfinished downloads (atomic write); an empty list removes the file."""
    path = jobs_file()
    try:
        if not jobs:
            path.unlink(missing_ok=True)
            return
        atomic_write_private_text(
            path, json.dumps(jobs, indent=1, ensure_ascii=False, default=str)
        )
    except OSError as exc:
        log.error("Could not save unfinished jobs to %s: %s", path, exc)


def load_jobs() -> list[dict]:
    """Read back saved unfinished downloads; anything malformed is ignored."""
    try:
        raw = json.loads(jobs_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    return [j for j in raw if isinstance(j, dict) and isinstance(j.get("url"), str) and j["url"]]


def _clean_indices(raw) -> list[int]:
    if not isinstance(raw, list):
        return []
    return sorted({int(i) for i in raw if isinstance(i, int) and i > 0})


def _load_playlist_selections() -> dict[str, dict[str, list[int]]]:
    """Saved playlist state per key: {"selected": [...], "queued": [...]}.

    Entries written before queued items were tracked are plain lists and
    read back as selections with nothing queued.
    """
    try:
        raw = json.loads(PLAYLIST_SELECTIONS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, dict[str, list[int]]] = {}
    for url, entry in raw.items():
        if not isinstance(url, str):
            continue
        if isinstance(entry, list):
            out[url] = {"selected": _clean_indices(entry), "queued": []}
        elif isinstance(entry, dict):
            out[url] = {
                "selected": _clean_indices(entry.get("selected")),
                "queued": _clean_indices(entry.get("queued")),
            }
    return out


def _write_playlist_selections(data: dict[str, dict[str, list[int]]]) -> None:
    try:
        atomic_write_private_text(
            PLAYLIST_SELECTIONS_FILE, json.dumps(data, indent=1, ensure_ascii=False)
        )
    except OSError as exc:
        log.warning("Could not save playlist selection: %s", exc)


def _playlist_key(url: str) -> str:
    """Stable key for a playlist's saved ticks.

    YouTube serves the same playlist under several link forms
    (playlist?list=..., watch?v=...&list=..., music.youtube.com, ...),
    so the raw link text must not be the key: re-pasting the same
    playlist in another form would otherwise look brand new and its
    saved ticks would be lost. The playlist's `list` id is the key
    when the URL has one; anything without it keeps the plain URL.
    """
    text = (url or "").strip()
    try:
        list_ids = parse_qs(urlsplit(text).query).get("list") or []
    except ValueError:
        list_ids = []
    if list_ids and list_ids[0]:
        return f"playlist:{list_ids[0]}"
    return text


def load_playlist_state(url: str, total: int) -> tuple[list[int], list[int]] | None:
    """Saved state for `url`: (1-based ticked indices, 1-based already-queued indices).

    Returns None when this playlist was never customised. Queued items are
    never also ticked: they were already sent to the queue, so on the next
    fetch they come back greyed out instead of checked.
    """
    data = _load_playlist_selections()
    entry = data.get(_playlist_key(url))
    if entry is None:
        # Selections saved before the playlist-id key existed.
        entry = data.get((url or "").strip())
    if entry is None:
        return None
    queued = [i for i in entry["queued"] if i <= total]
    selected = [i for i in entry["selected"] if i <= total and i not in set(queued)]
    return selected, queued


def load_playlist_selection(url: str, total: int) -> list[int] | None:
    """Saved 1-based playlist ticks for `url`, or None when this playlist was never customised."""
    state = load_playlist_state(url, total)
    return None if state is None else state[0]


def save_playlist_selection(url: str, indices: list[int], queued: list[int] = ()) -> None:
    """Remember playlist ticks (and which items are already queued) between sessions.

    Best effort; never blocks the GUI. Queued items are stored alongside the
    ticks so splitting a playlist across sessions keeps working: on the next
    fetch they come back greyed out instead of ticked again.
    """
    key = _playlist_key(url)
    if not key:
        return
    queued_clean = {int(i) for i in queued if int(i) > 0}
    # A queued item is never also ticked, even if the caller passes it in both.
    selected_clean = {int(i) for i in indices if int(i) > 0} - queued_clean
    data = _load_playlist_selections()
    data[key] = {"selected": sorted(selected_clean), "queued": sorted(queued_clean)}
    # Drop the old raw-URL entry for this same playlist, if one exists.
    raw_key = (url or "").strip()
    if raw_key != key:
        data.pop(raw_key, None)
    _write_playlist_selections(data)


def clear_playlist_queued(url: str) -> None:
    """Forget which items of `url` were already queued (closing the playlist card).

    The tick selection is kept; only the greyed-out marks go away, so the
    playlist can be picked from scratch on the next fetch.
    """
    key = _playlist_key(url)
    if not key:
        return
    data = _load_playlist_selections()
    entry = data.get(key) or data.get((url or "").strip())
    if entry is None or not entry["queued"]:
        return
    entry["queued"] = []
    _write_playlist_selections(data)


def unmark_playlist_queued(url: str, indices) -> None:
    """Forget that `indices` of `url` were already queued (their job left the queue).

    Only the greyed-out marks for those items go away; the tick selection and
    the marks of items that are still queued are kept, so the playlist can be
    picked from scratch for exactly the freed items on the next fetch.
    """
    key = _playlist_key(url)
    if not key:
        return
    wanted = {int(i) for i in indices if int(i) > 0}
    if not wanted:
        return
    data = _load_playlist_selections()
    entry = data.get(key) or data.get((url or "").strip())
    if entry is None or not entry["queued"]:
        return
    entry["queued"] = [i for i in entry["queued"] if i not in wanted]
    _write_playlist_selections(data)


def clear_archive_file(path: str | os.PathLike) -> None:
    """Delete the download-archive file (a missing file is fine). Raises OSError on failure."""
    Path(path).unlink(missing_ok=True)


def save_settings(data: dict) -> None:
    """Write atomically (temp file + replace) so a crash can't leave a truncated file."""
    try:
        atomic_write_private_text(
            SETTINGS_FILE, json.dumps(data, indent=2, ensure_ascii=False)
        )
    except OSError as exc:
        log.error("Could not save settings to %s: %s", SETTINGS_FILE, exc)


validate_settings = _validate_settings
