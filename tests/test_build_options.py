import pytest

import ytcore


def _pp_keys(opts):
    return [p["key"] for p in opts["postprocessors"]]


def test_sponsorblock_adds_postprocessors(tmp_path):
    opts = ytcore.build_options(tmp_path, sponsorblock_remove=True)
    assert {"SponsorBlock", "ModifyChapters"} <= set(_pp_keys(opts))
    assert "SponsorBlock" not in _pp_keys(ytcore.build_options(tmp_path))


def test_cookies_file_beats_browser(tmp_path):
    cf = tmp_path / "c.txt"
    cf.write_text("x")
    opts = ytcore.build_options(tmp_path, cookies_file=str(cf), cookies_from_browser="firefox")
    assert opts["cookiefile"] == str(cf) and "cookiesfrombrowser" not in opts
    opts = ytcore.build_options(tmp_path, cookies_from_browser="firefox")
    assert opts["cookiesfrombrowser"] == ("firefox",)


def test_invalid_proxy_audio_and_cookie_browser_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, proxy="127.0.0.1:8080")
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, audio_format="exe")
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, cookies_from_browser="netscape")
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, cookies_file=str(tmp_path / "missing.txt"))


def test_open_url_rejects_malformed_proxy_instead_of_going_direct():
    with pytest.raises(ValueError):
        ytcore._open_url("https://example.com", proxy="127.0.0.1:8080")


def test_archive_creates_parent_dir(tmp_path):
    arch = tmp_path / "sub" / "archive.txt"
    opts = ytcore.build_options(tmp_path, download_archive=str(arch))
    assert opts["download_archive"] == str(arch) and arch.parent.is_dir()


def test_clip_range_and_validation(tmp_path):
    opts = ytcore.build_options(tmp_path, clip_start="0:10", clip_end="0:20")
    assert callable(opts["download_ranges"]) and opts["force_keyframes_at_cuts"]
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, clip_start="1:00", clip_end="0:30")


def test_socket_timeout_is_set(tmp_path):
    assert ytcore.build_options(tmp_path)["socket_timeout"] == 30


def test_manual_format_selector_is_used_and_validated(tmp_path):
    assert ytcore.build_options(tmp_path, manual_format="137+bestaudio/best")["format"] == "137+bestaudio/best"
    assert ytcore.build_options(tmp_path, audio_only=True, manual_format="137")["format"] == "bestaudio/best"
    with pytest.raises(ValueError):
        ytcore.build_options(tmp_path, manual_format="137; rm")


def test_kill_child_processes_stops_children():
    import subprocess
    import sys

    pytest.importorskip("psutil")
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    assert ytcore.kill_child_processes() >= 1
    p.wait(timeout=5)
    assert p.returncode is not None


def _modify_chapters(opts):
    return next(p for p in opts["postprocessors"] if p["key"] == "ModifyChapters")


def test_sponsorblock_uses_the_chosen_categories(tmp_path):
    opts = ytcore.build_options(tmp_path, sponsorblock_remove=True, sponsorblock_categories="intro,outro")
    sb = next(p for p in opts["postprocessors"] if p["key"] == "SponsorBlock")
    assert sb["categories"] == ["intro", "outro"]
    assert _modify_chapters(opts)["remove_sponsor_segments"] == ["intro", "outro"]


def test_sponsorblock_mark_keeps_the_video_whole(tmp_path):
    opts = ytcore.build_options(tmp_path, sponsorblock_remove=True, sponsorblock_action="mark")
    assert _modify_chapters(opts)["remove_sponsor_segments"] == []
    assert "SponsorBlock" in _pp_keys(opts)  # the segments are still fetched, to become chapters


def test_no_mtime_only_when_requested(tmp_path):
    assert ytcore.build_options(tmp_path, no_mtime=True)["updatetime"] is False
    assert "updatetime" not in ytcore.build_options(tmp_path)


def test_playlist_template_index_padding_and_folder():
    t = ytcore.build_output_template
    assert t(playlist=True) == "%(playlist_title).80s/%(playlist_index)02d - %(title).120s.%(ext)s"
    assert t(playlist=True, playlist_index_pad="auto").startswith("%(playlist_title).80s/%(playlist_index)s - ")
    assert t(playlist=True, playlist_index_pad="off").startswith("%(playlist_title).80s/%(playlist_index)d - ")
    assert t(playlist=True, playlist_subfolder=False) == "%(playlist_index)02d - %(title).120s.%(ext)s"
    assert t(playlist=False, playlist_subfolder=False) == "%(title).120s.%(ext)s"  # single videos unaffected
    assert ytcore.preview_filename(playlist=True, playlist_subfolder=False) == "01 - Video Title.mp4"


# ----- aria2c -----
def test_aria2c_is_off_by_default(tmp_path):
    opts = ytcore.build_options(tmp_path)
    assert "external_downloader" not in opts and "external_downloader_args" not in opts


def test_aria2c_sets_external_downloader_with_clamped_connections(tmp_path, monkeypatch):
    monkeypatch.setattr(ytcore, "aria2c_path", lambda: "/usr/bin/aria2c")
    opts = ytcore.build_options(tmp_path, use_aria2c=True, aria2c_connections=4)
    assert opts["external_downloader"] == {"default": "aria2c"}
    assert opts["external_downloader_args"] == {"aria2c": ["-x", "4", "-s", "4", "-k", "1M"]}
    big = ytcore.build_options(tmp_path, use_aria2c=True, aria2c_connections=99)
    assert big["external_downloader_args"]["aria2c"][1] == "16"
    small = ytcore.build_options(tmp_path, use_aria2c=True, aria2c_connections=0)
    assert small["external_downloader_args"]["aria2c"][1] == "1"


def test_aria2c_requested_but_missing_falls_back_to_builtin(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(ytcore, "aria2c_path", lambda: None)
    with caplog.at_level("WARNING", logger="ytdl.core"):
        opts = ytcore.build_options(tmp_path, use_aria2c=True)
    assert "external_downloader" not in opts
    assert any("aria2c" in r.getMessage() for r in caplog.records)
