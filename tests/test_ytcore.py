import io
import zipfile
from pathlib import Path

import pytest

import ytcore
from ytcore import (
    Quality,
    build_format,
    build_options,
    build_output_template,
    compress_indices_to_spec,
    parse_indices_spec,
    parse_qualities,
    parse_subtitles,
    parse_time_to_seconds,
)


class TestParseTime:
    @pytest.mark.parametrize(
        "text, expected",
        [("", None), ("   ", None), ("45", 45.0), ("1:30", 90.0), ("1:02:03", 3723.0), ("0:00.5", 0.5)],
    )
    def test_valid(self, text, expected):
        assert parse_time_to_seconds(text) == expected

    @pytest.mark.parametrize("text", ["abc", "1:2:3:4", "-5", "1:-2", "nan", "inf", "1e3", "0:nan", "1:", ":30"])
    def test_invalid(self, text):
        with pytest.raises(ValueError):
            parse_time_to_seconds(text)


class TestIndices:
    def test_compress_ranges(self):
        assert compress_indices_to_spec([1, 2, 3, 5, 7, 8], 10) == "1-3,5,7-8"

    def test_compress_all_selected_returns_none(self):
        assert compress_indices_to_spec([1, 2, 3], 3) is None

    def test_compress_nothing_selected(self):
        assert compress_indices_to_spec([99], 3) == ""

    def test_compress_ignores_out_of_range_and_dupes(self):
        assert compress_indices_to_spec([0, 2, 2, 4, 11], 5) == "2,4"

    def test_parse_roundtrip(self):
        picked = [1, 2, 3, 6, 9, 10]
        spec = compress_indices_to_spec(picked, 12)
        assert parse_indices_spec(spec, 12) == set(picked)

    def test_parse_open_ranges_and_garbage(self):
        assert parse_indices_spec("-2,4-", 5) == {1, 2, 4, 5}
        assert parse_indices_spec("x,3,,9", 5) == {3}

    def test_parse_empty_means_all(self):
        assert parse_indices_spec("", 3) == {1, 2, 3}


class TestFormat:
    def test_height_filter(self):
        assert build_format(720) == "bv*[height<=720]+ba/b[height<=720]"

    def test_no_height(self):
        assert build_format(None) == "bv*+ba/b"

    def test_does_not_force_mp4_container_on_streams(self):
        # Regression: forcing [ext=mp4] capped 1440p/2160p at 1080p.
        assert "ext=mp4" not in build_format(2160)

    def test_video_options_prefer_resolution_then_mp4(self, tmp_path):
        opts = build_options(tmp_path)
        assert opts["format_sort"] == ["res", "ext:mp4:m4a"]
        assert opts["merge_output_format"] == "mp4"

    def test_audio_only_has_no_format_sort(self, tmp_path):
        opts = build_options(tmp_path, audio_only=True)
        assert opts["format"] == "bestaudio/best"
        assert "format_sort" not in opts

    def test_clip_end_must_follow_start(self, tmp_path):
        with pytest.raises(ValueError):
            build_options(tmp_path, clip_start="1:00", clip_end="0:30")

    def test_playlist_enables_ignoreerrors(self, tmp_path):
        assert build_options(tmp_path, playlist=True)["ignoreerrors"] is True
        assert build_options(tmp_path)["ignoreerrors"] is False


class TestOutputTemplate:
    def test_default_single(self):
        assert build_output_template() == "%(title).120s.%(ext)s"

    def test_default_playlist(self):
        assert build_output_template(playlist=True).startswith("%(playlist_title).80s/%(playlist_index)02d - ")

    def test_percent_in_prefix_is_escaped(self):
        assert build_output_template(filename_prefix="100% ").startswith("100%% ")

    def test_forbidden_chars_stripped(self):
        out = build_output_template(custom_filename='a/b:c*d?.mp4')
        # the extension is appended automatically, so a typed one must not be doubled
        assert out == "abcd.%(ext)s"

    def test_non_media_dot_in_quick_name_is_kept(self):
        assert build_output_template(custom_filename="v1.2 final") == "v1.2 final.%(ext)s"

    def test_quick_name_ignored_for_playlists(self):
        assert "myname" not in build_output_template(playlist=True, custom_filename="myname")

    def test_custom_template_strips_ext(self):
        out = build_output_template(naming_preset="custom", custom_template="%(id)s.%(ext)s")
        assert out == "%(id)s.%(ext)s"


