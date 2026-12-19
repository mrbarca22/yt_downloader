"""
ytcore - Core download & dependency logic for YT Downloader (no CLI / no GUI).
Supports local portable ffmpeg/ffprobe installation in ./bin next to the app
or frozen executable, plus network resilience options (resume & retries).
"""
from __future__ import annotations

import functools
import hashlib
import importlib.metadata
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.parse
import urllib.request
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import yt_dlp

log = logging.getLogger("ytdl.core")

# yt-dlp ships frequent site fixes; warn when the installed release is older than this.
YTDLP_MAX_AGE_DAYS = 60

# Seconds to wait for `pip install --upgrade yt-dlp` before giving up.
PIP_UPDATE_TIMEOUT = 300

ProgressHook = Callable[[dict[str, Any]], None]


def app_base_dir() -> Path:
    """Return directory containing the script or frozen executable (PyInstaller-safe)."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


LOCAL_BIN_DIR = app_base_dir() / "bin"

# Pin to a specific yt-dlp/FFmpeg-Builds release tag (e.g. "autobuild-2026-11-30-12-55")
# or keep "latest" to pull the current release and verify against its checksums.sha256.
FFMPEG_RELEASE_TAG = "latest"
_GH_FFMPEG_BASE = f"https://github.com/yt-dlp/FFmpeg-Builds/releases/download/{FFMPEG_RELEASE_TAG}"


@dataclass(frozen=True)
class FfmpegSpec:
    url: str
    kind: str  # "tar.xz" | "zip"
    sha256: str | None = None
    checksum_url: str | None = None
    checksum_filename: str | None = None


FFMPEG_SPECS: dict[tuple[str, str], FfmpegSpec] = {
    ("linux", "x86_64"): FfmpegSpec(
        url=f"{_GH_FFMPEG_BASE}/ffmpeg-master-latest-linux64-gpl.tar.xz",
        kind="tar.xz",
        checksum_url=f"{_GH_FFMPEG_BASE}/checksums.sha256",
        checksum_filename="ffmpeg-master-latest-linux64-gpl.tar.xz",
    ),
    ("linux", "aarch64"): FfmpegSpec(
        url=f"{_GH_FFMPEG_BASE}/ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
        kind="tar.xz",
        checksum_url=f"{_GH_FFMPEG_BASE}/checksums.sha256",
        checksum_filename="ffmpeg-master-latest-linuxarm64-gpl.tar.xz",
    ),
    ("win32", "x86_64"): FfmpegSpec(
        url=f"{_GH_FFMPEG_BASE}/ffmpeg-master-latest-win64-gpl.zip",
        kind="zip",
        checksum_url=f"{_GH_FFMPEG_BASE}/checksums.sha256",
        checksum_filename="ffmpeg-master-latest-win64-gpl.zip",
    ),
    ("darwin", "x86_64"): FfmpegSpec(
        url="https://evermeet.cx/ffmpeg/getrelease/zip",
        kind="zip",
        checksum_url="https://evermeet.cx/ffmpeg/getrelease/zip.sha256",
    ),
    ("darwin", "aarch64"): FfmpegSpec(
        url="https://evermeet.cx/ffmpeg/getrelease/zip",
        kind="zip",
        checksum_url="https://evermeet.cx/ffmpeg/getrelease/zip.sha256",
    ),
}


# evermeet.cx ships ffmpeg and ffprobe as separate zips; yt-dlp needs ffprobe for audio
# extraction and several postprocessors, so macOS fetches it as an extra, non-fatal step.
FFPROBE_EXTRA_SPECS: dict[tuple[str, str], FfmpegSpec] = {
    ("darwin", arch): FfmpegSpec(
        url="https://evermeet.cx/ffmpeg/getrelease/ffprobe/zip",
        kind="zip",
        checksum_url="https://evermeet.cx/ffmpeg/getrelease/ffprobe/zip.sha256",
    )
    for arch in ("x86_64", "aarch64")
}


@dataclass(frozen=True)
class Quality:
    height: int
    fps: int | None = None
    filesize: int | None = None

    @property
    def label(self) -> str:
        if self.fps and self.fps > 30:
            return f"{self.height}p{self.fps}"
        return f"{self.height}p"


@dataclass(frozen=True)
class FormatOption:
    format_id: str
    ext: str = ""
    height: int | None = None
    fps: int | None = None
    vcodec: str = ""
    acodec: str = ""
    filesize: int | None = None
    note: str = ""
    has_audio: bool = False

    @property
    def selector(self) -> str:
        """yt-dlp format selector for this exact format (video-only formats get best audio merged)."""
        return self.format_id if self.has_audio else f"{self.format_id}+bestaudio/best"

    @property
    def label(self) -> str:
        parts: list[str] = []
        if self.height:
            parts.append(f"{self.height}p{self.fps}" if self.fps and self.fps > 30 else f"{self.height}p")
        if self.ext:
            parts.append(self.ext.upper())
        if self.vcodec and self.vcodec != "none":
            parts.append(self.vcodec.split(".")[0])
        if self.has_audio:
            parts.append("audio")
        if self.note:
            # Long notes (e.g. "Premium", HDR descriptions) made dropdown
            # items overflow and get elided; keep only short, new info.
            joined = " · ".join(parts).lower()
            if len(self.note) <= 12 and self.note.lower() not in joined:
                parts.append(self.note)
        return " · ".join(parts) or f"Format {self.format_id}"


@dataclass(frozen=True)
class SubtitleTrack:
    lang: str  # yt-dlp language code, e.g. "en" or "pt-BR"
    name: str  # display name from the site, e.g. "English"
    auto: bool = False  # automatic (speech-recognition / translated) caption rather than a human one

    @property
    def label(self) -> str:
        base = f"{self.name} ({self.lang})" if self.name and self.name != self.lang else self.lang
        return f"{base} · auto" if self.auto else base


@dataclass(frozen=True)
class PlaylistItem:
    index: int  # dense 1..N number shown in the GUI
    title: str
    url: str
    duration: int | None = None
    source_index: int = 0  # position in yt-dlp's original list (0 = same as `index`)


@dataclass(frozen=True)
class MediaInfo:
    title: str
    uploader: str | None
    is_playlist: bool
    count: int
    qualities: list[Quality]
    entries: list[PlaylistItem] = field(default_factory=list)
    duration: int | None = None
    thumbnail_url: str | None = None
    subtitles: list[SubtitleTrack] = field(default_factory=list)
    extractor: str | None = None
    formats: list[FormatOption] = field(default_factory=list)
    # Size-estimate basis from the one fully probed item (the first usable
    # playlist entry, or the single video itself). Fetch Info deliberately
    # does not probe every playlist item, so playlist totals are estimated
    # from this item's bytes-per-second and the selected items' durations.
    probed_duration: int | None = None
    best_audio_filesize: int | None = None


@dataclass(frozen=True)
class DependencyStatus:
    ffmpeg_available: bool
    ffmpeg_path: str | None
    yt_dlp_version: str
    warnings: list[str]
    ffprobe_available: bool = True
    ffprobe_path: str | None = None
    js_runtime_available: bool = True
    js_runtime: str | None = None  # e.g. "deno (/path/to/deno)" for the dependency summary


def _platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


def _arch_key() -> str:
    m = platform.machine().lower()
    if m in ("x86_64", "amd64"):
        return "x86_64"
    if m in ("arm64", "aarch64"):
        return "aarch64"
    return m


def local_ffmpeg_path() -> Path | None:
    """Return path to locally installed ffmpeg in ./bin if present."""
    exe_name = "ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg"
    candidate = LOCAL_BIN_DIR / exe_name
    return candidate if candidate.is_file() else None


_custom_ffmpeg: str = ""  # path from Settings; set via set_custom_ffmpeg_path()


def set_custom_ffmpeg_path(path: str) -> None:
    """Remember the ffmpeg location chosen in Settings (blank = automatic)."""
    global _custom_ffmpeg
    _custom_ffmpeg = (path or "").strip()


def custom_ffmpeg_path() -> Path | None:
    """The ffmpeg executable named in Settings (a file, or a folder containing it); None if unset/invalid."""
    if not _custom_ffmpeg:
        return None
    p = Path(_custom_ffmpeg).expanduser()
    if p.is_dir():
        p = p / ("ffmpeg.exe" if sys.platform.startswith("win") else "ffmpeg")
    return p if p.is_file() else None


def find_ffmpeg() -> str | None:
    """Prefer the path from Settings, then embedded ./bin/ffmpeg, then the system PATH."""
    custom = custom_ffmpeg_path()
    if custom:
        return str(custom)
    local_ff = local_ffmpeg_path()
    if local_ff:
        return str(local_ff)
    return shutil.which("ffmpeg")


def find_ffprobe() -> str | None:
    """Prefer ffprobe next to the Settings ffmpeg, then embedded ./bin/ffprobe, then the system PATH."""
    exe_name = "ffprobe.exe" if sys.platform.startswith("win") else "ffprobe"
    custom = custom_ffmpeg_path()
    if custom and (custom.parent / exe_name).is_file():
        return str(custom.parent / exe_name)
    candidate = LOCAL_BIN_DIR / exe_name
    if candidate.is_file():
        return str(candidate)
    return shutil.which("ffprobe")


_SUPPORTED_PROXY_SCHEMES = {"http", "https", "socks4", "socks4a", "socks5", "socks5h"}
_SUPPORTED_COOKIE_BROWSERS = {"none", "chrome", "firefox", "edge", "brave", "opera", "chromium"}
_SUPPORTED_AUDIO_FORMATS = {"mp3", "m4a", "opus"}


def validate_proxy(proxy: str, *, http_only: bool = False) -> str:
    """Return a normalized proxy URL, or raise ValueError instead of silently going direct."""
    clean = (proxy or "").strip()
    if not clean:
        return ""
    parsed = urllib.parse.urlparse(clean)
    scheme = parsed.scheme.lower()
    if scheme not in _SUPPORTED_PROXY_SCHEMES or not parsed.netloc:
        raise ValueError(
            "Proxy must include a supported scheme and host, for example "
            "http://127.0.0.1:8080 or socks5://127.0.0.1:1080."
        )
    if http_only and scheme not in {"http", "https"}:
        raise ValueError("This operation requires an HTTP(S) proxy.")
    return clean


def _is_socks_proxy(proxy: str) -> bool:
    return (proxy or "").strip().lower().startswith(("socks4://", "socks4a://", "socks5://", "socks5h://"))


def _is_within(target: Path, base: Path) -> bool:
    try:
        return target.resolve().is_relative_to(base.resolve())
    except (OSError, ValueError):
        return False


def _safe_extract_tar(archive_path: Path, dest_dir: Path) -> None:
    with tarfile.open(archive_path, "r:*") as tf:
        for member in tf.getmembers():
            if not _is_within(dest_dir / member.name, dest_dir):
                raise RuntimeError(f"Unsafe archive entry path: {member.name}")
            # Python < 3.12 has no extraction filters, so vet links/special files ourselves.
            if member.issym():
                target = dest_dir / Path(member.name).parent / member.linkname
                if not _is_within(target, dest_dir):
                    raise RuntimeError(f"Unsafe archive symlink: {member.name} -> {member.linkname}")
            elif member.islnk():
                if not _is_within(dest_dir / member.linkname, dest_dir):
                    raise RuntimeError(f"Unsafe archive hardlink: {member.name} -> {member.linkname}")
            elif not (member.isfile() or member.isdir()):
                raise RuntimeError(f"Unsupported archive entry type: {member.name}")
        if hasattr(tarfile, "data_filter"):  # Python 3.12+ (and backports)
            tf.extractall(dest_dir, filter="data")
        else:
            tf.extractall(dest_dir)


def _safe_extract_zip(archive_path: Path, dest_dir: Path) -> None:
    with zipfile.ZipFile(archive_path, "r") as zf:
        for info in zf.infolist():
            if not _is_within(dest_dir / info.filename, dest_dir):
                raise RuntimeError(f"Unsafe zip entry path: {info.filename}")
        zf.extractall(dest_dir)


def _open_url(url: str, *, proxy: str = "", timeout: int = 30):
    req = urllib.request.Request(url, headers={"User-Agent": "yt-downloader-gui"})
    proxy_clean = validate_proxy(proxy, http_only=True)
    if proxy_clean:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_clean, "https": proxy_clean})
        )
        return opener.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(131072), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _first_sha256_token(text: str) -> str | None:
    """First standalone 64-hex SHA-256 token in checksum text, if any."""
    for token in (text or "").replace(":", " ").split():
        digest = token.strip().strip("*\"'(),;").lower()
        if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
            return digest
    return None


def _parse_sha256_text(text: str, filename: str | None = None) -> str | None:
    """Extract a 64-hex SHA-256 digest from a single-line or multi-line checksum file."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    if not lines:
        return None
    if filename:
        for ln in lines:
            if filename in ln:
                digest = _first_sha256_token(ln)
                if digest is not None:
                    return digest
        return None
    # Deno's Windows .sha256sum files have historically used PowerShell
    # Format-List output ("Hash : ABC...") instead of "<hash>  <filename>".
    return _first_sha256_token(text)


