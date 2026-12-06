import json

import pytest

import presets
import settings
from presets import PresetError, PresetStore


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    f = tmp_path / "cfg" / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS_FILE", f)
    monkeypatch.setattr(settings, "_LEGACY_SETTINGS_FILE", tmp_path / "legacy.json")
    return f


def _s(**over):
    return {**settings.default_settings(), **over}


def test_preset_keys_are_real_settings_and_exclude_sensitive_ones():
    defaults = settings.default_settings()
    assert set(presets.PRESET_KEYS) <= set(defaults)
    for key in ("theme", "font_scale", "proxy", "cookies_file", "cookies_from_browser", "archive_file"):
        assert key not in presets.PRESET_KEYS


def test_snapshot_keeps_only_preset_keys_and_coerces_values():
    snap = presets.snapshot(_s(theme="light", proxy="http://u:p@h:1", workers="99", retries="x"))
    assert set(snap) == set(presets.PRESET_KEYS)
    assert snap["workers"] == 8  # clamped by the settings validator
    assert snap["retries"] == settings.default_settings()["retries"]


def test_apply_preset_only_touches_preset_keys():
    current = _s(theme="light", proxy="http://h:1", workers=2, audio_format="mp3")
    result = presets.apply_preset(current, {"workers": 5, "audio_format": "opus", "theme": "dark"})
    assert result["workers"] == 5 and result["audio_format"] == "opus"
    assert result["theme"] == "light" and result["proxy"] == "http://h:1"
    assert current["workers"] == 2  # input is not mutated


def test_matches_ignores_non_preset_keys():
    assert presets.matches(_s(theme="light"), _s(theme="dark"))
    assert not presets.matches(_s(workers=2), _s(workers=3))


def test_create_get_and_find_match():
    store = PresetStore()
    assert store.create("  Music   only ", _s(audio_format="opus")) == "Music only"
    assert store.names() == ["Music only"]
    assert store.get("Music only")["audio_format"] == "opus"
    assert store.find_match(_s(audio_format="opus", theme="light")) == "Music only"
    assert store.find_match(_s(audio_format="m4a")) is None


def test_create_rejects_blank_long_duplicate_name_and_duplicate_content():
    store = PresetStore()
    with pytest.raises(PresetError):
        store.create("   ", _s())
    with pytest.raises(PresetError):
        store.create("x" * (presets.MAX_NAME_LEN + 1), _s())
    store.create("A", _s(workers=2))
    with pytest.raises(PresetError, match="already exists"):
        store.create("A", _s(workers=4))
    with pytest.raises(PresetError, match="already contains"):
        store.create("B", _s(workers=2))
    assert store.names() == ["A"]


def test_overwrite_replaces_content_but_refuses_another_presets_content():
    store = PresetStore()
    store.create("A", _s(workers=2))
    store.create("B", _s(workers=4))
    store.overwrite("A", _s(workers=6))
    assert store.get("A")["workers"] == 6
    with pytest.raises(PresetError, match="already contains"):
        store.overwrite("A", _s(workers=4))
    store.overwrite("B", _s(workers=4))  # same content as itself is fine
    with pytest.raises(PresetError):
        store.overwrite("missing", _s())


def test_rename_keeps_position_and_validates():
    store = PresetStore()
    store.create("A", _s(workers=1))
    store.create("B", _s(workers=2))
    store.create("C", _s(workers=3))
    assert store.rename("B", " Beta ") == "Beta"
    assert store.names() == ["A", "Beta", "C"]
    assert store.rename("Beta", "Beta") == "Beta"
    with pytest.raises(PresetError, match="already exists"):
        store.rename("Beta", "C")
    with pytest.raises(PresetError):
        store.rename("Beta", "")
    with pytest.raises(PresetError):
        store.rename("nope", "X")


def test_delete():
    store = PresetStore()
    store.create("A", _s(workers=1))
    store.delete("A")
    assert len(store) == 0 and "A" not in store
    with pytest.raises(PresetError):
        store.delete("A")


def test_get_returns_a_copy():
    store = PresetStore()
    store.create("A", _s(workers=2))
    store.get("A")["workers"] = 8
    assert store.get("A")["workers"] == 2


def test_save_and_load_roundtrip(cfg):
    store = PresetStore()
    store.create("Fast", _s(workers=8, ratelimit_kbps=0))
    store.create("Quiet", _s(workers=1, ratelimit_kbps=500))
    assert presets.save_presets(store)
    assert presets.presets_file() == cfg.parent / "presets.json"
    loaded = presets.load_presets()
    assert loaded.names() == ["Fast", "Quiet"]
    assert loaded.get("Quiet") == store.get("Quiet")


def test_saving_an_empty_store_removes_the_file(cfg):
    store = PresetStore()
    store.create("A", _s(workers=2))
    presets.save_presets(store)
    assert presets.presets_file().exists()
    store.delete("A")
    assert presets.save_presets(store)
    assert not presets.presets_file().exists()


def test_load_missing_or_corrupt_file_gives_empty_store(cfg):
    assert presets.load_presets().names() == []
    cfg.parent.mkdir(parents=True)
    presets.presets_file().write_text("{not json", encoding="utf-8")
    assert presets.load_presets().names() == []


def test_loader_skips_malformed_entries_and_sanitizes_data(cfg):
    cfg.parent.mkdir(parents=True)
    presets.presets_file().write_text(
        json.dumps([
            {"name": "ok", "data": {"workers": "99", "theme": "light"}},
            {"name": "", "data": {}},
            {"name": 5, "data": {}},
            {"name": "nodata"},
            "junk",
        ]),
        encoding="utf-8",
    )
    store = presets.load_presets()
    assert store.names() == ["ok"]
    assert store.get("ok")["workers"] == 8
    assert "theme" not in store.get("ok")


def test_save_failure_returns_false(cfg, monkeypatch):
    store = PresetStore()
    store.create("A", _s(workers=2))

    def boom(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(presets.settings, "atomic_write_private_text", boom)
    assert presets.save_presets(store) is False
    assert not presets.presets_file().with_suffix(".json.tmp").exists()