class TestQualities:
    def test_groups_by_height_and_sorts_desc(self):
        fmts = [
            {"height": 720, "vcodec": "avc1", "fps": 30, "filesize": 10},
            {"height": 1080, "vcodec": "avc1", "fps": 30},
            {"height": 720, "vcodec": "vp9", "fps": 60, "filesize_approx": 20},
            {"height": None, "vcodec": "avc1"},
            {"height": 480, "vcodec": "none"},
        ]
        q = parse_qualities(fmts)
        assert [x.height for x in q] == [1080, 720]
        assert q[1] == Quality(720, 60, 20)
        assert q[1].label == "720p60"
        assert q[0].label == "1080p"

    def test_manual_formats_keep_exact_ids_and_merge_audio_for_video_only(self):
        fmts = [
            {"format_id": "137", "height": 1080, "vcodec": "avc1", "acodec": "none", "ext": "mp4", "filesize": 30},
            {"format_id": "18", "height": 360, "vcodec": "avc1", "acodec": "mp4a", "ext": "mp4", "filesize": 10},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a", "ext": "m4a"},
        ]
        opts = ytcore.parse_formats(fmts)
        assert [o.format_id for o in opts] == ["137", "18"]
        assert opts[0].selector == "137+bestaudio/best"
        assert opts[1].selector == "18"
        assert "1080p" in opts[0].label

    def test_format_labels_stay_short_for_dropdown_display(self):
        fmts = [
            {
                "format_id": "313",
                "height": 2160,
                "vcodec": "vp09.00.10.08",
                "acodec": "none",
                "ext": "webm",
                "format_note": "2160p, Premium content with extra description",
            },
            {
                "format_id": "401",
                "height": 2160,
                "vcodec": "av01.0.12M.08",
                "acodec": "none",
                "ext": "mp4",
                "format_note": "HDR",
            },
        ]
        opts = ytcore.parse_formats(fmts)
        assert opts[0].label == "2160p · WEBM · vp09"
        assert opts[1].label == "2160p · MP4 · av01 · HDR"
        assert all(len(o.label) <= 40 for o in opts)

    def test_generic_playlist_url_hints(self):
        assert ytcore.is_probably_playlist_url("https://example.com/album/test")
        assert ytcore.is_probably_playlist_url("https://youtube.com/watch?v=x&list=abc")
        assert not ytcore.is_probably_playlist_url("https://example.com/watch?v=x")