def _verify_archive_sha256(
    archive_path: Path, spec: FfmpegSpec, *, proxy: str, timeout: int, what: str = "ffmpeg"
) -> None:
    expected = (spec.sha256 or "").strip().lower() or None
    if expected is None and spec.checksum_url:
        with _open_url(spec.checksum_url, proxy=proxy, timeout=timeout) as resp:
            raw_text = resp.read().decode("utf-8", errors="ignore")
        expected = _parse_sha256_text(raw_text, spec.checksum_filename)
        if expected is None:
            raise RuntimeError("Could not parse expected SHA-256 checksum from release server.")
    if expected is None:
        raise RuntimeError(f"No SHA-256 checksum is configured for the {what} archive.")
    actual = _compute_sha256(archive_path)
    if actual != expected:
        raise RuntimeError(
            f"SHA-256 mismatch for {what} archive (expected {expected[:12]}..., got {actual[:12]}...)."
        )


def _install_extra_ffprobe(
    spec: FfmpegSpec, final_path: Path, *, plat: str, proxy: str, timeout: int
) -> None:
    """Best-effort ffprobe download (used where ffmpeg's archive has no ffprobe). Never raises."""
    archive = LOCAL_BIN_DIR / "_ffprobe_dl.zip"
    extract = LOCAL_BIN_DIR / "_extracted_probe"
    try:
        with _open_url(spec.url, proxy=proxy, timeout=timeout) as resp, open(archive, "wb") as out_f:
            shutil.copyfileobj(resp, out_f)
        _verify_archive_sha256(archive, spec, proxy=proxy, timeout=timeout)
        shutil.rmtree(extract, ignore_errors=True)
        extract.mkdir(parents=True, exist_ok=True)
        _safe_extract_zip(archive, extract)
        for root_p, _, files in os.walk(extract):
            if final_path.name in files:
                shutil.move(str(Path(root_p) / final_path.name), str(final_path))
                if plat != "win32":
                    os.chmod(final_path, 0o755)
                return
        log.warning("ffprobe not found inside the extra archive")
    except Exception as exc:  # noqa: BLE001
        log.warning("ffprobe install failed: %s", exc)
    finally:
        shutil.rmtree(extract, ignore_errors=True)
        archive.unlink(missing_ok=True)


