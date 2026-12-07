import json

import pytest

import settings


@pytest.fixture()
def cfg(tmp_path, monkeypatch):
    f = tmp_path / "cfg" / "settings.json"
    monkeypatch.setattr(settings, "SETTINGS_FILE", f)
    monkeypatch.setattr(settings, "_LEGACY_SETTINGS_FILE", tmp_path / "legacy.json")
    return f


def test_defaults_when_missing(cfg):
    s = settings.load_settings()
    assert s["workers"] == 3
    assert s["output_dir"] == settings.DEFAULT_OUTPUT_DIR
    assert s["archive_file"] == str(cfg.parent / "download_archive.txt")


def test_invalid_values_are_coerced(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({
        "workers": "abc", "retries": 999, "font_scale": -50, "theme": "neon",
        "use_archive": "yes", "proxy": 5, "output_dir": "  ",
    }))
    s = settings.load_settings()
    assert s["workers"] == 3
    assert s["retries"] == 25
    assert s["font_scale"] == -2
    assert s["theme"] == "dark"
    assert s["use_archive"] is False
    assert s["proxy"] == ""
    assert s["output_dir"] == settings.DEFAULT_OUTPUT_DIR


def test_choice_values_are_normalized_and_validated(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({
        "audio_format": "OPUS", "cookies_from_browser": "Firefox",
        "naming_preset": "bogus", "theme": "DARK",
    }))
    s = settings.load_settings()
    assert s["audio_format"] == "opus"
    assert s["cookies_from_browser"] == "firefox"
    assert s["naming_preset"] == "default"
    assert s["theme"] == "dark"


def test_fetch_workers_and_new_themes_validate(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"fetch_workers": 99, "theme": "graphite_pro"}))
    s = settings.load_settings()
    assert s["fetch_workers"] == 6
    assert s["theme"] == "graphite_pro"


def test_playlist_selections_persist_between_sessions(cfg, monkeypatch):
    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", cfg.parent / "playlist_selections.json")
    assert settings.load_playlist_selection("https://example.com/album/x", 5) is None
    settings.save_playlist_selection("https://example.com/album/x", [5, 2, 2, 99])
    assert settings.load_playlist_selection("https://example.com/album/x", 5) == [2, 5]


def test_playlist_selection_shared_across_youtube_link_forms(cfg, monkeypatch):
    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", cfg.parent / "playlist_selections.json")
    playlist_url = "https://www.youtube.com/playlist?list=PLTEST"
    watch_url = "https://www.youtube.com/watch?v=abc123&list=PLTEST&index=2"
    music_url = "https://music.youtube.com/watch?v=abc123&list=PLTEST"
    settings.save_playlist_selection(playlist_url, [1, 3, 5])
    assert settings.load_playlist_selection(watch_url, 5) == [1, 3, 5]
    assert settings.load_playlist_selection(music_url, 5) == [1, 3, 5]
    # And the other way round: saving under a watch link restores under the playlist link.
    settings.save_playlist_selection(watch_url, [2, 4])
    assert settings.load_playlist_selection(playlist_url, 5) == [2, 4]
    # A different playlist is still a different selection.
    assert settings.load_playlist_selection("https://www.youtube.com/playlist?list=PLOTHER", 5) is None
    # Selections saved before the playlist-id key existed (raw URL as the key)
    # still load when the same link form is pasted again.
    legacy_file = cfg.parent / "playlist_selections.json"
    legacy_file.write_text(
        json.dumps({"https://www.youtube.com/playlist?list=PLOLD": [1, 4]}), encoding="utf-8"
    )
    assert settings.load_playlist_selection("https://www.youtube.com/playlist?list=PLOLD", 5) == [1, 4]


def test_playlist_state_keeps_queued_items_separate_from_ticks(cfg, monkeypatch):
    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", cfg.parent / "playlist_selections.json")
    url = "https://www.youtube.com/playlist?list=PLTEST"
    settings.save_playlist_selection(url, [], queued=[1, 2, 3])
    assert settings.load_playlist_state(url, 5) == ([], [1, 2, 3])
    # Queued items are never also ticked, even if saved that way.
    settings.save_playlist_selection(url, [1, 4, 5], queued=[1, 2, 3])
    assert settings.load_playlist_state(url, 5) == ([4, 5], [1, 2, 3])
    assert settings.load_playlist_selection(url, 5) == [4, 5]
    # Indices past the end of a shorter playlist are dropped.
    assert settings.load_playlist_state(url, 4) == ([4], [1, 2, 3])
    # Closing the card forgets the queued marks but keeps the ticks.
    settings.clear_playlist_queued(url)
    assert settings.load_playlist_state(url, 5) == ([4, 5], [])
    # Entries written before queued tracking are plain lists: ticks, nothing queued.
    legacy_file = cfg.parent / "playlist_selections.json"
    legacy_file.write_text(json.dumps({"https://example.com/album/z": [2, 5]}), encoding="utf-8")
    assert settings.load_playlist_state("https://example.com/album/z", 5) == ([2, 5], [])