class TestProxyAndArchives:
    def test_socks_detection(self):
        assert ytcore._is_socks_proxy("socks5h://127.0.0.1:1080")
        assert not ytcore._is_socks_proxy("http://127.0.0.1:8080")

    def test_thumbnail_never_bypasses_socks_proxy(self, monkeypatch):
        def boom(*a, **k):
            raise AssertionError("must not make a direct connection")

        monkeypatch.setattr(ytcore.urllib.request, "urlopen", boom)
        assert ytcore.fetch_thumbnail_bytes("https://x/y.jpg", proxy="socks5://h:1") is None

    def test_zip_slip_blocked(self, tmp_path):
        import zipfile

        arc = tmp_path / "a.zip"
        with zipfile.ZipFile(arc, "w") as zf:
            zf.writestr("../evil.txt", "x")
        dest = tmp_path / "out"
        dest.mkdir()
        with pytest.raises(RuntimeError):
            ytcore._safe_extract_zip(arc, dest)
        assert not (tmp_path / "evil.txt").exists()

    def test_tar_sibling_prefix_blocked(self, tmp_path):
        # Regression: str.startswith() let "/x/out_evil" pass as inside "/x/out".
        import io
        import tarfile

        arc = tmp_path / "a.tar"
        with tarfile.open(arc, "w") as tf:
            data = b"x"
            info = tarfile.TarInfo("../out_evil/f.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        dest = tmp_path / "out"
        dest.mkdir()
        with pytest.raises(RuntimeError):
            ytcore._safe_extract_tar(arc, dest)


def test_ytdlp_outdated_by_age():
    from datetime import date

    today = date(2026, 12, 4)
    assert ytcore.ytdlp_outdated_message("2026.11.23", today) is None
    assert ytcore.ytdlp_outdated_message("2026.10.05", today) is None  # 60 days exactly
    msg = ytcore.ytdlp_outdated_message("2026.06.01", today)
    assert msg and "days old" in msg
    assert ytcore.ytdlp_outdated_message("2026.11.23.1", today) is None
    assert ytcore.ytdlp_outdated_message("unknown", today) is None


class TestFfmpegSpecAndChecksum:
    def test_macos_specs_configured(self):
        assert ("darwin", "x86_64") in ytcore.FFMPEG_SPECS
        assert ("darwin", "aarch64") in ytcore.FFMPEG_SPECS

    def test_sha256_parse_and_verify(self, tmp_path):
        f = tmp_path / "dummy.bin"
        f.write_bytes(b"hello ffmpeg")
        digest = ytcore._compute_sha256(f)

        manifest = f"{'0' * 64}  other.tar.xz\n{digest}  *target.tar.xz\n"
        assert ytcore._parse_sha256_text(manifest, "target.tar.xz") == digest
        assert ytcore._parse_sha256_text(manifest, "missing.tar.xz") is None
        assert ytcore._parse_sha256_text(digest) == digest
        powershell = f"Algorithm : SHA256\nHash      : {digest.upper()}\nPath      : C:\\deno.zip\n"
        assert ytcore._parse_sha256_text(powershell) == digest
        assert ytcore._parse_sha256_text("not-a-hash") is None

        ok_spec = ytcore.FfmpegSpec(url="https://example.invalid/a.zip", kind="zip", sha256=digest)
        ytcore._verify_archive_sha256(f, ok_spec, proxy="", timeout=5)

        bad_spec = ytcore.FfmpegSpec(url="https://example.invalid/a.zip", kind="zip", sha256="0" * 64)
        with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
            ytcore._verify_archive_sha256(f, bad_spec, proxy="", timeout=5)


class TestSubtitlesOptions:
    def test_subtitles_sets_sleep_interval_and_langs(self, tmp_path):
        opts = build_options(tmp_path, subtitles=True, sub_langs="en,fa", auto_subtitles=True)
        assert opts["writesubtitles"] is True
        assert opts["writeautomaticsub"] is True
        assert opts["subtitleslangs"] == ["en", "fa"]
        assert opts["sleep_interval_subtitles"] == 3

    def test_subtitles_auto_disabled(self, tmp_path):
        opts = build_options(tmp_path, subtitles=True, sub_langs="en", auto_subtitles=False)
        assert opts["writesubtitles"] is True
        assert opts["writeautomaticsub"] is False
        assert opts["subtitleslangs"] == ["en"]
        assert opts["sleep_interval_subtitles"] == 3

    def test_no_subtitles_has_no_sleep_interval(self, tmp_path):
        opts = build_options(tmp_path, subtitles=False)
        assert opts["writesubtitles"] is False
        assert opts["writeautomaticsub"] is False
        assert "sleep_interval_subtitles" not in opts


def test_ytdlp_logger_routes_levels(caplog):
    import logging

    logger = ytcore._YtdlpLogger()
    with caplog.at_level(logging.DEBUG, logger="ytdl.ytdlp"):
        logger.debug("[debug] internal trace")
        logger.debug("[download] 50%")
        logger.warning("rate limit soon")
        logger.error("ffmpeg failed")

    records = [(r.levelname, r.message) for r in caplog.records]
    assert ("DEBUG", "[debug] internal trace") in records
    assert ("INFO", "[download] 50%") in records
    assert ("WARNING", "rate limit soon") in records
    assert ("ERROR", "ffmpeg failed") in records


class TestFfprobeAndUpdate:
    def test_missing_ffprobe_warns_when_ffmpeg_present(self, monkeypatch):
        monkeypatch.setattr(ytcore, "find_ffmpeg", lambda: "/x/ffmpeg")
        monkeypatch.setattr(ytcore, "find_ffprobe", lambda: None)
        st = ytcore.check_dependencies()
        assert st.ffmpeg_available and not st.ffprobe_available
        assert any("ffprobe" in w for w in st.warnings)

    def test_both_present_no_ffprobe_warning(self, monkeypatch):
        monkeypatch.setattr(ytcore, "find_ffmpeg", lambda: "/x/ffmpeg")
        monkeypatch.setattr(ytcore, "find_ffprobe", lambda: "/x/ffprobe")
        assert not any("ffprobe" in w for w in ytcore.check_dependencies().warnings)

    def test_macos_has_extra_ffprobe_spec(self):
        assert ("darwin", "x86_64") in ytcore.FFPROBE_EXTRA_SPECS
        assert ("darwin", "aarch64") in ytcore.FFPROBE_EXTRA_SPECS

    def test_update_upgrades_default_extra(self, monkeypatch):
        from types import SimpleNamespace

        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            return SimpleNamespace(returncode=0, stdout="ok", stderr="")

        monkeypatch.setattr(ytcore.subprocess, "run", fake_run)
        monkeypatch.delattr(ytcore.sys, "frozen", raising=False)
        assert ytcore.update_yt_dlp() == (True, "ok")
        assert "yt-dlp[default]" in seen["cmd"]

    def test_update_timeout_and_missing_python_are_reported(self, monkeypatch):
        monkeypatch.delattr(ytcore.sys, "frozen", raising=False)

        def timeout_run(cmd, **kw):
            raise ytcore.subprocess.TimeoutExpired(cmd, kw.get("timeout", 0))

        monkeypatch.setattr(ytcore.subprocess, "run", timeout_run)
        ok, msg = ytcore.update_yt_dlp()
        assert not ok and "did not finish" in msg

        def oserr_run(cmd, **kw):
            raise OSError("boom")

        monkeypatch.setattr(ytcore.subprocess, "run", oserr_run)
        ok, msg = ytcore.update_yt_dlp()
        assert not ok and "boom" in msg


class TestFetchInfoPlaylist:
    def _fake_ydl(self, monkeypatch):
        class FakeYDL:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                return {
                    "_type": "playlist",
                    "title": "pl",
                    "entries": [
                        {"id": "a", "title": "[Private video]", "url": "https://x/a"},
                        {"id": "b", "title": "B", "url": "https://x/b"},
                    ],
                }

        monkeypatch.setattr(ytcore, "_ydl", lambda **kw: FakeYDL())

    def test_private_first_entry_does_not_break_fetch(self, monkeypatch):
        self._fake_ydl(monkeypatch)

        def extract(url, **kw):
            if url.endswith("/a"):
                raise RuntimeError("Private video")
            return {"formats": [{"height": 720, "vcodec": "avc1"}]}

        monkeypatch.setattr(ytcore, "_extract_video", extract)
        info = ytcore.fetch_info("https://x/playlist", playlist=True)
        assert info.is_playlist and info.count == 2
        assert [q.height for q in info.qualities] == [720]

    def test_all_probes_fail_still_returns_playlist(self, monkeypatch):
        self._fake_ydl(monkeypatch)

        def boom(url, **kw):
            raise RuntimeError("nope")

        monkeypatch.setattr(ytcore, "_extract_video", boom)
        info = ytcore.fetch_info("https://x/playlist", playlist=True)
        assert info.count == 2 and info.qualities == []


class TestTemplateSanitizing:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("../../x/%(title)s", "x/%(title)s"),
            ("/etc/%(id)s", "etc/%(id)s"),
            ("C:\\a\\%(id)s", "a/%(id)s"),
            ("%(title)s - %(id)s", "%(title)s - %(id)s"),
            ("%(uploader)s/%(title)s", "%(uploader)s/%(title)s"),
            ("%(duration>%H/%M)s", "%(duration>%H/%M)s"),  # slash inside a field is not a path
            ("..", ""),
        ],
    )
    def test_sanitize_template(self, raw, expected):
        assert ytcore.sanitize_template(raw) == expected

    def test_custom_template_cannot_escape_output_dir(self):
        out = build_output_template(naming_preset="custom", custom_template="../../evil/%(id)s")
        assert ".." not in out and out == "evil/%(id)s.%(ext)s"

    def test_empty_after_sanitizing_falls_back_to_default_title(self):
        out = build_output_template(naming_preset="custom", custom_template="../..")
        assert out == "%(title).120s.%(ext)s"