def install_ffmpeg_local(
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    timeout: int = 30,
    proxy: str = "",
) -> tuple[bool, str]:
    """Download, verify SHA-256, and extract ffmpeg (and ffprobe if bundled) into ./bin.

    `on_progress(downloaded_bytes, total_bytes)` is called periodically during download
    (`total_bytes` is 0 if the server does not send Content-Length).
    `timeout` applies per socket connect/read so stalled connections fail quickly.
    """
    plat = _platform_key()
    arch = _arch_key()
    spec = FFMPEG_SPECS.get((plat, arch))
    if not spec:
        hint = " (On macOS you can also run: brew install ffmpeg)" if plat == "darwin" else ""
        return False, f"Automatic ffmpeg download is not configured for {plat}/{arch}.{hint}"

    proxy_clean = (proxy or "").strip()
    if _is_socks_proxy(proxy_clean):
        return False, (
            "SOCKS proxies are not supported for the automatic ffmpeg download. "
            "Use an HTTP(S) proxy, or install ffmpeg manually and put ffmpeg/ffprobe "
            "into the ./bin folder (or on your PATH)."
        )

    LOCAL_BIN_DIR.mkdir(parents=True, exist_ok=True)
    archive_path = LOCAL_BIN_DIR / f"_ffmpeg_dl.{spec.kind}"
    extract_dir = LOCAL_BIN_DIR / "_extracted"
    ext = ".exe" if plat == "win32" else ""
    ffmpeg_name = f"ffmpeg{ext}"
    ffprobe_name = f"ffprobe{ext}"
    final_ffmpeg = LOCAL_BIN_DIR / ffmpeg_name
    final_ffprobe = LOCAL_BIN_DIR / ffprobe_name

    try:
        if on_status:
            on_status(f"Connecting for {plat}/{arch} ffmpeg...")
        with _open_url(spec.url, proxy=proxy_clean, timeout=timeout) as resp, open(archive_path, "wb") as out_f:
            cl_hdr = resp.headers.get("Content-Length")
            total_bytes = int(cl_hdr) if (cl_hdr and cl_hdr.isdigit()) else 0
            downloaded = 0
            last_emit = 0.0
            if on_progress:
                on_progress(0, total_bytes)
            if on_status:
                on_status(f"Downloading ffmpeg for {plat}/{arch}...")

            while True:
                chunk = resp.read(131072)
                if not chunk:
                    break
                out_f.write(chunk)
                downloaded += len(chunk)
                now = time.monotonic()
                if on_progress and (now - last_emit >= 0.12 or (total_bytes and downloaded >= total_bytes)):
                    on_progress(downloaded, total_bytes)
                    last_emit = now

            if on_progress:
                on_progress(downloaded, total_bytes or downloaded)

        if on_status:
            on_status("Verifying SHA-256 checksum...")
        _verify_archive_sha256(archive_path, spec, proxy=proxy_clean, timeout=timeout)

        if on_status:
            on_status("Extracting ffmpeg binary into ./bin...")
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        if spec.kind == "tar.xz":
            _safe_extract_tar(archive_path, extract_dir)
        else:
            _safe_extract_zip(archive_path, extract_dir)

        found_ffmpeg: Path | None = None
        found_ffprobe: Path | None = None
        for root_p, _, files in os.walk(extract_dir):
            if ffmpeg_name in files and found_ffmpeg is None:
                found_ffmpeg = Path(root_p) / ffmpeg_name
            if ffprobe_name in files and found_ffprobe is None:
                found_ffprobe = Path(root_p) / ffprobe_name

        if not found_ffmpeg or not found_ffmpeg.is_file():
            return False, f"{ffmpeg_name} was not found inside the downloaded archive."

        shutil.move(str(found_ffmpeg), str(final_ffmpeg))
        if plat != "win32":
            os.chmod(final_ffmpeg, 0o755)

        if found_ffprobe and found_ffprobe.is_file():
            shutil.move(str(found_ffprobe), str(final_ffprobe))
            if plat != "win32":
                os.chmod(final_ffprobe, 0o755)

        if not final_ffprobe.is_file():
            extra = FFPROBE_EXTRA_SPECS.get((plat, arch))
            if extra:
                if on_status:
                    on_status("Downloading ffprobe...")
                _install_extra_ffprobe(extra, final_ffprobe, plat=plat, proxy=proxy_clean, timeout=timeout)

        return True, str(final_ffmpeg)
    except Exception as exc:  # noqa: BLE001
        log.warning("ffmpeg install failed: %s", exc)
        return False, str(exc)
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)
        try:
            archive_path.unlink(missing_ok=True)
        except OSError as exc:
            log.debug("Could not remove temp archive %s: %s", archive_path, exc)

# ---- Deno (JavaScript runtime yt-dlp needs for YouTube) ----
_DENO_BASE = "https://github.com/denoland/deno/releases/latest/download"


def _deno_spec(triple: str) -> FfmpegSpec:
    """Release zip + its `.sha256sum` file (FfmpegSpec is just 'archive + checksum' and is reused here)."""
    url = f"{_DENO_BASE}/deno-{triple}.zip"
    return FfmpegSpec(url=url, kind="zip", checksum_url=f"{url}.sha256sum")


DENO_SPECS: dict[tuple[str, str], FfmpegSpec] = {
    ("win32", "x86_64"): _deno_spec("x86_64-pc-windows-msvc"),
    ("linux", "x86_64"): _deno_spec("x86_64-unknown-linux-gnu"),
    ("linux", "aarch64"): _deno_spec("aarch64-unknown-linux-gnu"),
    ("darwin", "x86_64"): _deno_spec("x86_64-apple-darwin"),
    ("darwin", "aarch64"): _deno_spec("aarch64-apple-darwin"),
}


def local_deno_path() -> Path | None:
    """The Deno installed into ./bin by the app, if present."""
    candidate = LOCAL_BIN_DIR / ("deno.exe" if sys.platform.startswith("win") else "deno")
    return candidate if candidate.is_file() else None


