"""Named snapshots of the download settings (Qt-free so it is unit-testable).

Idea borrowed from ytdlp-interface's "Config presets" (MIT, https://github.com/ErrorFlynn/ytdlp-interface):
a preset is a snapshot of the download-related settings that can be created, overwritten, loaded,
renamed and deleted, and the preset that equals the current settings is highlighted.

Presets live in their own file (next to settings.json) so the flat, strictly validated settings file
never has to carry nested data.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import settings

log = logging.getLogger("ytdl.presets")

# Only settings that describe *how to download*. Appearance (theme, font_scale), anything that can
# hold credentials or is machine-specific (proxy, cookies_*, archive_file) and UI conveniences
# (clipboard_autofill) are deliberately left out, so loading a preset never changes them.
PRESET_KEYS: tuple[str, ...] = (
    "output_dir",
    "workers",
    "audio_format",
    "save_thumbnail",
    "embed_thumbnail",
    "subtitles_en",
    "subtitles_fa",
    "auto_subtitles",
    "extra_sub_langs",
    "continuedl",
    "retries",
    "fragment_retries",
    "naming_preset",
    "filename_prefix",
    "filename_suffix",
    "custom_template",
    "use_archive",
    "ratelimit_kbps",
    "use_aria2c",
    "aria2c_connections",
    "sponsorblock_remove",
    "sponsorblock_action",
    "sponsorblock_categories",
    "playlist_index_pad",
    "playlist_subfolder",
    "no_mtime",
)

MAX_NAME_LEN = 60


class PresetError(ValueError):
    """A preset operation was refused; the message is meant to be shown to the user."""


def presets_file() -> Path:
    return settings.SETTINGS_FILE.parent / "presets.json"


def snapshot(values: Mapping[str, Any]) -> dict[str, Any]:
    """The preset-relevant part of a settings dict, coerced to valid types and ranges."""
    merged = settings.default_settings()
    merged.update({k: values[k] for k in PRESET_KEYS if k in values})
    clean = settings.validate_settings(merged)
    return {k: clean[k] for k in PRESET_KEYS}


def apply_preset(current: Mapping[str, Any], preset: Mapping[str, Any]) -> dict[str, Any]:
    """`current` with the preset's keys laid over it; every other setting is kept as it is."""
    merged = dict(current)
    merged.update(snapshot(preset))
    return merged


def matches(current: Mapping[str, Any], preset: Mapping[str, Any]) -> bool:
    """True when the current settings already equal the preset (on the preset keys only)."""
    return snapshot(current) == snapshot(preset)


def clean_name(name: object) -> str:
    """Trim and validate a preset name; raises PresetError when it can't be used."""
    text = " ".join(str(name or "").split())
    if not text:
        raise PresetError("The preset name can't be empty.")
    if len(text) > MAX_NAME_LEN:
        raise PresetError(f"The preset name can't be longer than {MAX_NAME_LEN} characters.")
    return text


class PresetStore:
    """Ordered name -> snapshot mapping with the same rules as the upstream presets page."""

    def __init__(self, items: Iterable[tuple[str, Mapping[str, Any]]] = ()) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        for name, data in items:
            try:
                self._items[clean_name(name)] = snapshot(data)
            except PresetError:
                continue

    # ----- reading -----
    def names(self) -> list[str]:
        return list(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, name: object) -> bool:
        return name in self._items

    def get(self, name: str) -> dict[str, Any]:
        try:
            return dict(self._items[name])
        except KeyError:
            raise PresetError(f"There is no preset named “{name}”.") from None

    def find_match(self, current: Mapping[str, Any]) -> str | None:
        """Name of the first preset equal to the current settings, if any."""
        snap = snapshot(current)
        for name, data in self._items.items():
            if data == snap:
                return name
        return None

    # ----- changing -----
    def _refuse_duplicate_content(self, snap: dict[str, Any], *, ignore: str | None = None) -> None:
        for name, data in self._items.items():
            if name != ignore and data == snap:
                raise PresetError(f"The preset “{name}” already contains these settings.")

    def create(self, name: str, current: Mapping[str, Any]) -> str:
        """Add a new preset from the current settings and return its (cleaned) name."""
        key = clean_name(name)
        if key in self._items:
            raise PresetError(f"A preset named “{key}” already exists.")
        snap = snapshot(current)
        self._refuse_duplicate_content(snap)
        self._items[key] = snap
        return key

    def overwrite(self, name: str, current: Mapping[str, Any]) -> None:
        """Replace an existing preset with the current settings."""
        if name not in self._items:
            raise PresetError(f"There is no preset named “{name}”.")
        snap = snapshot(current)
        self._refuse_duplicate_content(snap, ignore=name)
        self._items[name] = snap

    def rename(self, old: str, new: str) -> str:
        """Rename while keeping the preset's position in the list; returns the cleaned new name."""
        if old not in self._items:
            raise PresetError(f"There is no preset named “{old}”.")
        key = clean_name(new)
        if key == old:
            return key
        if key in self._items:
            raise PresetError(f"A preset named “{key}” already exists.")
        self._items = {(key if n == old else n): d for n, d in self._items.items()}
        return key

    def delete(self, name: str) -> None:
        if name not in self._items:
            raise PresetError(f"There is no preset named “{name}”.")
        del self._items[name]

    # ----- persistence -----
    def to_json(self) -> list[dict[str, Any]]:
        return [{"name": name, "data": dict(data)} for name, data in self._items.items()]

    @classmethod
    def from_json(cls, raw: object) -> PresetStore:
        """Tolerant loader: anything malformed is skipped instead of raising."""
        items: list[tuple[str, Mapping[str, Any]]] = []
        if isinstance(raw, list):
            for entry in raw:
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) and isinstance(
                    entry.get("data"), dict
                ):
                    items.append((entry["name"], entry["data"]))
        return cls(items)


def load_presets() -> PresetStore:
    try:
        raw = json.loads(presets_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PresetStore()
    return PresetStore.from_json(raw)


def save_presets(store: PresetStore) -> bool:
    """Atomic write (temp file + replace); an empty store removes the file. Returns success."""
    path = presets_file()
    try:
        if not len(store):
            path.unlink(missing_ok=True)
            return True
        settings.atomic_write_private_text(
            path, json.dumps(store.to_json(), indent=2, ensure_ascii=False)
        )
        return True
    except OSError as exc:
        log.error("Could not save presets to %s: %s", path, exc)
        return False