class TestTarLinks:
    def _tar(self, tmp_path, members):
        import io
        import tarfile

        arc = tmp_path / "l.tar"
        with tarfile.open(arc, "w") as tf:
            for name, kind, link in members:
                info = tarfile.TarInfo(name)
                if kind == "sym":
                    info.type, info.linkname = tarfile.SYMTYPE, link
                    tf.addfile(info)
                else:
                    data = b"x"
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
        dest = tmp_path / "out"
        dest.mkdir()
        return arc, dest

    def test_symlink_pointing_outside_is_blocked(self, tmp_path):
        arc, dest = self._tar(tmp_path, [("evil", "sym", "/etc/passwd")])
        with pytest.raises(RuntimeError, match="symlink"):
            ytcore._safe_extract_tar(arc, dest)

    def test_relative_symlink_escape_is_blocked(self, tmp_path):
        arc, dest = self._tar(tmp_path, [("d/evil", "sym", "../../outside")])
        with pytest.raises(RuntimeError, match="symlink"):
            ytcore._safe_extract_tar(arc, dest)

    def test_internal_symlink_is_allowed(self, tmp_path):
        arc, dest = self._tar(tmp_path, [("d/f.txt", "file", ""), ("d/ln", "sym", "f.txt")])
        ytcore._safe_extract_tar(arc, dest)
        assert (dest / "d" / "f.txt").is_file()


class TestFrozenAndErrors:
    def test_no_outdated_nag_in_frozen_build(self, monkeypatch):
        monkeypatch.setattr(ytcore, "find_ffmpeg", lambda: "/x/ffmpeg")
        monkeypatch.setattr(ytcore, "find_ffprobe", lambda: "/x/ffprobe")
        monkeypatch.setattr(ytcore, "ytdlp_outdated_message", lambda *a, **k: "OLD")
        monkeypatch.delattr(ytcore.sys, "frozen", raising=False)
        assert "OLD" in ytcore.check_dependencies().warnings
        monkeypatch.setattr(ytcore.sys, "frozen", True, raising=False)
        assert "OLD" not in ytcore.check_dependencies().warnings

    def test_logger_forwards_errors_to_sink(self):
        got: list[str] = []
        lg = ytcore._YtdlpLogger(on_error=got.append)
        lg.error("ERROR: boom")
        lg.warning("just a warning")
        assert got == ["ERROR: boom"]

    def test_logger_survives_a_raising_sink(self):
        def bad(_):
            raise RuntimeError("sink broke")

        ytcore._YtdlpLogger(on_error=bad).error("ERROR: x")  # must not raise

    def test_download_passes_error_sink_to_logger(self, monkeypatch, tmp_path):
        class FakeYDL:
            def __init__(self, logger):
                self.logger = logger

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def download(self, urls):
                self.logger.error("ERROR: [youtube] abc: Video unavailable")
                return 1

        monkeypatch.setattr(ytcore, "_ydl", lambda **kw: FakeYDL(kw["logger"]))
        sink: list[str] = []
        assert ytcore.download("u", tmp_path, error_sink=sink.append) == 1
        assert sink == ["ERROR: [youtube] abc: Video unavailable"]


class TestPlaylistSourceIndex:
    def test_dropped_entries_keep_original_positions(self, monkeypatch):
        class FakeYDL:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                return {
                    "_type": "playlist",
                    "title": "pl",
                    "entries": [
                        None,
                        {"id": "b", "title": "B", "url": "https://x/b"},
                        {"id": "c", "title": "C", "url": "https://x/c"},
                        None,
                        {"id": "e", "title": "E", "url": "https://x/e"},
                    ],
                }

        monkeypatch.setattr(ytcore, "_ydl", lambda **kw: FakeYDL())
        monkeypatch.setattr(ytcore, "_extract_video", lambda url, **kw: {"formats": []})
        info = ytcore.fetch_info("https://x/playlist", playlist=True)
        assert [(i.index, i.source_index) for i in info.entries] == [(1, 2), (2, 3), (3, 5)]