def _deno_runs(path: Path | str) -> bool:
    """True when `path --version` runs and identifies itself as Deno."""
    try:
        res = subprocess.run(
            [str(path), "--version"],
            capture_output=True,
            text=True,
            timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return res.returncode == 0 and "deno" in (res.stdout or "").lower()


def _download_file(
    url: str,
    dest: Path,
    *,
    proxy: str,
    timeout: int,
    on_progress: Callable[[int, int], None] | None = None,
) -> None:
    """Stream `url` into `dest`, reporting (downloaded, total) bytes; total is 0 when unknown."""
    with _open_url(url, proxy=proxy, timeout=timeout) as resp, open(dest, "wb") as out_f:
        cl_hdr = resp.headers.get("Content-Length")
        total = int(cl_hdr) if (cl_hdr and cl_hdr.isdigit()) else 0
        done = 0
        last_emit = 0.0
        if on_progress:
            on_progress(0, total)
        while True:
            chunk = resp.read(131072)
            if not chunk:
                break
            out_f.write(chunk)
            done += len(chunk)
            now = time.monotonic()
            if on_progress and (now - last_emit >= 0.12 or (total and done >= total)):
                on_progress(done, total)
                last_emit = now
        if on_progress:
            on_progress(done, total or done)


def install_deno_local(
    on_status: Callable[[str], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    timeout: int = 30,
    proxy: str = "",
) -> tuple[bool, str]:
    """Download, verify (SHA-256) and unpack Deno into ./bin; returns (ok, path-or-error message).

    A program is only installed when its checksum could be fetched and matches: if the checksum
    file is unavailable, nothing is installed.
    """
    plat, arch = _platform_key(), _arch_key()
    spec = DENO_SPECS.get((plat, arch))
    if not spec:
        return False, (
            f"Automatic Deno download is not configured for {plat}/{arch}. "
            "Install Deno (https://deno.com) or Node.js 20+ yourself."
        )
    proxy_clean = (proxy or "").strip()
    if _is_socks_proxy(proxy_clean):
        return False, (
            "SOCKS proxies are not supported for the automatic Deno download. "
            "Use an HTTP(S) proxy, or install Deno or Node.js 20+ yourself."
        )

    LOCAL_BIN_DIR.mkdir(parents=True, exist_ok=True)
    archive = LOCAL_BIN_DIR / "_deno_dl.zip"
    extract_dir = LOCAL_BIN_DIR / "_extracted_deno"
    exe_name = "deno.exe" if plat == "win32" else "deno"
    final = LOCAL_BIN_DIR / exe_name
    try:
        if on_status:
            on_status(f"Downloading Deno for {plat}/{arch}...")
        _download_file(spec.url, archive, proxy=proxy_clean, timeout=timeout, on_progress=on_progress)

        if on_status:
            on_status("Verifying SHA-256 checksum...")
        try:
            _verify_archive_sha256(archive, spec, proxy=proxy_clean, timeout=timeout, what="Deno")
        except OSError as exc:  # no checksum file / network error while fetching it
            raise RuntimeError(
                f"Could not download Deno's checksum file ({exc}); not installing an unverified program."
            ) from exc

        if on_status:
            on_status("Extracting Deno into ./bin...")
        shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)
        _safe_extract_zip(archive, extract_dir)
        found = next((Path(r) / exe_name for r, _, files in os.walk(extract_dir) if exe_name in files), None)
        if found is None:
            return False, f"{exe_name} was not found inside the downloaded archive."

        shutil.move(str(found), str(final))
        if plat != "win32":
            os.chmod(final, 0o755)
        if not _deno_runs(final):
            final.unlink(missing_ok=True)
            return False, "The downloaded Deno could not be started on this system."
        detect_js_runtime.cache_clear()
        return True, str(final)
    except Exception as exc:  # noqa: BLE001
        log.warning("Deno install failed: %s", exc)
        return False, str(exc)
    finally:
        shutil.rmtree(extract_dir, ignore_errors=True)
        try:
            archive.unlink(missing_ok=True)
        except OSError as exc:
            log.debug("Could not remove temp archive %s: %s", archive, exc)


def parse_ytdlp_version_date(version: str) -> date | None:
    """Parse yt-dlp's calendar version ('2026.11.23' or '2026.11.23.1') into a date."""
    parts = (version or "").split(".")
    try:
        return date(int(parts[0]), int(parts[1]), int(parts[2]))
    except (ValueError, IndexError):
        return None


def ytdlp_outdated_message(
    version: str, today: date | None = None, max_age_days: int = YTDLP_MAX_AGE_DAYS
) -> str | None:
    """Return a warning if the release is older than `max_age_days`, else None."""
    released = parse_ytdlp_version_date(version)
    if released is None:
        return None
    age = (today or date.today()) - released
    if age > timedelta(days=max_age_days):
        return (
            f"yt-dlp version ({version}) is {age.days} days old; "
            "updating yt-dlp is recommended."
        )
    return None


def installed_ytdlp_version() -> str | None:
    """Version of yt-dlp installed on disk (may be newer than the module already loaded)."""
    try:
        return importlib.metadata.version("yt-dlp")
    except importlib.metadata.PackageNotFoundError:
        return None


def check_dependencies() -> DependencyStatus:
    """Check runtime prerequisites (local/system ffmpeg + yt-dlp version)."""
    ffmpeg_path = find_ffmpeg()
    ffprobe_path = find_ffprobe()
    yt_ver = getattr(getattr(yt_dlp, "version", None), "__version__", "unknown")
    warnings: list[str] = []

    if _custom_ffmpeg and custom_ffmpeg_path() is None:
        warnings.append(
            f"The ffmpeg path in Settings was not found ({_custom_ffmpeg}); using the automatic lookup instead."
        )
    if not ffmpeg_path:
        warnings.append(
            "ffmpeg not found: video+audio merging, MP3 conversion, and thumbnail embedding may fail."
        )

    elif not ffprobe_path:
        warnings.append(
            "ffprobe not found: audio extraction (MP3/M4A/Opus) and some post-processing may fail."
        )

    detect_js_runtime.cache_clear()  # "Check Dependencies" must notice a runtime installed meanwhile
    js_found = detect_js_runtime()
    if js_found is None:
        warnings.append(
            "No JavaScript runtime found (Deno, Node.js, Bun or QuickJS): some YouTube videos may "
            "fail or lack formats. Install Deno from https://deno.com or Node.js 20+."
        )

    # A frozen build can't self-update, so the nag would be unactionable for the user.
    installed = None if getattr(sys, "frozen", False) else installed_ytdlp_version()
    if installed and yt_ver != "unknown" and installed != yt_ver:
        # An update was installed after this process loaded yt-dlp: only a restart helps now.
        age_msg = f"yt-dlp {installed} is installed, but {yt_ver} is still loaded; restart the app to use it."
    else:
        age_msg = None if getattr(sys, "frozen", False) else ytdlp_outdated_message(yt_ver)
    if age_msg:
        warnings.append(age_msg)

    return DependencyStatus(
        ffmpeg_available=bool(ffmpeg_path),
        ffmpeg_path=ffmpeg_path,
        yt_dlp_version=yt_ver,
        warnings=warnings,
        ffprobe_available=bool(ffprobe_path),
        ffprobe_path=ffprobe_path,
        js_runtime_available=js_found is not None,
        js_runtime=f"{js_found[0]} ({js_found[1]})" if js_found else None,
    )


def update_yt_dlp() -> tuple[bool, str]:
    """Upgrade yt-dlp using the active Python interpreter's pip."""
    if getattr(sys, "frozen", False):
        return False, "Self-updating yt-dlp via pip is unavailable in a frozen executable."
    cmd = [sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp[default]"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=PIP_UPDATE_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, f"pip did not finish within {PIP_UPDATE_TIMEOUT} seconds."
    except OSError as exc:
        return False, f"Could not run pip: {exc}"
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode == 0:
        summary = out.splitlines()[-1] if out else "yt-dlp updated successfully."
        return True, summary
    return False, err or out or f"pip exited with code {proc.returncode}"


_ytdlp_log = logging.getLogger("ytdl.ytdlp")


class _YtdlpLogger:
    """Bridge yt-dlp and ffmpeg messages into the application's rotating app.log.

    `on_error` (optional) also receives every error message so callers can surface them.
    """

    def __init__(
        self,
        on_error: Callable[[str], None] | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> None:
        self._on_error = on_error
        self._on_line = on_line  # every message, for a per-download output view

    def _emit(self, text: str) -> None:
        if self._on_line is not None:
            try:
                self._on_line(text)
            except Exception:
                log.debug("line sink raised", exc_info=True)

    def debug(self, msg: str) -> None:
        text = (msg or "").strip()
        if not text:
            return
        if not text.startswith("[debug] "):
            self._emit(text)
        # yt-dlp sends non-warning info messages through debug() unless prefixed with [debug].
        if text.startswith("[debug] "):
            _ytdlp_log.debug("%s", text)
        else:
            _ytdlp_log.info("%s", text)

    def info(self, msg: str) -> None:
        text = (msg or "").strip()
        if text:
            self._emit(text)
            _ytdlp_log.info("%s", text)

    def warning(self, msg: str) -> None:
        text = (msg or "").strip()
        if text:
            self._emit(f"WARNING: {text}")
            _ytdlp_log.warning("%s", text)

    def error(self, msg: str) -> None:
        text = (msg or "").strip()
        if text:
            self._emit(text if text.startswith("ERROR") else f"ERROR: {text}")  # yt-dlp usually prefixes it
            _ytdlp_log.error("%s", text)
            if self._on_error is not None:
                try:
                    self._on_error(text)
                except Exception:
                    log.debug("error sink raised", exc_info=True)


@functools.lru_cache(maxsize=1)
def detect_js_runtime() -> tuple[str, str] | None:
    """(name, path) of the JavaScript runtime yt-dlp can use for YouTube, preferring Deno; None if there is none.

    YouTube needs one to solve its player challenges. The check goes through yt-dlp's own runtime
    classes, so version requirements (e.g. a Node.js that is too old) are respected.
    A Deno installed into ./bin by this app is tried first.
    """
    local = local_deno_path()
    if local is not None and _deno_runs(local):
        return "deno", str(local)
    try:
        from yt_dlp.utils import _jsruntime as jr

        candidates = (
            ("deno", jr.DenoJsRuntime),
            ("node", jr.NodeJsRuntime),
            ("bun", jr.BunJsRuntime),
            ("quickjs", jr.QuickJsRuntime),
        )
    except Exception:  # noqa: BLE001 - private yt-dlp API; if it moves we just skip the detection
        return None
    for name, cls in candidates:
        try:
            info = cls().info
        except Exception:  # noqa: BLE001
            continue
        if info is not None and getattr(info, "supported", True):
            return name, str(info.path)
    return None


def js_runtimes_option() -> dict[str, dict[str, Any]] | None:
    """yt-dlp `js_runtimes` value to use, or None to keep yt-dlp's default (Deno only).

    When Deno is missing but Node.js / Bun / QuickJS is installed, that one is enabled explicitly,
    because yt-dlp does not look for the others unless told to.
    """
    found = detect_js_runtime()
    if found is None:
        return None
    name, path = found
    if name == "deno":
        local = local_deno_path()
        # Our own ./bin/deno is not on PATH, so yt-dlp has to be told where it is.
        return {"deno": {"path": path}} if local is not None and Path(path) == local else None
    return {name: {}}


def aria2c_path() -> str | None:
    return shutil.which("aria2c")


def _ydl(**extra: Any) -> yt_dlp.YoutubeDL:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": False,
        "logger": _YtdlpLogger(),
    }
    runtimes = js_runtimes_option()
    if runtimes:
        opts["js_runtimes"] = runtimes
    opts.update(extra)
    return yt_dlp.YoutubeDL(opts)


def _entry_url(entry: dict[str, Any]) -> str:
    url = entry.get("webpage_url") or entry.get("url")
    if url:
        return str(url)
    if entry.get("id"):
        return f"https://www.youtube.com/watch?v={entry['id']}"
    raise ValueError("Playlist entry has no URL or id.")


def _apply_auth_and_net(
    opts: dict[str, Any],
    *,
    proxy: str = "",
    cookies_file: str = "",
    cookies_from_browser: str = "none",
) -> None:
    proxy_clean = validate_proxy(proxy)
    if proxy_clean:
        opts["proxy"] = proxy_clean
    cf = (cookies_file or "").strip()
    cfb = (cookies_from_browser or "none").strip().lower()
    if cfb not in _SUPPORTED_COOKIE_BROWSERS:
        raise ValueError(f"Unsupported cookies browser: {cookies_from_browser!r}")
    if cf:
        if not Path(cf).is_file():
            raise ValueError(f"Cookies file not found: {cf}")
        opts["cookiefile"] = cf
    elif cfb != "none":
        opts["cookiesfrombrowser"] = (cfb,)


def fetch_thumbnail_bytes(
    url: str,
    *,
    proxy: str = "",
    timeout: int = 15,
) -> bytes | None:
    """Download thumbnail image bytes for GUI preview."""
    if not (url or "").strip():
        return None
    proxy_clean = (proxy or "").strip()
    if _is_socks_proxy(proxy_clean):
        # urllib can't speak SOCKS; connecting directly would leak the user's IP.
        return None
    try:
        with _open_url(url.strip(), proxy=proxy_clean, timeout=timeout) as resp:
            return resp.read()
    except Exception as exc:  # noqa: BLE001
        log.info("Thumbnail fetch failed for %s: %s", url, exc)
        return None


_TIME_PART_RE = re.compile(r"\d+(?:\.\d*)?|\.\d+")


def parse_time_to_seconds(text: str) -> float | None:
    """Parse 'SS', 'MM:SS', or 'HH:MM:SS' (optional decimals) into seconds.

    Returns None for empty strings; raises ValueError for invalid inputs.
    """
    raw = (text or "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) > 3:
        raise ValueError(f"Invalid time format: '{raw}' (use MM:SS or HH:MM:SS)")
    # Plain decimals only: float() would also accept "nan", "inf" and "1e3".
    if not all(_TIME_PART_RE.fullmatch(p.strip()) for p in parts):
        raise ValueError(f"Invalid time format: '{raw}' (use MM:SS or HH:MM:SS)")
    nums = [float(p) for p in parts]
    if any(n < 0 for n in nums):
        raise ValueError(f"Time cannot be negative: '{raw}'")
    if len(nums) == 1:
        return nums[0]
    if len(nums) == 2:
        return nums[0] * 60.0 + nums[1]
    return nums[0] * 3600.0 + nums[1] * 60.0 + nums[2]


def _extract_video(
    url: str,
    proxy: str = "",
    cookies_file: str = "",
    cookies_from_browser: str = "none",
) -> dict[str, Any]:
    extra: dict[str, Any] = {"skip_download": True, "noplaylist": True}
    _apply_auth_and_net(
        extra,
        proxy=proxy,
        cookies_file=cookies_file,
        cookies_from_browser=cookies_from_browser,
    )
    with _ydl(**extra) as ydl:
        return ydl.extract_info(url, download=False)


def parse_qualities(formats: list[dict[str, Any]]) -> list[Quality]:
    """Group video formats by height; best fps / filesize per height. Highest first."""
    best: dict[int, Quality] = {}
    for f in formats:
        height = f.get("height")
        if not height or f.get("vcodec") in (None, "none"):
            continue
        fps = f.get("fps")
        size = f.get("filesize") or f.get("filesize_approx")
        cur = best.get(height)
        if cur is None:
            best[height] = Quality(height, fps, size)
        else:
            best[height] = Quality(
                height,
                max(filter(None, (cur.fps, fps)), default=None),
                max(filter(None, (cur.filesize, size)), default=None),
            )
    return sorted(best.values(), key=lambda q: q.height, reverse=True)


def parse_formats(formats: list[dict[str, Any]]) -> list[FormatOption]:
    """Exact video formats a user can pick manually, best first (adapted for our queue options)."""
    options: list[FormatOption] = []
    seen: set[str] = set()
    for f in formats:
        fid = str(f.get("format_id") or "").strip()
        if not fid or fid in seen or f.get("vcodec") in (None, "none"):
            continue
        seen.add(fid)
        size = f.get("filesize") or f.get("filesize_approx")
        options.append(
            FormatOption(
                format_id=fid,
                ext=str(f.get("ext") or ""),
                height=int(f["height"]) if isinstance(f.get("height"), (int, float)) else None,
                fps=int(f["fps"]) if isinstance(f.get("fps"), (int, float)) else None,
                vcodec=str(f.get("vcodec") or ""),
                acodec=str(f.get("acodec") or ""),
                filesize=int(size) if isinstance(size, (int, float)) else None,
                note=str(f.get("format_note") or ""),
                has_audio=f.get("acodec") not in (None, "none"),
            )
        )
    return sorted(
        options,
        key=lambda o: (o.height or 0, o.fps or 0, o.filesize or 0, o.has_audio),
        reverse=True,
    )


def best_audio_filesize(formats: list[dict[str, Any]]) -> int | None:
    """Largest reported size among audio-only formats (the stream merged with video)."""
    sizes = [
        int(size)
        for f in formats
        if f.get("vcodec") in (None, "none") and f.get("acodec") not in (None, "none")
        for size in [f.get("filesize") or f.get("filesize_approx")]
        if isinstance(size, (int, float)) and size > 0
    ]
    return max(sizes, default=None)


AUDIO_OUTPUT_BYTES_PER_SECOND = 192_000 // 8  # FFmpegExtractAudio preferredquality="192"


def estimate_playlist_item_bytes(
    info: MediaInfo,
    durations: list[int | None],
    *,
    audio_only: bool = False,
    max_height: int | None = None,
    manual_format: str | None = None,
) -> list[int | None]:
    """Per-item size estimates for selected playlist items, without probing each one.

    The rate comes from the single probed item at the chosen quality/exact
    format (plus the best-audio stream when the video format has none), or
    from the fixed 192 kbps audio output for audio-only jobs. Items with an
    unknown duration use the average known selected duration, falling back
    to the probed item's duration. With no usable basis every entry is None
    rather than an invented number.
    """
    known = [d for d in durations if d and d > 0]
    average = (sum(known) / len(known)) if known else info.probed_duration
    if not average:
        return [None] * len(durations)
    if audio_only:
        rate = float(AUDIO_OUTPUT_BYTES_PER_SECOND)
    else:
        basis: int | None = None
        if manual_format:
            fmt = next((f for f in info.formats if f.selector == manual_format), None)
            if fmt is None or not fmt.filesize:
                return [None] * len(durations)  # exact format unknown: no stale fallback
            basis = fmt.filesize + (0 if fmt.has_audio else (info.best_audio_filesize or 0))
        if basis is None:
            quality = None
            if max_height:
                at_or_below = [q for q in info.qualities if q.height <= max_height]
                quality = at_or_below[0] if at_or_below else (info.qualities[-1] if info.qualities else None)
            elif info.qualities:
                quality = info.qualities[0]
            if quality is not None and quality.filesize:
                basis = quality.filesize + (info.best_audio_filesize or 0)
        if basis is None:
            sized = [f for f in info.formats if f.filesize]
            if max_height:
                sized = [f for f in sized if (f.height or 0) <= max_height] or sized
            if sized:
                fmt = max(sized, key=lambda f: f.filesize or 0)
                basis = (fmt.filesize or 0) + (0 if fmt.has_audio else (info.best_audio_filesize or 0))
        if not basis or not info.probed_duration:
            return [None] * len(durations)
        rate = basis / info.probed_duration
    return [int(rate * (d if d and d > 0 else average)) for d in durations]


def _extractor_name(info: dict[str, Any]) -> str | None:
    raw = info.get("extractor_key") or info.get("extractor")
    return str(raw) if raw else None


def is_probably_playlist_url(url: str) -> bool:
    """Cheap URL hint for playlist/album pages across yt-dlp sites (Fetch Info remains authoritative)."""
    u = (url or "").lower()
    return any(
        marker in u
        for marker in ("list=", "/playlist", "/album/", "/sets/", "/collection", "/channel/", "/user/")
    )


def _track_name(variants: object, lang: str) -> str:
    """The site's display name for a subtitle language (first variant that has one)."""
    if isinstance(variants, list):
        for v in variants:
            if isinstance(v, dict) and isinstance(v.get("name"), str) and v["name"].strip():
                return v["name"].strip()
    return lang


def _track_sort_key(track: SubtitleTrack) -> tuple[str, str]:
    return track.name.casefold(), track.lang


def parse_subtitles(video: dict[str, Any]) -> list[SubtitleTrack]:
    """Subtitle tracks a video offers: human-made ones first, then automatic captions, each sorted by name.

    Live chat is not a subtitle, and an automatic track is dropped when a human one exists for the language.
    """
    manual: list[SubtitleTrack] = []
    raw_manual = video.get("subtitles")
    if isinstance(raw_manual, dict):
        for lang, variants in raw_manual.items():
            if lang == "live_chat" or not isinstance(lang, str) or not variants:
                continue
            manual.append(SubtitleTrack(lang, _track_name(variants, lang)))
    have = {t.lang for t in manual}
    auto: list[SubtitleTrack] = []
    raw_auto = video.get("automatic_captions")
    if isinstance(raw_auto, dict):
        for lang, variants in raw_auto.items():
            if lang in have or lang == "live_chat" or not isinstance(lang, str) or not variants:
                continue
            auto.append(SubtitleTrack(lang, _track_name(variants, lang), auto=True))
    return sorted(manual, key=_track_sort_key) + sorted(auto, key=_track_sort_key)


def _best_thumb(info_dict: dict[str, Any]) -> str | None:
    if info_dict.get("thumbnail"):
        return str(info_dict["thumbnail"])
    thumbs = info_dict.get("thumbnails") or []
    if isinstance(thumbs, list) and thumbs:
        for t in reversed(thumbs):
            if isinstance(t, dict) and t.get("url"):
                return str(t["url"])
    return None


def fetch_info(
    url: str,
    playlist: bool = False,
    proxy: str = "",
    cookies_file: str = "",
    cookies_from_browser: str = "none",
) -> MediaInfo:
    """Get title, item count, playlist entries, thumbnail, duration, and available qualities."""
    extra: dict[str, Any] = {
        "skip_download": True,
        "noplaylist": not playlist,
        "extract_flat": "in_playlist",
    }
    _apply_auth_and_net(
        extra,
        proxy=proxy,
        cookies_file=cookies_file,
        cookies_from_browser=cookies_from_browser,
    )
    with _ydl(**extra) as ydl:
        info = ydl.extract_info(url, download=False)

    if info.get("_type") == "playlist":
        raw_entries = list(info.get("entries") or [])
        # yt-dlp's playlist_items refers to positions in the original list, which differ from
        # our dense 1..N numbering whenever unavailable (None) entries were dropped.
        source_pos = [pos for pos, e in enumerate(raw_entries, 1) if e]
        entries = [e for e in raw_entries if e]
        if not entries:
            raise ValueError("The playlist is empty or unavailable.")
        items: list[PlaylistItem] = []
        for idx, e in enumerate(entries, 1):
            raw_title = (e.get("title") or "").strip()
            if not raw_title or raw_title in ("[Private video]", "[Deleted video]"):
                raw_title = raw_title or f"Item {idx}"
            dur = e.get("duration")
            items.append(
                PlaylistItem(
                    index=idx,
                    title=raw_title,
                    url=_entry_url(e),
                    duration=int(dur) if isinstance(dur, (int, float)) else None,
                    source_index=source_pos[idx - 1],
                )
            )
        # The first entry may be private/deleted/region-locked: probe a few before giving up.
        first: dict[str, Any] = {}
        probed_entry: PlaylistItem | None = None
        for cand, cand_item in zip(entries[:3], items[:3], strict=False):
            try:
                first = _extract_video(
                    _entry_url(cand),
                    proxy=proxy,
                    cookies_file=cookies_file,
                    cookies_from_browser=cookies_from_browser,
                )
                probed_entry = cand_item
                break
            except Exception as exc:  # noqa: BLE001
                log.info("Could not probe playlist entry for qualities: %s", exc)
        total_dur = sum(i.duration for i in items if i.duration) or None
        return MediaInfo(
            title=info.get("title") or "playlist",
            uploader=info.get("uploader") or info.get("channel"),
            is_playlist=True,
            count=len(entries),
            qualities=parse_qualities(first.get("formats") or []),
            entries=items,
            duration=total_dur,
            thumbnail_url=_best_thumb(info) or _best_thumb(first),
            subtitles=parse_subtitles(first),
            extractor=_extractor_name(info) or _extractor_name(first),
            formats=parse_formats(first.get("formats") or []),
            probed_duration=(
                int(first["duration"])
                if isinstance(first.get("duration"), (int, float)) and first["duration"] > 0
                else (probed_entry.duration if probed_entry is not None else None)
            ),
            best_audio_filesize=best_audio_filesize(first.get("formats") or []),
        )

    video = (
        info
        if info.get("formats")
        else _extract_video(
            _entry_url(info),
            proxy=proxy,
            cookies_file=cookies_file,
            cookies_from_browser=cookies_from_browser,
        )
    )
    dur = video.get("duration")
    return MediaInfo(
        title=video.get("title") or "",
        uploader=video.get("uploader"),
        is_playlist=False,
        count=1,
        qualities=parse_qualities(video.get("formats") or []),
        entries=[],
        duration=int(dur) if isinstance(dur, (int, float)) else None,
        thumbnail_url=_best_thumb(video),
        subtitles=parse_subtitles(video),
        extractor=_extractor_name(video) or _extractor_name(info),
        formats=parse_formats(video.get("formats") or []),
        probed_duration=int(dur) if isinstance(dur, (int, float)) and dur > 0 else None,
        best_audio_filesize=best_audio_filesize(video.get("formats") or []),
    )


@dataclass(frozen=True)
class SplitItem:
    url: str
    output_dir: str
    label: str
    options: dict[str, Any]


def plan_playlist_split(info: MediaInfo, options: Mapping[str, Any], output_dir: str) -> list[SplitItem]:
    """One single-video download per (selected) playlist entry, named like the playlist download would be.

    Idea from ytdlp-interface's "Split playlist (add videos to queue)" (MIT). Each video keeps the job's
    options, gets its playlist position as a "NN - " file name prefix and (when the playlist sub-folder
    setting is on) goes into a folder named after the playlist, so the result matches a normal playlist run.
    """
    entries = list(info.entries)
    if not entries:
        return []
    spec = str(options.get("playlist_items") or "").strip()
    if spec:
        top = max(e.source_index or e.index for e in entries)
        wanted = parse_indices_spec(spec, top)
        entries = [e for e in entries if (e.source_index or e.index) in wanted]

    pad = str(options.get("playlist_index_pad") or "2").strip().lower()
    width = {"auto": len(str(len(info.entries))), "off": 0}.get(pad, 2)
    out = output_dir
    if options.get("playlist_subfolder", True):
        folder = sanitize_filename_part(info.title, max_len=80) or "playlist"
        out = str(Path(out) / folder)
    base = {k: v for k, v in options.items() if k not in ("playlist", "playlist_items", "custom_filename")}
    old_prefix = str(options.get("filename_prefix") or "")

    items: list[SplitItem] = []
    for e in entries:
        pos = e.source_index or e.index
        number = f"{pos:0{width}d}" if width else str(pos)
        opts = {**base, "playlist": False, "filename_prefix": f"{number} - {old_prefix}"}
        items.append(SplitItem(url=e.url, output_dir=out, label=e.title, options=opts))
    return items


def build_format(max_height: int | None) -> str:
    """Prefer mp4-friendly streams, fall back to anything that fits the height."""
    h = f"[height<={max_height}]" if max_height else ""
    # No ext filter here: above 1080p YouTube only offers VP9/AV1 (webm), so forcing
    # mp4 would silently cap the result at 1080p. mp4/m4a are preferred via format_sort.
    return f"bv*{h}+ba/b{h}"


_FORBIDDEN_FILENAME_RE = re.compile(r'[\\/:*?"<>|\r\n\t]+')


def sanitize_filename_part(text: str, max_len: int = 120, strip_edges: bool = True) -> str:
    """Remove characters forbidden in Windows/Linux filenames and trim length."""
    cleaned = _FORBIDDEN_FILENAME_RE.sub("", (text or ""))
    if strip_edges:
        cleaned = cleaned.strip(" .")
    if max_len > 0 and len(cleaned) > max_len:
        cleaned = cleaned[:max_len]
        if strip_edges:
            cleaned = cleaned.rstrip(" .")
    return cleaned


_MEDIA_EXTS = (".mp4", ".mkv", ".webm", ".m4v", ".mov", ".mp3", ".m4a", ".opus", ".ogg", ".flac", ".wav")


def sanitize_template(text: str) -> str:
    """Neutralize path traversal in a user-supplied template.

    Drops empty, ``.``/``..`` and drive-letter segments (so no absolute paths or escaping the
    output dir) while keeping sub-folders. Slashes inside ``%(...)`` fields are left alone.
    """
    segments: list[str] = []
    buf: list[str] = []
    depth = 0
    for i, ch in enumerate(text):
        if depth == 0 and ch == "(" and i > 0 and text[i - 1] == "%":
            depth = 1
        elif depth and ch == "(":
            depth += 1
        elif depth and ch == ")":
            depth -= 1
        if ch in "/\\" and depth == 0:
            segments.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    segments.append("".join(buf))
    keep = [
        seg for seg in segments
        if seg.strip() not in ("", ".", "..") and not re.fullmatch(r"[A-Za-z]:", seg.strip())
    ]
    return "/".join(keep)


def _strip_media_ext(name: str) -> str:
    low = name.lower()
    for ext in _MEDIA_EXTS:
        if low.endswith(ext):
            return name[: -len(ext)].rstrip(" .")
    return name


def _escape_ytdlp_literal(text: str) -> str:
    """Escape percent signs so literal prefix/suffix text isn't parsed as yt-dlp template."""
    return text.replace("%", "%%")


def build_output_template(
    *,
    playlist: bool = False,
    naming_preset: str = "default",
    filename_prefix: str = "",
    filename_suffix: str = "",
    custom_template: str = "",
    custom_filename: str | None = None,
    playlist_index_pad: str = "2",
    playlist_subfolder: bool = True,
) -> str:
    """Build a safe yt-dlp outtmpl for single video or playlist downloads.

    Default behavior (empty prefix/suffix/custom_filename and preset='default'):
      - Single:   %(title).120s.%(ext)s
      - Playlist: %(playlist_title).80s/%(playlist_index)02d - %(title).120s.%(ext)s
    """
    prefix = _escape_ytdlp_literal(sanitize_filename_part(filename_prefix, max_len=60, strip_edges=False))
    suffix = _escape_ytdlp_literal(sanitize_filename_part(filename_suffix, max_len=60, strip_edges=False))
    # The extension is appended automatically, so "video.mp4" must not become "video.mp4.mp4".
    quick_name = _escape_ytdlp_literal(
        _strip_media_ext(sanitize_filename_part(custom_filename or "", max_len=120))
    )

    if not playlist and quick_name:
        return f"{prefix}{quick_name}{suffix}.%(ext)s"

    preset = (naming_preset or "default").strip().lower()
    if preset == "channel_title":
        core = "%(uploader).50s - %(title).100s"
    elif preset == "date_title":
        core = "%(upload_date)s - %(title).100s"
    elif preset == "custom" and (custom_template or "").strip():
        core = sanitize_template(custom_template.strip()).removesuffix(".%(ext)s")
        if not core:
            core = "%(title).120s"
    else:
        core = "%(title).120s"

    stem = f"{prefix}{core}{suffix}"
    if playlist:
        # "auto": yt-dlp pads %(playlist_index)s with as many zeros as the playlist size needs.
        index = {"auto": "%(playlist_index)s", "off": "%(playlist_index)d"}.get(
            (playlist_index_pad or "2").strip().lower(), "%(playlist_index)02d"
        )
        folder = "%(playlist_title).80s/" if playlist_subfolder else ""
        return f"{folder}{index} - {stem}.%(ext)s"
    return f"{stem}.%(ext)s"


def preview_filename(
    *,
    naming_preset: str = "default",
    filename_prefix: str = "",
    filename_suffix: str = "",
    custom_template: str = "",
    playlist: bool = False,
    playlist_index_pad: str = "2",
    playlist_subfolder: bool = True,
) -> str:
    """Return a human-readable example filename for the Settings live preview."""
    tmpl = build_output_template(
        playlist=playlist,
        naming_preset=naming_preset,
        filename_prefix=filename_prefix,
        filename_suffix=filename_suffix,
        custom_template=custom_template,
        playlist_index_pad=playlist_index_pad,
        playlist_subfolder=playlist_subfolder,
    )
    sample = tmpl
    replacements = {
        "%(playlist_index)d": "1",
        "%(playlist_title).80s": "My Playlist",
        "%(playlist_title)s": "My Playlist",
        "%(playlist_index)02d": "01",
        "%(playlist_index)s": "01" if playlist_index_pad == "auto" else "1",
        "%(uploader).50s": "ChannelName",
        "%(uploader)s": "ChannelName",
        "%(upload_date)s": "20261203",
        "%(title).120s": "Video Title",
        "%(title).100s": "Video Title",
        "%(title)s": "Video Title",
        "%(resolution)s": "1080p",
        "%(id)s": "dQw4w9WgXcQ",
        "%(ext)s": "mp4",
        "%%": "%",
    }
    for k, v in replacements.items():
        sample = sample.replace(k, v)
    return sample


def build_options(
    output_dir: Path,
    *,
    audio_only: bool = False,
    audio_format: str = "mp3",
    max_height: int | None = None,
    manual_format: str | None = None,
    playlist: bool = False,
    playlist_items: str | None = None,
    save_thumbnail: bool = True,
    embed_thumbnail: bool = False,
    subtitles: bool = False,
    sub_langs: str = "en,fa",
    auto_subtitles: bool = True,
    continuedl: bool = True,
    retries: int = 10,
    fragment_retries: int = 10,
    proxy: str = "",
    cookies_file: str = "",
    cookies_from_browser: str = "none",
    download_archive: str | None = None,
    ratelimit_kbps: int = 0,
    sponsorblock_remove: bool = False,
    sponsorblock_action: str = "remove",
    sponsorblock_categories: str = "sponsor,selfpromo,interaction,intro,outro",
    playlist_index_pad: str = "2",
    playlist_subfolder: bool = True,
    no_mtime: bool = False,
    clip_start: str | None = None,
    clip_end: str | None = None,
    naming_preset: str = "default",
    filename_prefix: str = "",
    filename_suffix: str = "",
    custom_template: str = "",
    custom_filename: str | None = None,
    use_aria2c: bool = False,
    aria2c_connections: int = 6,
    progress_hook: ProgressHook | None = None,
    postprocessor_hook: ProgressHook | None = None,
) -> dict[str, Any]:
    template = build_output_template(
        playlist=playlist,
        naming_preset=naming_preset,
        filename_prefix=filename_prefix,
        filename_suffix=filename_suffix,
        custom_template=custom_template,
        custom_filename=custom_filename,
        playlist_index_pad=playlist_index_pad,
        playlist_subfolder=playlist_subfolder,
    )

    postprocessors: list[dict[str, Any]] = []
    codec = (audio_format or "mp3").strip().lower()
    if codec not in _SUPPORTED_AUDIO_FORMATS:
        raise ValueError(f"Unsupported audio format: {audio_format!r}")
    if sponsorblock_remove:
        sb_cats = [x.strip() for x in (sponsorblock_categories or "").split(",") if x.strip()] or [
            "sponsor", "selfpromo", "interaction", "intro", "outro",
        ]
        postprocessors.append(
            {
                "key": "SponsorBlock",
                "categories": sb_cats,
                "when": "after_filter",
            }
        )
        postprocessors.append(
            {
                "key": "ModifyChapters",
                # "mark" keeps the video whole and only adds the segments as chapters.
                "remove_sponsor_segments": sb_cats if sponsorblock_action != "mark" else [],
                "force_keyframes": False,
            }
        )
    if audio_only:
        postprocessors.append(
            {"key": "FFmpegExtractAudio", "preferredcodec": codec, "preferredquality": "192"}
        )
    wants_thumb = save_thumbnail or embed_thumbnail
    if wants_thumb:
        postprocessors.append(
            {"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"}
        )
    postprocessors.append({"key": "FFmpegMetadata"})
    if embed_thumbnail:
        postprocessors.append(
            {"key": "EmbedThumbnail", "already_have_thumbnail": save_thumbnail}
        )
    if subtitles:
        postprocessors.append({"key": "FFmpegSubtitlesConvertor", "format": "srt"})

    langs = [x.strip() for x in (sub_langs or "").split(",") if x.strip()]
    if subtitles and not langs:
        langs = ["en"]

    manual = (manual_format or "").strip()
    if manual and any(ch.isspace() or ch in ";&|" for ch in manual):
        raise ValueError(f"Unsupported manual format selector: {manual_format!r}")
    chosen_format = "bestaudio/best" if audio_only else (manual or build_format(max_height))

    opts: dict[str, Any] = {
        # The folder goes through `paths` (not into outtmpl): yt-dlp expands %-fields and $VARS in
        # outtmpl, which would mangle folders such as "100% Music".
        "outtmpl": template,
        "paths": {"home": str(Path(output_dir))},
        "noplaylist": not playlist,
        "format": chosen_format,
        "writethumbnail": wants_thumb,
        "writesubtitles": subtitles,
        "writeautomaticsub": bool(subtitles and auto_subtitles),
        "subtitleslangs": langs,
        "postprocessors": postprocessors,
        "windowsfilenames": True,
        "continuedl": bool(continuedl),
        "socket_timeout": 30,  # a stalled connection fails (and retries) instead of hanging
        "retries": max(0, int(retries)),
        "fragment_retries": max(0, int(fragment_retries)),
        "ignoreerrors": playlist,
        "quiet": True,
        "no_warnings": False,
    }
    if no_mtime:
        opts["updatetime"] = False  # don't stamp the file with the video's upload date
    if subtitles:
        opts["sleep_interval_subtitles"] = 3
    ff_bin = find_ffmpeg()
    if ff_bin:
        opts["ffmpeg_location"] = str(Path(ff_bin).parent)
    if not audio_only:
        opts["merge_output_format"] = "mp4"
        opts["format_sort"] = ["res", "ext:mp4:m4a"]

    _apply_auth_and_net(
        opts,
        proxy=proxy,
        cookies_file=cookies_file,
        cookies_from_browser=cookies_from_browser,
    )

    if download_archive and str(download_archive).strip():
        arch_path = Path(str(download_archive).strip())
        arch_path.parent.mkdir(parents=True, exist_ok=True)
        opts["download_archive"] = str(arch_path)

    if ratelimit_kbps and int(ratelimit_kbps) > 0:
        opts["ratelimit"] = int(ratelimit_kbps) * 1024
    if use_aria2c:
        if aria2c_path():
            n = max(1, min(16, int(aria2c_connections)))
            opts["external_downloader"] = {"default": "aria2c"}
            opts["external_downloader_args"] = {"aria2c": ["-x", str(n), "-s", str(n), "-k", "1M"]}
        else:
            log.warning("aria2c was requested but is not installed or not on PATH; using the built-in downloader.")

    start_s = parse_time_to_seconds(clip_start or "")
    end_s = parse_time_to_seconds(clip_end or "")
    if start_s is not None or end_s is not None:
        s_val = start_s if start_s is not None else 0.0
        e_val = end_s if end_s is not None else float("inf")
        if e_val <= s_val:
            raise ValueError("Clip end time must be greater than start time.")
        range_fn = getattr(getattr(yt_dlp, "utils", None), "download_range_func", None)
        if callable(range_fn):
            opts["download_ranges"] = range_fn(None, [(s_val, e_val)])
        else:
            opts["download_ranges"] = lambda _info, _ydl, _s=s_val, _e=e_val: [
                {"start_time": _s, "end_time": _e}
            ]
        opts["force_keyframes_at_cuts"] = True

    if playlist_items:
        opts["playlist_items"] = playlist_items
    if progress_hook:
        opts["progress_hooks"] = [progress_hook]
    if postprocessor_hook:
        opts["postprocessor_hooks"] = [postprocessor_hook]
    return opts


def download(
    url: str,
    output_dir: Path | str = "downloads",
    *,
    error_sink: Callable[[str], None] | None = None,
    log_sink: Callable[[str], None] | None = None,
    **kwargs: Any,
) -> int:
    """Download a video or playlist. Returns 0 on success, non-zero if something failed.

    `error_sink` receives yt-dlp's error messages (useful for playlists, where
    ``ignoreerrors`` turns per-item failures into just a non-zero return code).
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    opts = build_options(out, **kwargs)
    opts["logger"] = _YtdlpLogger(on_error=error_sink, on_line=log_sink)
    with _ydl(**opts) as ydl:
        return ydl.download([url])


def kill_child_processes() -> int:
    """Kill ffmpeg/ffprobe (any child process) spawned by this app. Returns how many were killed.

    yt-dlp gives no handle to its subprocesses, so on shutdown this is the only way to stop a
    long merge/convert instead of leaving the app hanging or an orphaned ffmpeg running.
    Needs psutil; without it this is a no-op.
    """
    try:
        import psutil
    except ImportError:
        return 0
    killed = 0
    try:
        children = psutil.Process().children(recursive=True)
    except psutil.Error:
        return 0
    for proc in children:
        try:
            proc.kill()
            killed += 1
        except psutil.Error:
            pass
    return killed


_URL_RE = re.compile(r"https?://[^\s/$.?#][^\s]*", re.IGNORECASE)
UNAVAILABLE_TITLES = ("[Private video]", "[Deleted video]")


def looks_like_url(text: str) -> bool:
    """True for a single http(s) link (no spaces); used to filter batch-import lines."""
    return _URL_RE.fullmatch((text or "").strip()) is not None


def is_unavailable_title(title: str) -> bool:
    """Private/deleted playlist entries can't be downloaded."""
    return (title or "").strip() in UNAVAILABLE_TITLES


def csv_safe_cell(text: str) -> str:
    """Neutralize spreadsheet formulas: a leading = + - @ (or tab/CR) would be executed by Excel."""
    s = str(text)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def compress_indices_to_spec(indices: list[int], total: int) -> str | None:
    if total <= 0:
        return None
    uniq = sorted({i for i in indices if 1 <= i <= total})
    if not uniq:
        return ""
    if len(uniq) == total:
        return None

    ranges: list[str] = []
    start = prev = uniq[0]
    for idx in uniq[1:]:
        if idx == prev + 1:
            prev = idx
        else:
            ranges.append(f"{start}-{prev}" if prev > start else f"{start}")
            start = prev = idx
    ranges.append(f"{start}-{prev}" if prev > start else f"{start}")
    return ",".join(ranges)


def parse_indices_spec(spec: str, total: int) -> set[int]:
    raw = (spec or "").strip()
    if not raw or total <= 0:
        return set(range(1, total + 1))
    selected: set[int] = set()
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        if "-" in token:
            a_s, b_s = token.split("-", 1)
            a_s, b_s = a_s.strip(), b_s.strip()
            start = int(a_s) if a_s.isdigit() else 1
            end = int(b_s) if b_s.isdigit() else total
            if start <= end:
                for n in range(max(1, start), min(total, end) + 1):
                    selected.add(n)
        elif token.isdigit():
            n = int(token)
            if 1 <= n <= total:
                selected.add(n)
    return selected