def test_corrupt_json_falls_back_to_defaults(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text("{not json")
    assert settings.load_settings()["workers"] == 3


def test_non_dict_json_ignored(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text("[1, 2]")
    assert settings.load_settings()["theme"] == "dark"


def test_unknown_keys_dropped(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"workers": 5, "evil": 1}))
    s = settings.load_settings()
    assert s["workers"] == 5 and "evil" not in s


def test_save_roundtrip_is_atomic(cfg):
    data = settings.load_settings()
    data["workers"] = 7
    settings.save_settings(data)
    assert settings.load_settings()["workers"] == 7
    assert not cfg.with_suffix(".json.tmp").exists()


def test_legacy_file_is_read(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps({"workers": 6}))
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "new" / "settings.json")
    monkeypatch.setattr(settings, "_LEGACY_SETTINGS_FILE", legacy)
    assert settings.load_settings()["workers"] == 6


def test_legacy_subtitles_migrated_to_separate_en_fa(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"subtitles": True, "sub_langs": "en,fa"}))
    s = settings.load_settings()
    assert s["subtitles_en"] is True
    assert s["subtitles_fa"] is True
    assert s["auto_subtitles"] is True


def test_separate_en_fa_subtitles_respected(cfg):
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"subtitles_en": True, "subtitles_fa": False, "auto_subtitles": False}))
    s = settings.load_settings()
    assert s["subtitles_en"] is True
    assert s["subtitles_fa"] is False
    assert s["auto_subtitles"] is False


def test_crash_hooks_log_uncaught_exceptions(caplog, monkeypatch):
    import logging
    import sys
    import threading
    from types import SimpleNamespace

    monkeypatch.setattr(sys, "__excepthook__", lambda *a: None)
    settings.install_crash_hooks()
    assert sys.excepthook is settings._handle_uncaught_exception
    assert threading.excepthook is settings._handle_thread_exception

    with caplog.at_level(logging.CRITICAL, logger="ytdl.crash"):
        try:
            raise ValueError("boom-main")
        except ValueError as exc:
            settings._handle_uncaught_exception(type(exc), exc, exc.__traceback__)

        try:
            raise RuntimeError("boom-worker")
        except RuntimeError as exc:
            args = SimpleNamespace(
                exc_type=type(exc),
                exc_value=exc,
                exc_traceback=exc.__traceback__,
                thread=SimpleNamespace(name="ytdl_0"),
            )
            settings._handle_thread_exception(args)

    assert any("Uncaught exception" in r.message for r in caplog.records)
    assert any("ytdl_0" in r.message for r in caplog.records)


def test_defaults_are_single_source_of_truth(cfg):
    assert set(settings.load_settings()) == set(settings.default_settings())
    assert settings.validate_settings({}) == settings.default_settings()


def test_jobs_save_load_and_clear(cfg):
    assert settings.load_jobs() == []
    settings.save_jobs([{"url": "https://x", "output_dir": "o"}, {"bad": 1}])
    assert settings.load_jobs() == [{"url": "https://x", "output_dir": "o"}]
    settings.save_jobs([])
    assert not settings.jobs_file().exists()


def test_clear_archive_file(tmp_path):
    f = tmp_path / "archive.txt"
    f.write_text("youtube abc\n")
    settings.clear_archive_file(f)
    assert not f.exists()
    settings.clear_archive_file(f)  # already gone: no error


def test_new_download_options_have_safe_defaults_and_are_validated():
    d = settings.default_settings()
    assert d["clipboard_autofill"] is True and d["no_mtime"] is False
    assert d["playlist_subfolder"] is True and d["playlist_index_pad"] == "2"
    assert d["sponsorblock_action"] == "remove"
    bad = settings.validate_settings(
        {**d, "playlist_index_pad": "7", "sponsorblock_action": "x", "sponsorblock_categories": "nope, intro ,"}
    )
    assert bad["playlist_index_pad"] == "2" and bad["sponsorblock_action"] == "remove"
    assert bad["sponsorblock_categories"] == "intro"  # unknown names dropped
    assert settings.normalize_sponsorblock_categories("") == settings.DEFAULT_SPONSORBLOCK_CATEGORIES
    assert settings.normalize_sponsorblock_categories("outro,sponsor") == "sponsor,outro"  # fixed order


def test_aria2c_defaults_and_range(cfg):
    s = settings.load_settings()
    assert s["use_aria2c"] is False and s["aria2c_connections"] == 6
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"use_aria2c": "yes", "aria2c_connections": 500}))
    s = settings.load_settings()
    assert s["use_aria2c"] is False and s["aria2c_connections"] == 16


def test_ffmpeg_path_defaults_to_blank_and_survives_validation():
    path = "/opt/ffmpeg/bin/ffmpeg"
    assert settings.default_settings()["ffmpeg_path"] == ""
    assert settings.validate_settings({"ffmpeg_path": path})["ffmpeg_path"] == path
    assert settings.validate_settings({"ffmpeg_path": 5})["ffmpeg_path"] == ""