def test_output_dir_with_percent_is_not_part_of_template(tmp_path):
    # Regression: "100% Music" used to be glued into outtmpl, where yt-dlp expands % and $.
    folder = tmp_path / "100% $HOME Music"
    opts = ytcore.build_options(folder)
    assert str(folder) not in opts["outtmpl"]
    assert "%" in opts["outtmpl"] and "100%" not in opts["outtmpl"]
    assert opts["paths"] == {"home": str(folder)}


@pytest.mark.parametrize(
    "text, expected",
    [("=1+1", "'=1+1"), ("@cmd", "'@cmd"), ("-2", "'-2"), ("+3", "'+3"), ("Normal", "Normal"), ("", "")],
)
def test_csv_safe_cell(text, expected):
    assert ytcore.csv_safe_cell(text) == expected


def test_entry_url_fallbacks():
    assert ytcore._entry_url({"id": "abc"}) == "https://www.youtube.com/watch?v=abc"
    assert ytcore._entry_url({"url": "https://x/y", "id": "abc"}) == "https://x/y"
    with pytest.raises(ValueError):
        ytcore._entry_url({})


@pytest.mark.parametrize(
    "text, ok",
    [
        ("https://www.youtube.com/watch?v=abc", True),
        ("  http://youtu.be/abc  ", True),
        ("youtube.com/watch?v=abc", False),
        ("not a link", False),
        ("https://x.com/a b", False),
        ("ftp://x.com/a", False),
        ("", False),
    ],
)
def test_looks_like_url(text, ok):
    assert ytcore.looks_like_url(text) is ok


def test_unavailable_titles():
    assert ytcore.is_unavailable_title("[Private video]") and ytcore.is_unavailable_title(" [Deleted video] ")
    assert not ytcore.is_unavailable_title("My video")


def test_no_outdated_nag_after_update_waiting_for_restart(monkeypatch):
    """After pip upgrades yt-dlp the loaded module is still old: say 'restart', don't say 'outdated'."""
    monkeypatch.setattr(ytcore, "installed_ytdlp_version", lambda: "2026.12.1")
    monkeypatch.setattr(ytcore.yt_dlp.version, "__version__", "2025.1.1")
    warnings = ytcore.check_dependencies().warnings
    assert any("restart the app" in w for w in warnings)
    assert not any("days old" in w for w in warnings)


def test_ytdlp_logger_forwards_every_line_to_the_sink():
    lines: list[str] = []
    lg = ytcore._YtdlpLogger(on_line=lines.append)
    lg.debug("[download] 10%")
    lg.debug("[debug] noisy")  # debug-level chatter stays out of the output view
    lg.warning("careful")
    lg.error("boom")
    lg.error("ERROR: already prefixed")
    assert lines == ["[download] 10%", "WARNING: careful", "ERROR: boom", "ERROR: already prefixed"]


class TestParseSubtitles:
    VIDEO = {
        "subtitles": {
            "live_chat": [{"name": "Live chat"}],
            "fr": [{"name": "French", "ext": "vtt"}],
            "en": [{"name": "English"}, {"name": "English (CC)"}],
            "xx": [],
        },
        "automatic_captions": {
            "en": [{"name": "English"}],  # a human track exists -> dropped
            "de": [{"name": "German"}],
            "ar": [{"ext": "vtt"}],  # no display name -> falls back to the code
        },
    }

    def test_manual_first_then_auto_each_sorted_by_name(self):
        tracks = parse_subtitles(self.VIDEO)
        assert [(t.lang, t.auto) for t in tracks] == [("en", False), ("fr", False), ("ar", True), ("de", True)]

    def test_live_chat_empty_and_duplicate_auto_tracks_are_dropped(self):
        langs = [t.lang for t in parse_subtitles(self.VIDEO)]
        assert "live_chat" not in langs and "xx" not in langs
        assert langs.count("en") == 1

    def test_labels(self):
        by_lang = {t.lang: t for t in parse_subtitles(self.VIDEO)}
        assert by_lang["en"].label == "English (en)"
        assert by_lang["de"].label == "German (de) · auto"
        assert by_lang["ar"].label == "ar · auto"

    @pytest.mark.parametrize("video", [{}, {"subtitles": None}, {"subtitles": [], "automatic_captions": "x"}])
    def test_missing_or_malformed_fields_give_no_tracks(self, video):
        assert parse_subtitles(video) == []

    def test_fetch_info_exposes_tracks_for_a_single_video(self, monkeypatch):
        class FakeYDL:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def extract_info(self, url, download=False):
                return {
                    "title": "T",
                    "formats": [{"height": 720, "vcodec": "avc1"}],
                    **TestParseSubtitles.VIDEO,
                }

        monkeypatch.setattr(ytcore, "_ydl", lambda **kw: FakeYDL())
        info = ytcore.fetch_info("https://x/v")
        assert [t.lang for t in info.subtitles][:2] == ["en", "fr"]


class TestPlanPlaylistSplit:
    @staticmethod
    def _info(n=3, title="My: Course?", source=None):
        entries = [
            ytcore.PlaylistItem(i, f"Video {i}", f"https://x/{i}", None, (source[i - 1] if source else 0))
            for i in range(1, n + 1)
        ]
        return ytcore.MediaInfo(
            title=title, uploader=None, is_playlist=True, count=n, qualities=[], entries=entries
        )

    def test_one_single_video_job_per_entry_with_numbered_prefix_and_folder(self):
        opts = {"playlist": True, "max_height": 720, "filename_prefix": "S1 ", "custom_filename": "x"}
        items = ytcore.plan_playlist_split(self._info(), opts, "/out")
        assert [i.url for i in items] == ["https://x/1", "https://x/2", "https://x/3"]
        assert [i.label for i in items] == ["Video 1", "Video 2", "Video 3"]
        assert {i.output_dir for i in items} == {str(Path("/out") / "My Course")}
        first = items[0].options
        assert first["playlist"] is False and first["max_height"] == 720
        assert first["filename_prefix"] == "01 - S1 "
        assert "custom_filename" not in first and "playlist_items" not in first

    def test_selected_items_use_the_original_playlist_positions(self):
        info = self._info(3, source=[1, 3, 4])  # entry 2 sits at position 3 of the site's list
        items = ytcore.plan_playlist_split(info, {"playlist": True, "playlist_items": "3-4"}, "/out")
        assert [i.url for i in items] == ["https://x/2", "https://x/3"]
        assert [i.options["filename_prefix"] for i in items] == ["03 - ", "04 - "]

    @pytest.mark.parametrize(
        "pad, n, expected",
        [("2", 3, "01 - "), ("off", 3, "1 - "), ("auto", 120, "001 - "), ("auto", 3, "1 - "), ("weird", 3, "01 - ")],
    )
    def test_index_padding_follows_the_setting(self, pad, n, expected):
        items = ytcore.plan_playlist_split(self._info(n), {"playlist_index_pad": pad}, "/out")
        assert items[0].options["filename_prefix"] == expected

    def test_subfolder_setting_off_keeps_the_job_folder(self):
        items = ytcore.plan_playlist_split(self._info(), {"playlist_subfolder": False}, "/out")
        assert {i.output_dir for i in items} == {"/out"}

    def test_untitled_playlist_gets_a_fallback_folder_name(self):
        items = ytcore.plan_playlist_split(self._info(title="???"), {}, "/out")
        assert items[0].output_dir == str(Path("/out") / "playlist")

    def test_no_entries_or_no_match_gives_empty_plan(self):
        empty = ytcore.MediaInfo(title="t", uploader=None, is_playlist=True, count=0, qualities=[])
        assert ytcore.plan_playlist_split(empty, {}, "/out") == []
        assert ytcore.plan_playlist_split(self._info(), {"playlist_items": "9"}, "/out") == []

    def test_original_options_are_not_mutated(self):
        opts = {"playlist": True, "playlist_items": "1-2"}
        ytcore.plan_playlist_split(self._info(), opts, "/out")
        assert opts == {"playlist": True, "playlist_items": "1-2"}


class TestJsRuntime:
    @pytest.fixture(autouse=True)
    def _fresh_cache(self, monkeypatch):
        # A Deno the app installed into ./bin on the developer's machine must not leak into these tests.
        monkeypatch.setattr(ytcore, "local_deno_path", lambda: None)
        detect = ytcore.detect_js_runtime
        detect.cache_clear()
        yield
        detect.cache_clear()

    def test_deno_keeps_the_yt_dlp_default(self, monkeypatch):
        monkeypatch.setattr(ytcore, "detect_js_runtime", lambda: ("deno", "/x/deno"))
        assert ytcore.js_runtimes_option() is None

    def test_another_runtime_is_enabled_explicitly(self, monkeypatch):
        monkeypatch.setattr(ytcore, "detect_js_runtime", lambda: ("node", "/x/node"))
        assert ytcore.js_runtimes_option() == {"node": {}}

    def test_no_runtime_changes_nothing(self, monkeypatch):
        monkeypatch.setattr(ytcore, "detect_js_runtime", lambda: None)
        assert ytcore.js_runtimes_option() is None

    def test_ydl_passes_the_runtime_but_explicit_options_win(self, monkeypatch):
        seen = {}
        monkeypatch.setattr(ytcore.yt_dlp, "YoutubeDL", lambda opts: seen.update(opts))
        monkeypatch.setattr(ytcore, "js_runtimes_option", lambda: {"node": {}})
        ytcore._ydl()
        assert seen["js_runtimes"] == {"node": {}}
        seen.clear()
        ytcore._ydl(js_runtimes={"bun": {}})
        assert seen["js_runtimes"] == {"bun": {}}

    def test_detection_uses_the_first_supported_runtime(self, monkeypatch):
        from yt_dlp.utils import _jsruntime as jr

        class Info:
            supported = True
            path = "/x/node"

        class Missing:
            def __init__(self, *a, **k):
                pass

            info = None

        class Found(Missing):
            info = Info()

        monkeypatch.setattr(jr, "DenoJsRuntime", Missing)
        monkeypatch.setattr(jr, "NodeJsRuntime", Found)
        assert ytcore.detect_js_runtime() == ("node", "/x/node")

    def test_detection_gives_none_when_nothing_is_usable(self, monkeypatch):
        from yt_dlp.utils import _jsruntime as jr

        class Missing:
            def __init__(self, *a, **k):
                pass

            info = None

        for name in ("DenoJsRuntime", "NodeJsRuntime", "BunJsRuntime", "QuickJsRuntime"):
            monkeypatch.setattr(jr, name, Missing)
        assert ytcore.detect_js_runtime() is None

    def test_dependency_check_warns_without_a_runtime_and_rescans(self, monkeypatch):
        monkeypatch.setattr(ytcore, "find_ffmpeg", lambda: "/x/ffmpeg")
        monkeypatch.setattr(ytcore, "find_ffprobe", lambda: "/x/ffprobe")
        monkeypatch.setattr(ytcore, "ytdlp_outdated_message", lambda v: None)
        monkeypatch.setattr(ytcore, "installed_ytdlp_version", lambda: None)

        class FakeDetect:
            def __init__(self, results):
                self._results = iter(results)
                self.clears = 0

            def cache_clear(self):
                self.clears += 1

            def __call__(self):
                return next(self._results)

        fake = FakeDetect([None, ("deno", "/x/deno")])
        monkeypatch.setattr(ytcore, "detect_js_runtime", fake)
        assert any("JavaScript runtime" in w for w in ytcore.check_dependencies().warnings)
        assert not any("JavaScript runtime" in w for w in ytcore.check_dependencies().warnings)
        assert fake.clears == 2  # every check rescans


# ----- custom ffmpeg path (Settings) -----
class TestCustomFfmpegPath:
    @pytest.fixture(autouse=True)
    def _reset(self, monkeypatch):
        monkeypatch.setattr(ytcore, "local_ffmpeg_path", lambda: None)
        monkeypatch.setattr(ytcore.shutil, "which", lambda name: None)
        ytcore.set_custom_ffmpeg_path("")
        yield
        ytcore.set_custom_ffmpeg_path("")

    def test_blank_means_automatic(self):
        assert ytcore.custom_ffmpeg_path() is None and ytcore.find_ffmpeg() is None

    def test_file_path_is_used_first(self, tmp_path, monkeypatch):
        exe = tmp_path / "ffmpeg"
        exe.write_text("x")
        monkeypatch.setattr(ytcore, "local_ffmpeg_path", lambda: Path("/other/ffmpeg"))
        ytcore.set_custom_ffmpeg_path(str(exe))
        assert ytcore.find_ffmpeg() == str(exe)

    def test_folder_path_is_accepted_and_ffprobe_comes_from_the_same_folder(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ytcore.sys, "platform", "linux")
        (tmp_path / "ffmpeg").write_text("x")
        (tmp_path / "ffprobe").write_text("x")
        ytcore.set_custom_ffmpeg_path(str(tmp_path))
        assert ytcore.find_ffmpeg() == str(tmp_path / "ffmpeg")
        assert ytcore.find_ffprobe() == str(tmp_path / "ffprobe")

    def test_wrong_path_falls_back_and_warns(self, tmp_path, monkeypatch):
        monkeypatch.setattr(ytcore.shutil, "which", lambda name: f"/usr/bin/{name}")
        ytcore.set_custom_ffmpeg_path(str(tmp_path / "missing" / "ffmpeg"))
        assert ytcore.find_ffmpeg() == "/usr/bin/ffmpeg"
        assert any("ffmpeg path in Settings was not found" in w for w in ytcore.check_dependencies().warnings)


# ----- Deno installer -----
class _FakeResp:
    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)
        self.headers = {"Content-Length": str(len(data))}

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _deno_zip(exe_name: str = "deno") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(exe_name, "#!/bin/sh\necho deno 2.0.0\n")
    return buf.getvalue()


@pytest.fixture()
def deno_env(tmp_path, monkeypatch):
    """Linux x86_64 with ./bin in tmp_path and a fake network serving `archive` + its checksum."""
    import hashlib

    monkeypatch.setattr(ytcore, "LOCAL_BIN_DIR", tmp_path / "bin")
    monkeypatch.setattr(ytcore, "_platform_key", lambda: "linux")
    monkeypatch.setattr(ytcore, "_arch_key", lambda: "x86_64")
    monkeypatch.setattr(ytcore, "_deno_runs", lambda path: True)
    state = {"archive": _deno_zip(), "checksum": None, "checksum_error": None}

    def fake_open(url, *, proxy="", timeout=30):
        if url.endswith(".sha256sum"):
            if state["checksum_error"]:
                raise state["checksum_error"]
            digest = state["checksum"] or hashlib.sha256(state["archive"]).hexdigest()
            return _FakeResp(f"{digest}  deno-x86_64-unknown-linux-gnu.zip\n".encode())
        return _FakeResp(state["archive"])

    monkeypatch.setattr(ytcore, "_open_url", fake_open)
    return state


class TestDenoInstall:
    def test_specs_cover_the_supported_platforms_with_checksums(self):
        assert set(ytcore.DENO_SPECS) == {
            ("win32", "x86_64"), ("linux", "x86_64"), ("linux", "aarch64"),
            ("darwin", "x86_64"), ("darwin", "aarch64"),
        }
        for spec in ytcore.DENO_SPECS.values():
            assert spec.url.startswith("https://github.com/denoland/deno/releases/")
            assert spec.checksum_url == spec.url + ".sha256sum"

    def test_installs_verifies_and_cleans_up(self, deno_env, tmp_path):
        statuses, progress = [], []
        ok, msg = ytcore.install_deno_local(on_status=statuses.append, on_progress=lambda d, t: progress.append((d, t)))
        assert ok and msg == str(tmp_path / "bin" / "deno")
        assert (tmp_path / "bin" / "deno").is_file()
        assert not (tmp_path / "bin" / "_deno_dl.zip").exists()
        assert not (tmp_path / "bin" / "_extracted_deno").exists()
        assert progress[-1][0] == progress[-1][1] > 0
        assert any("Verifying" in s for s in statuses)

    def test_checksum_mismatch_installs_nothing(self, deno_env, tmp_path):
        deno_env["checksum"] = "0" * 64
        ok, msg = ytcore.install_deno_local()
        assert not ok and "SHA-256 mismatch for Deno" in msg
        assert not (tmp_path / "bin" / "deno").exists()

    def test_missing_checksum_file_installs_nothing(self, deno_env, tmp_path):
        import urllib.error

        deno_env["checksum_error"] = urllib.error.URLError("404")
        ok, msg = ytcore.install_deno_local()
        assert not ok and "not installing an unverified program" in msg
        assert not (tmp_path / "bin" / "deno").exists()

    def test_archive_without_the_executable_is_reported(self, deno_env, tmp_path):
        deno_env["archive"] = _deno_zip("readme.txt")
        ok, msg = ytcore.install_deno_local()
        assert not ok and "was not found inside" in msg

    def test_binary_that_cannot_start_is_removed(self, deno_env, tmp_path, monkeypatch):
        monkeypatch.setattr(ytcore, "_deno_runs", lambda path: False)
        ok, msg = ytcore.install_deno_local()
        assert not ok and "could not be started" in msg
        assert not (tmp_path / "bin" / "deno").exists()

    def test_unsupported_platform_and_socks_proxy(self, deno_env, monkeypatch):
        assert ytcore.install_deno_local(proxy="socks5://127.0.0.1:1080")[0] is False
        monkeypatch.setattr(ytcore, "_arch_key", lambda: "riscv64")
        ok, msg = ytcore.install_deno_local()
        assert not ok and "not configured" in msg


class TestLocalDenoDetection:
    def test_local_deno_is_preferred_and_passed_to_yt_dlp(self, tmp_path, monkeypatch):
        deno = tmp_path / "deno"
        deno.write_text("x")
        monkeypatch.setattr(ytcore, "local_deno_path", lambda: deno)
        monkeypatch.setattr(ytcore, "_deno_runs", lambda path: True)
        ytcore.detect_js_runtime.cache_clear()
        try:
            assert ytcore.detect_js_runtime() == ("deno", str(deno))
            assert ytcore.js_runtimes_option() == {"deno": {"path": str(deno)}}
        finally:
            ytcore.detect_js_runtime.cache_clear()

    def test_a_local_deno_that_does_not_run_is_ignored(self, tmp_path, monkeypatch):
        deno = tmp_path / "deno"
        deno.write_text("x")
        monkeypatch.setattr(ytcore, "local_deno_path", lambda: deno)
        monkeypatch.setattr(ytcore, "_deno_runs", lambda path: False)
        ytcore.detect_js_runtime.cache_clear()
        try:
            found = ytcore.detect_js_runtime()
            assert found is None or found[1] != str(deno)
        finally:
            ytcore.detect_js_runtime.cache_clear()


class TestPlaylistSizeEstimates:
    def _info(self):
        return ytcore.MediaInfo(
            title="pl",
            uploader=None,
            is_playlist=True,
            count=3,
            qualities=[ytcore.Quality(1080, 30, 900), ytcore.Quality(720, 30, 450)],
            formats=[
                ytcore.FormatOption("137", "mp4", 1080, 30, "avc1", "none", 900, has_audio=False),
                ytcore.FormatOption("18", "mp4", 360, 30, "avc1", "mp4a", 300, has_audio=True),
            ],
            probed_duration=100,
            best_audio_filesize=100,
        )

    def test_quality_estimate_uses_probed_rate_and_average_duration(self):
        estimates = ytcore.estimate_playlist_item_bytes(
            self._info(), [100, 200, None], max_height=720
        )
        # (450 video + 100 audio) / 100s = 5.5 B/s; unknown uses 150s average.
        assert estimates == [550, 1100, 825]

    def test_exact_format_and_best_and_audio_estimates(self):
        info = self._info()
        assert ytcore.estimate_playlist_item_bytes(
            info, [100], manual_format="137+bestaudio/best"
        ) == [1000]
        assert ytcore.estimate_playlist_item_bytes(info, [100], manual_format="18") == [300]
        assert ytcore.estimate_playlist_item_bytes(info, [100]) == [1000]  # Best = 1080p + audio
        assert ytcore.estimate_playlist_item_bytes(info, [100, None], audio_only=True) == [
            2_400_000,
            2_400_000,
        ]

    def test_no_basis_means_no_invented_estimate(self):
        info = ytcore.MediaInfo(title="pl", uploader=None, is_playlist=True, count=2, qualities=[])
        assert ytcore.estimate_playlist_item_bytes(info, [100, 100]) == [None, None]
        assert ytcore.estimate_playlist_item_bytes(self._info(), [None, None], max_height=720) == [
            550,
            550,
        ]  # probed duration is the average fallback
