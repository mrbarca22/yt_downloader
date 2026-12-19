import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt

import settings
import ytcore
from dlqueue import JobStatus


@pytest.fixture()
def make_window(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "cfg" / "settings.json")
    monkeypatch.setattr(settings, "_LEGACY_SETTINGS_FILE", tmp_path / "legacy.json")
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 0)
    monkeypatch.setattr(ytcore, "check_dependencies", lambda: ytcore.DependencyStatus(True, "/f", "2026.11.23", []))
    made = []

    def _make():
        from main_window import YTDownloaderWindow

        w = YTDownloaderWindow()
        made.append(w)
        return w

    yield _make
    for w in made:
        w._queue.shutdown(wait=True, cancel_pending=True)
        w.deleteLater()
    app.processEvents()


def _wait(cond, timeout=3.0):
    import time

    from PySide6.QtWidgets import QApplication

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_audio_only_state_is_synced_on_startup(make_window):
    settings.save_settings({**settings.load_settings(), "audio_only": True})
    w = make_window()
    assert w._audio_chk.isChecked()
    assert not w._quality_cb.isEnabled()
    assert w._audio_fmt_cb.isEnabled()


def test_audio_format_stays_selectable_when_not_audio_only(make_window):
    w = make_window()
    assert not w._audio_chk.isChecked()
    assert w._quality_cb.isEnabled()
    assert w._audio_fmt_cb.isEnabled()


def test_playlist_context_is_reset_after_enqueue(make_window):
    w = make_window()
    w._playlist_chk.setChecked(True)
    w._set_items_text("1-3")
    assert w._enqueue_url("https://youtu.be/abc", clear_inputs=True)
    assert w._queue.jobs[0].options["playlist"] is True
    assert not w._playlist_chk.isChecked()
    assert w._items_input.text() == ""
    assert w._enqueue_url("https://youtu.be/def", clear_inputs=True)
    second = w._queue.jobs[1]
    assert second.options["playlist"] is False and second.options["playlist_items"] is None


def test_batch_urls_ignore_ui_playlist_state(make_window):
    w = make_window()
    w._playlist_chk.setChecked(True)
    w._set_items_text("1-3")
    assert w._enqueue_url("https://youtu.be/one", clear_inputs=False)
    assert w._enqueue_url("https://www.youtube.com/playlist?list=PL1", clear_inputs=False)
    single, pl = w._queue.jobs
    assert single.options["playlist"] is False and single.options["playlist_items"] is None
    assert pl.options["playlist"] is True


def test_clear_finished_removes_jobs_and_counters(make_window, monkeypatch):
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: 1)
    w = make_window()
    assert w._enqueue_url("https://youtu.be/x", clear_inputs=True)
    job = w._queue.jobs[0]
    assert _wait(lambda: job.status is JobStatus.FAILED)
    w._clear_finished()
    assert w._queue.jobs == [] and len(w._queue_table) == 0
    w._retry_failed()  # must not resurrect cleared jobs
    assert w._queue.jobs == []
    assert "Failed: 0" in w._summary_lbl.text()


def _blocking_download(monkeypatch):
    import threading

    release = threading.Event()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: (release.wait(5), 0)[1])
    return release


def test_workers_change_while_busy_is_deferred_then_applied(make_window, monkeypatch):
    release = _blocking_download(monkeypatch)
    w = make_window()
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    job = w._queue.jobs[0]
    assert _wait(lambda: job.status is JobStatus.RUNNING)
    w._workers_spin.setValue(5)
    assert w._queue.workers == 3  # not swapped under running jobs
    assert "finish" in w._info_banner.text()
    release.set()
    assert _wait(lambda: w._queue.workers == 5)
    assert w._pending_workers is None
    assert [j.id for j in w._queue.jobs] == [job.id]  # history carried over


def test_workers_change_when_idle_applies_immediately(make_window):
    w = make_window()
    w._workers_spin.setValue(6)
    assert w._queue.workers == 6


def test_quality_label_has_no_question_mark_when_size_unknown(make_window):
    w = make_window()
    info = ytcore.MediaInfo(
        title="t", uploader=None, is_playlist=False, count=1,
        qualities=[ytcore.Quality(1080, 30, 123456), ytcore.Quality(720, 30, None)],
    )
    w._on_info_loaded("https://youtu.be/q", info)
    items = [w._quality_cb.itemText(i) for i in range(w._quality_cb.count())]
    assert "720p" in items
    assert any(t.startswith("1080p  (~") and "KB" in t for t in items)
    assert not any("?" in t for t in items)


def test_dense_selection_is_mapped_to_source_positions(make_window):
    w = make_window()
    url = "https://www.youtube.com/playlist?list=PL"
    def mk(i, s):
        return ytcore.PlaylistItem(i, f"t{i}", f"https://x/{i}", None, s)

    w._fetched_url = url
    w._fetched_info = ytcore.MediaInfo(
        title="pl", uploader=None, is_playlist=True, count=3, qualities=[],
        entries=[mk(1, 2), mk(2, 3), mk(3, 5)],
    )
    assert w._to_source_items("1-2", url, True) == "2-3"
    assert w._to_source_items("3", url, True) == "5"
    assert w._to_source_items("1,3", url, True) == "2,5"
    assert w._to_source_items(None, url, True) is None
    assert w._to_source_items("1-2", "https://other", True) == "1-2"  # different URL: untouched
    # no gaps -> identical numbering, spec untouched
    w._fetched_info = ytcore.MediaInfo(
        title="pl", uploader=None, is_playlist=True, count=2, qualities=[],
        entries=[mk(1, 1), mk(2, 2)],
    )
    assert w._to_source_items("2", url, True) == "2"


def test_playlist_ticks_survive_restart_under_another_link_form(make_window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    url_playlist = "https://www.youtube.com/playlist?list=PLTEST"
    url_watch = "https://www.youtube.com/watch?v=abc123&list=PLTEST&index=2"

    def mk():
        return ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=5, qualities=[],
            entries=[ytcore.PlaylistItem(i, f"t{i}", f"https://x/{i}", None, i) for i in range(1, 6)],
        )

    w = make_window()
    w._on_info_loaded(url_playlist, mk())
    QApplication.processEvents()
    assert w._playlist_card.selected_indices() == [1, 2, 3, 4, 5]
    rows = w._playlist_card._rows
    rows[1].setCheckState(Qt.CheckState.Unchecked)
    rows[3].setCheckState(Qt.CheckState.Unchecked)
    QApplication.processEvents()
    assert w._playlist_card.selected_indices() == [1, 3, 5]
    w._queue.shutdown(wait=True, cancel_pending=True)
    w.deleteLater()
    QApplication.processEvents()

    # "Restart": a fresh window, same settings folder, same playlist pasted
    # as a watch link instead of a playlist link.
    w2 = make_window()
    w2._on_info_loaded(url_watch, mk())
    QApplication.processEvents()
    assert w2._playlist_card.selected_indices() == [1, 3, 5]


def test_split_playlist_keeps_queued_items_greyed_out_after_restart(make_window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    url = "https://www.youtube.com/playlist?list=PLTEST"

    def mk():
        return ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=5, qualities=[],
            entries=[ytcore.PlaylistItem(i, f"t{i}", f"https://x/{i}", None, i) for i in range(1, 6)],
        )

    w = make_window()
    w._url_input.setText(url)
    w._on_info_loaded(url, mk())
    QApplication.processEvents()
    card = w._playlist_card
    # Split: download 1-3 first, leave 4-5 for later.
    card._rows[3].setCheckState(Qt.CheckState.Unchecked)
    card._rows[4].setCheckState(Qt.CheckState.Unchecked)
    QApplication.processEvents()
    w._add_download()
    QApplication.processEvents()
    assert card.queued_indices() == [1, 2, 3]
    assert card.selected_indices() == []
    w._queue.shutdown(wait=True, cancel_pending=True)
    w.deleteLater()
    QApplication.processEvents()

    # "Restart": the queued part comes back greyed out, the rest unticked.
    w2 = make_window()
    w2._url_input.setText(url)
    w2._on_info_loaded(url, mk())
    QApplication.processEvents()
    card2 = w2._playlist_card
    assert card2.queued_indices() == [1, 2, 3]
    assert card2.selected_indices() == []
    # Select All only picks what is left; queueing it finishes the playlist.
    card2.select_all()
    QApplication.processEvents()
    assert card2.selected_indices() == [4, 5]
    w2._add_download()
    QApplication.processEvents()
    assert card2.queued_indices() == [1, 2, 3, 4, 5]
    # Closing the card forgets the queued marks so the playlist can start over.
    w2._close_playlist()
    assert settings.load_playlist_state(url, 5) == ([], [])
    w2._queue.shutdown(wait=True, cancel_pending=True)


def test_update_button_hidden_in_frozen_build(make_window, monkeypatch):
    monkeypatch.setattr("sys.frozen", True, raising=False)
    w = make_window()
    assert w._update_btn.isHidden()


def test_update_button_visible_when_not_frozen(make_window, monkeypatch):
    monkeypatch.delattr("sys.frozen", raising=False)
    w = make_window()
    assert not w._update_btn.isHidden()


def test_wait_for_workers_times_out_on_stuck_download(make_window, monkeypatch):
    release = _blocking_download(monkeypatch)
    w = make_window()
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    job = w._queue.jobs[0]
    assert _wait(lambda: job.status is JobStatus.RUNNING)
    assert w.wait_for_workers(0.15) is False
    release.set()
    assert w.wait_for_workers(3.0) is True




def test_settings_dialog_values_and_reset_cover_all_keys(make_window):
    import settings
    from dialogs import SettingsDialog

    w = make_window()
    dlg = SettingsDialog(w, dict(w._settings), lambda *_: None)
    vals = dlg.values()
    # audio_only and add_paused live only on the main window; clear_archive is a one-shot action, not a setting.
    assert set(vals) - {"clear_archive"} == set(settings.default_settings()) - {"audio_only", "add_paused"}
    assert vals["clear_archive"] is False
    for key, (_get, setter) in dlg._bindings().items():
        setter(settings.default_settings()[key])
    assert dlg.values()["workers"] == settings.default_settings()["workers"]


def test_unfinished_jobs_survive_restart(make_window, monkeypatch):
    import threading

    import settings

    gate = threading.Event()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: gate.wait(5) and 0)
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w = make_window()
    w._queue.add("https://example.com/v1", "out")
    w.close()
    gate.set()
    assert any(j["url"] == "https://example.com/v1" for j in settings.load_jobs())
    w2 = make_window()
    assert [j.status for j in w2._queue.jobs] == [JobStatus.PAUSED]


def test_status_cell_follows_theme(make_window):
    w = make_window()
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    job = w._queue.jobs[0]
    assert _wait(lambda: job.status is JobStatus.DONE)
    table = w._queue_table
    row = table._rows[job.id]
    # The worker flips the status before the (queued) signal repaints the row, so wait for the row.
    assert _wait(lambda: "COMPLETED" in row.text(2))
    assert "✓" in row.text(2)
    w._apply_appearance("dark", 0, persist=False)
    dark_fg = row.foreground(2).color().name()
    w._apply_appearance("light", 0, persist=False)
    assert row.foreground(2).color().name() != dark_fg


def test_queue_table_rows_title_and_progress(make_window):
    from dlqueue import Job

    w = make_window()
    table = w._queue_table
    assert len(table) == 0 and not table._empty.isHidden()
    job = Job(id=990, url="u", output_dir="out", label="My Course")
    job.status, job.index, job.total, job.progress = JobStatus.RUNNING, 3, 5, 42.5
    job.downloaded_bytes, job.total_bytes = 512, 2048
    job.title = job.item_title = "Helping Verbs"
    table.update_from_job(job)
    row = table._rows[990]
    assert len(table) == 1 and table._empty.isHidden()
    assert row.text(1) == "My Course  ▸  Helping Verbs"
    assert row.text(4) == "512 B / 2.0 KB"
    assert row.text(7) == "3/5"
    assert row.data(3, Qt.ItemDataRole.UserRole + 1) == 42.5
    table.remove_jobs([990])
    assert len(table) == 0 and not table._empty.isHidden()


def test_playlist_summary_and_details():
    from dlqueue import Job
    from widgets import job_details, playlist_summary

    job = Job(id=991, url="u", output_dir="out")
    assert playlist_summary(job) == ""  # single video
    job.status, job.index, job.total = JobStatus.RUNNING, 2, 5
    assert playlist_summary(job) == "Downloading item 2 of 5  •  1 done  •  3 left"
    job.title = job.item_title = "Helping Verbs"
    assert playlist_summary(job).endswith("\n▶  Helping Verbs")
    job.status = JobStatus.DONE
    assert "All 5 items" in playlist_summary(job)
    assert job_details(job) == "Folder: out"
    job.error = "boom"
    assert job_details(job) == "Error: boom"


def test_options_lives_in_a_tab_and_progress_stays_fixed(make_window):
    w = make_window()
    assert w._overall_bar.format() == "No downloads"
    tabs = w._body_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Queue", "Options"]
    assert tabs.widget(1) is w._opt_card
    # The progress bar is in the fixed footer under the scroll area, not on the page.
    assert not w._page_scroll.widget().isAncestorOf(w._overall_bar)
    assert not w._overall_bar.isHidden()


def test_looks_like_url():
    from main_window import looks_like_url

    assert looks_like_url("https://youtu.be/abc") and looks_like_url("  http://example.com/x  ")
    assert not looks_like_url("hello world") and not looks_like_url("https://a b.com")
    assert not looks_like_url("https://") and not looks_like_url("ftp://example.com/x")


def test_extract_clipboard_url_finds_link_inside_text():
    from main_window import extract_clipboard_url

    assert extract_clipboard_url("watch this https://youtu.be/abc.") == "https://youtu.be/abc"
    assert extract_clipboard_url("no link here") == ""


def test_clipboard_autofill_only_when_enabled_and_box_empty(make_window):
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._settings["clipboard_autofill"] = False
    QApplication.clipboard().setText("https://youtu.be/clip1")
    w._autofill_from_clipboard()
    assert w._url_input.text() == ""
    w._settings["clipboard_autofill"] = True
    w._autofill_from_clipboard()
    assert w._url_input.text() == "https://youtu.be/clip1"
    w._url_input.setText("https://youtu.be/typed")
    QApplication.clipboard().setText("https://youtu.be/clip2")
    w._autofill_from_clipboard()
    assert w._url_input.text() == "https://youtu.be/typed"  # never overwrites what is there
    w._url_input.clear()
    w._autofill_from_clipboard()
    assert w._url_input.text() == "https://youtu.be/clip2"
    w._url_input.clear()
    w._autofill_from_clipboard()
    assert w._url_input.text() == ""  # the same link is not offered twice


def test_set_file_name_from_the_queue(make_window, monkeypatch):
    from PySide6.QtWidgets import QInputDialog, QMessageBox

    gate = __import__("threading").Event()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: gate.wait(5) and 0)
    # A modal box would block forever offscreen, so fail the test instead of hanging it.
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: pytest.fail("unexpected dialog")))
    settings.save_settings({**settings.load_settings(), "workers": 1})  # 2nd job must stay PENDING
    w = make_window()
    first = w._queue.add("https://example.com/a", "out")
    second = w._queue.add("https://example.com/b", "out")
    assert _wait(lambda: first.status is JobStatus.RUNNING)
    w._queue_table.update_from_job(second)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("My Video", True)))
    w._rename_job(second.id)
    assert second.options["custom_filename"] == "My Video"
    from widgets import job_details

    assert "File name: My Video" in job_details(second)
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", True)))
    w._rename_job(second.id)
    assert "custom_filename" not in second.options
    gate.set()


def test_power_action_runs_once_after_the_queue_finishes(make_window, monkeypatch):
    import power

    calls: list[str] = []
    monkeypatch.setattr(power, "run", lambda action: (calls.append(action) or (True, "")))
    w = make_window()
    monkeypatch.setattr(w, "_confirm_power_action", lambda action: True)
    idx = w._after_cb.findData(power.SHUTDOWN)
    if idx < 0:
        pytest.skip("shutdown is not offered on this system")
    w._after_cb.setCurrentIndex(idx)
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    assert _wait(lambda: w._queue.jobs[0].status is JobStatus.DONE)
    assert _wait(lambda: calls == [power.SHUTDOWN])
    assert _wait(lambda: w._after_cb.currentData() == power.NONE)  # one-shot


def test_power_action_cancelled_does_nothing(make_window, monkeypatch):
    import power

    calls: list[str] = []
    monkeypatch.setattr(power, "run", lambda action: (calls.append(action) or (True, "")))
    w = make_window()
    monkeypatch.setattr(w, "_confirm_power_action", lambda action: False)
    idx = w._after_cb.findData(power.SLEEP)
    if idx < 0:
        pytest.skip("sleep is not offered on this system")
    w._after_cb.setCurrentIndex(idx)
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    assert _wait(lambda: w._queue.jobs[0].status is JobStatus.DONE)
    assert _wait(lambda: w._after_cb.currentData() == power.NONE)
    assert calls == []


def test_page_scrolls_instead_of_forcing_the_window_taller(make_window):
    from PySide6.QtWidgets import QScrollArea

    w = make_window()
    # The scroll area is no longer the central widget itself: a fixed footer
    # (progress bar) sits under it, but the page still scrolls inside it.
    assert isinstance(w._page_scroll, QScrollArea)
    assert w.centralWidget().layout().itemAt(0).widget() is w._page_scroll
    assert w.minimumHeight() <= 480  # no longer stretched past the screen to fit every row


def test_page_fits_a_short_screen_even_with_banner_and_playlist(make_window):
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._warn_banner.show()  # ffmpeg missing: the 49px banner is the last thing tipping the page over
    url = "https://www.youtube.com/playlist?list=PL1"
    w._url_input.setText(url)
    w._on_info_loaded(
        url,
        ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=5, qualities=[],
            entries=_fake_playlist(5),
        ),
    )
    w.resize(1366, 768)
    w.show()
    QApplication.processEvents()
    page = w._page_scroll.widget()
    assert page.sizeHint().height() <= w._page_scroll.viewport().height()
    assert not w._page_scroll.verticalScrollBar().isVisible()


def test_compact_mode_in_normal_window_and_full_mode_when_maximized(make_window, monkeypatch):
    """Non-maximized windows use the compact URL card (inline label, small
    thumbnail); maximizing restores the roomy layout, restoring goes back."""
    from PySide6.QtCore import QSize

    w = make_window()
    # Offscreen windows are not maximized, so compact mode is on from startup.
    assert w._compact_mode is True
    assert w._url_row.indexOf(w._url_title) == 0
    assert w._url_lay.indexOf(w._url_title) == -1
    assert w._thumb_preview.size() == QSize(96, 54)
    monkeypatch.setattr(w, "isMaximized", lambda: True)
    w._apply_compact_mode()
    assert w._compact_mode is False
    assert w._url_lay.indexOf(w._url_title) == 0
    assert w._url_row.indexOf(w._url_title) == -1
    assert w._thumb_preview.size() == QSize(128, 72)
    monkeypatch.setattr(w, "isMaximized", lambda: False)
    w._apply_compact_mode()
    assert w._compact_mode is True
    assert w._url_row.indexOf(w._url_title) == 0


def _fake_thumb_png():
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QPixmap

    pix = QPixmap(320, 180)
    pix.fill(Qt.GlobalColor.red)
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    pix.save(buf, "PNG")
    return bytes(buf.data())


def test_thumbnail_is_rescaled_when_the_compact_mode_changes(make_window, monkeypatch):
    from PySide6.QtCore import QSize

    w = make_window()
    url = "https://youtu.be/abc"
    w._fetched_url = url
    w._on_thumb_loaded(url, _fake_thumb_png())
    assert w._thumb_preview.pixmap().size() == QSize(96, 54)
    monkeypatch.setattr(w, "isMaximized", lambda: True)
    w._apply_compact_mode()
    assert w._thumb_preview.pixmap().size() == QSize(128, 72)
    monkeypatch.setattr(w, "isMaximized", lambda: False)
    w._apply_compact_mode()
    assert w._thumb_preview.pixmap().size() == QSize(96, 54)


def test_page_fits_a_short_screen_with_thumbnail_in_compact_mode(make_window):
    """The thumbnail is what tipped the page over in normal mode: with it
    visible the compact card must still fit a 1366x768 window."""
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._warn_banner.show()
    url = "https://www.youtube.com/playlist?list=PL1"
    w._url_input.setText(url)
    w._on_info_loaded(
        url,
        ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=5, qualities=[],
            entries=_fake_playlist(5),
        ),
    )
    w._on_thumb_loaded(url, _fake_thumb_png())
    w.resize(1366, 768)
    w.show()
    QApplication.processEvents()
    page = w._page_scroll.widget()
    assert page.sizeHint().height() <= w._page_scroll.viewport().height()
    assert not w._page_scroll.verticalScrollBar().isVisible()


def test_quality_and_format_tooltips_explain_the_override(make_window):
    w = make_window()
    assert "Auto" in w._quality_cb.toolTip()
    assert "wins over Quality" in w._format_cb.toolTip()
    assert "Auto" in w._format_cb.toolTip()


def test_add_paused_stages_a_job_without_starting_it(make_window, monkeypatch):
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._url_input.setText("https://youtu.be/abc")
    w._add_paused_cb.setChecked(True)
    w._add_download()
    QApplication.processEvents()
    assert len(w._queue.jobs) == 1
    job = w._queue.jobs[0]
    assert job.status is JobStatus.HELD
    # Releasing it (Start) starts the download for real.
    assert w._queue.release(job.id)
    assert _wait(lambda: job.status is JobStatus.DONE)
    # Unchecked again, the next add starts right away (the guard is answered here).
    monkeypatch.setattr(w, "_confirm_unfetched_download", lambda: "download")
    w._add_paused_cb.setChecked(False)
    w._url_input.setText("https://youtu.be/def")
    w._add_download()
    QApplication.processEvents()
    assert w._queue.jobs[1].status is not JobStatus.HELD
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_add_paused_choice_is_remembered(make_window):
    w = make_window()
    w._add_paused_cb.setChecked(True)
    assert settings.load_settings()["add_paused"] is True
    w._add_paused_cb.setChecked(False)
    assert settings.load_settings()["add_paused"] is False


def test_download_without_fetch_asks_first(make_window, monkeypatch):
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._url_input.setText("https://youtu.be/abc")
    # "Fetch Info First": nothing is queued, the info loader runs instead.
    monkeypatch.setattr(w, "_confirm_unfetched_download", lambda: "fetch")
    fetched = []
    monkeypatch.setattr(w, "_fetch_info", lambda: fetched.append(True))
    w._add_download()
    assert fetched == [True]
    assert w._queue.jobs == []
    # Cancel: nothing happens at all.
    monkeypatch.setattr(w, "_confirm_unfetched_download", lambda: None)
    w._add_download()
    assert w._queue.jobs == []
    # "Download with Best": the download starts with the defaults.
    monkeypatch.setattr(w, "_confirm_unfetched_download", lambda: "download")
    w._add_download()
    QApplication.processEvents()
    assert len(w._queue.jobs) == 1
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_download_without_fetch_skips_the_guard_when_staged_or_audio(make_window, monkeypatch):
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._url_input.setText("https://youtu.be/abc")

    def _boom():
        raise AssertionError("the guard must not appear here")

    monkeypatch.setattr(w, "_confirm_unfetched_download", _boom)
    # Staged: quality can still be picked before it starts, so no asking.
    w._add_paused_cb.setChecked(True)
    w._add_download()
    QApplication.processEvents()
    assert w._queue.jobs[0].status is JobStatus.HELD
    # Audio-only: there is no quality to pick, so no asking either.
    w._add_paused_cb.setChecked(False)
    w._audio_chk.setChecked(True)
    w._url_input.setText("https://youtu.be/def")
    w._add_download()
    QApplication.processEvents()
    assert len(w._queue.jobs) == 2
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_unfetched_guard_dialog_offers_both_choices(make_window):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    w = make_window()
    w._url_input.setText("https://youtu.be/abc")
    # Close the real dialog with Escape: that is Cancel, so nothing is queued.
    QTimer.singleShot(200, lambda: QApplication.activeModalWidget().close())
    w._add_download()
    assert w._queue.jobs == []
    w._queue.shutdown(wait=True, cancel_pending=True)


def _load_playlist_for_test(w, url):
    from PySide6.QtWidgets import QApplication

    w._url_input.setText(url)
    w._on_info_loaded(
        url,
        ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=5, qualities=[],
            entries=[ytcore.PlaylistItem(i, f"t{i}", f"https://x/{i}", None, i) for i in range(1, 6)],
        ),
    )
    QApplication.processEvents()


def test_removing_a_playlist_job_frees_its_items(make_window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    url = "https://www.youtube.com/playlist?list=PLTEST"
    w = make_window()
    # An unrelated single-video job first: adding it later would dismiss the
    # playlist card, so it goes in before the playlist is fetched.
    monkeypatch.setattr(w, "_confirm_unfetched_download", lambda: "download")
    w._url_input.setText("https://youtu.be/other")
    w._add_download()
    QApplication.processEvents()
    other = w._queue.jobs[0]
    assert _wait(lambda: other.status is JobStatus.DONE)

    _load_playlist_for_test(w, url)
    card = w._playlist_card
    # Queue only 1-3, leave 4-5 for later.
    card._rows[3].setCheckState(Qt.CheckState.Unchecked)
    card._rows[4].setCheckState(Qt.CheckState.Unchecked)
    QApplication.processEvents()
    w._add_paused_cb.setChecked(True)  # stage it: HELD, so it can be removed
    w._add_download()
    QApplication.processEvents()
    assert card.queued_indices() == [1, 2, 3]
    assert settings.load_playlist_state(url, 5) == ([], [1, 2, 3])
    job = w._queue.jobs[1]
    assert job.status is JobStatus.HELD
    assert job.playlist_indices == [1, 2, 3]

    # Removing the unrelated job must not touch the marks.
    w._remove_jobs([other.id])
    assert settings.load_playlist_state(url, 5) == ([], [1, 2, 3])

    # Removing the playlist job frees exactly its items: they come back
    # unticked and the playlist can be queued again from scratch.
    w._remove_jobs([job.id])
    assert settings.load_playlist_state(url, 5) == ([], [])
    assert card.queued_indices() == []
    assert card.selected_indices() == []
    card.select_all()
    QApplication.processEvents()
    assert card.selected_indices() == [1, 2, 3, 4, 5]
    w._url_input.setText(url)
    w._add_download()
    QApplication.processEvents()
    assert len(w._queue.jobs) == 1
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_removing_a_job_queued_before_playlist_indices_frees_via_its_spec(
    make_window, tmp_path, monkeypatch
):
    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    url = "https://www.youtube.com/playlist?list=PLTEST"
    # Marks as an older version left them: 1-3 queued, nothing ticked.
    settings.save_playlist_selection(url, [], queued=[1, 2, 3])
    w = make_window()
    # A job queued by the old version: no playlist_indices, only the spec.
    # Staged as HELD so no worker can pick it up before the removal.
    job = w._queue.add(url, "out", hold=True, playlist=True, playlist_items="1-3")
    assert job.playlist_indices is None
    assert job.status is JobStatus.HELD
    w._remove_jobs([job.id])
    assert settings.load_playlist_state(url, 5) == ([], [])
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_clearing_finished_playlist_jobs_frees_their_items(make_window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    url = "https://www.youtube.com/playlist?list=PLTEST"
    w = make_window()
    _load_playlist_for_test(w, url)
    card = w._playlist_card
    w._add_download()
    QApplication.processEvents()
    assert card.queued_indices() == [1, 2, 3, 4, 5]
    assert _wait(lambda: w._queue.jobs[0].status is JobStatus.DONE)
    w._clear_finished()
    assert settings.load_playlist_state(url, 5) == ([], [])
    assert card.queued_indices() == []
    w._queue.shutdown(wait=True, cancel_pending=True)


def test_playlist_list_is_short_but_grows_with_its_tab(make_window):
    w = make_window()
    lst = w._playlist_card._list
    # ~5 rows by default, but no cap: on its own tab the list grows with the
    # window instead of pushing the main page taller.
    assert lst.minimumHeight() == 150
    assert lst.maximumHeight() > 10_000


def test_playlist_opens_in_its_own_tab(make_window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(settings, "PLAYLIST_SELECTIONS_FILE", tmp_path / "playlist_selections.json")
    w = make_window()
    tabs = w._body_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Queue", "Options"]  # no playlist yet
    url = "https://www.youtube.com/playlist?list=PL1"
    w._url_input.setText(url)
    w._on_info_loaded(
        url,
        ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=3, qualities=[],
            entries=_fake_playlist(3),
        ),
    )
    QApplication.processEvents()
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Queue", "Playlist", "Options"]
    assert tabs.currentWidget() is w._playlist_card
    assert not w._playlist_card.isHidden() and w._playlist_card.total == 3
    # Fetching a single video again removes the tab.
    w._on_info_loaded(url, _info_with_subs())
    QApplication.processEvents()
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Queue", "Options"]
    assert tabs.currentIndex() == 0
    # And closing the playlist removes it too.
    w._on_info_loaded(
        url,
        ytcore.MediaInfo(
            title="pl", uploader=None, is_playlist=True, count=3, qualities=[],
            entries=_fake_playlist(3),
        ),
    )
    QApplication.processEvents()
    assert tabs.count() == 3
    w._close_playlist()
    QApplication.processEvents()
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Queue", "Options"]
    assert w._playlist_card.isHidden() and w._playlist_card.total == 0


def test_playlist_buttons_sit_in_one_row_below_the_title(make_window):
    from PySide6.QtWidgets import QPushButton

    w = make_window()
    card = w._playlist_card
    card.set_items("A very long playlist title " * 8, [])
    card.resize(700, 400)
    card.show()
    _wait(lambda: False, timeout=0.1)
    ys = {b.mapTo(card, b.rect().topLeft()).y() for b in (card._all_btn, card._none_btn, card._inv_btn)}
    assert len(ys) == 1  # Select All / None / Invert share one row
    assert card._title_lbl.text().endswith("…") or card._title_lbl.toolTip().startswith("Playlist Items")
    assert isinstance(card._queue_sel_btn, QPushButton)


def _fake_playlist(n):
    return [ytcore.PlaylistItem(i, f"video {i}", f"https://x/{i}", 60) for i in range(1, n + 1)]


def test_card_marks_queued_items_and_never_selects_them_again(make_window):
    w = make_window()
    card = w._playlist_card
    card.set_items("pl", _fake_playlist(5))
    card.select_none()
    card._list.item(0).setCheckState(Qt.CheckState.Checked)
    card._list.item(1).setCheckState(Qt.CheckState.Checked)
    assert card.selected_indices() == [1, 2]
    card.mark_queued([1, 2])
    assert card.queued_count == 2
    assert card.selected_indices() == []
    card.select_all()
    assert card.selected_indices() == [3, 4, 5]  # queued rows are skipped
    card.apply_spec("1-5")
    assert card.selected_indices() == [3, 4, 5]
    assert "2 queued" in card._count_lbl.text()
    card.set_items("other", _fake_playlist(3))
    assert card.queued_count == 0  # a new playlist starts clean


def test_card_unmarks_queued_items_and_offers_them_again(make_window):
    w = make_window()
    card = w._playlist_card
    card.set_items("pl", _fake_playlist(5))
    card.mark_queued([1, 2])
    assert card.queued_indices() == [1, 2]
    card.unmark_queued([2])
    assert card.queued_indices() == [1]
    # The freed item comes back unticked; the others keep their ticks.
    assert card.selected_indices() == [3, 4, 5]
    assert "✓ queued" not in card._list.item(1).text()
    card.select_all()
    assert card.selected_indices() == [2, 3, 4, 5]  # only item 1 stays greyed out


def test_playlist_stays_open_after_queueing_so_more_items_can_follow(make_window):
    w = make_window()
    url = "https://www.youtube.com/playlist?list=PL1"
    w._url_input.setText(url)
    w._fetched_url = url
    w._playlist_chk.setChecked(True)
    card = w._playlist_card
    card.set_items("pl", _fake_playlist(5))
    card.show()
    card.select_none()
    card._list.item(0).setCheckState(Qt.CheckState.Checked)
    card._list.item(1).setCheckState(Qt.CheckState.Checked)
    assert w._enqueue_url(url, clear_inputs=True)
    assert w._queue.jobs[0].options["playlist_items"] == "1-2"
    assert not card.isHidden() and card.total == 5  # still there
    assert w._url_input.text() == url and w._playlist_chk.isChecked()
    assert card.queued_count == 2
    card.select_all()
    assert w._enqueue_url(url, clear_inputs=True)
    assert w._queue.jobs[1].options["playlist_items"] == "3-5"
    assert card.queued_count == 5


def test_closing_the_playlist_resets_the_context(make_window):
    w = make_window()
    card = w._playlist_card
    card.set_items("pl", _fake_playlist(3))
    card.show()
    w._playlist_chk.setChecked(True)
    card._close_btn.click()
    assert card.isHidden() and card.total == 0
    assert not w._playlist_chk.isChecked() and w._fetched_url == ""


def _info_with_subs():
    return ytcore.MediaInfo(
        title="T",
        uploader=None,
        is_playlist=False,
        count=1,
        qualities=[ytcore.Quality(1080), ytcore.Quality(480)],
        subtitles=[ytcore.SubtitleTrack("en", "English")],
    )


def _paused_job(w, **options):
    """A paused job in the queue and table: deterministic, never runs, still editable."""
    from dlqueue import Job

    job = Job.from_dict({"url": "https://x/v", "output_dir": "out", "options": options})  # restored = PAUSED
    w._queue.adopt_jobs([job])
    w._queue_table.update_from_job(job)
    return job


def test_job_options_dialog_changes_a_jobs_quality_and_subtitles(make_window, monkeypatch):
    import dialogs
    from widgets import job_details

    w = make_window()
    job = _paused_job(w, max_height=1080)
    info = _info_with_subs()
    w._job_info[job.id] = info
    shown = {}

    class FakeDialog:
        def __init__(self, parent, title, options, info, note="", loading=False):
            shown.update(options=options, loading=loading)

        def set_info(self, info, note=""):
            shown.update(info=info, note=note)

        def exec(self):
            return dialogs.QDialog.DialogCode.Accepted

        def values(self):
            return {
                "audio_only": False,
                "audio_format": "mp3",
                "max_height": 480,
                "subtitles": True,
                "sub_langs": "en",
                "auto_subtitles": False,
            }

    monkeypatch.setattr("main_window.JobOptionsDialog", FakeDialog)
    w._edit_job_options(job.id)
    # opened at once ("loading"), then filled with the cached info
    assert shown["loading"] is True and shown["info"] is info and shown["options"]["max_height"] == 1080
    assert job.options["max_height"] == 480 and job.options["sub_langs"] == "en"
    text = job_details(job)
    assert "Up to 480p" in text and "Subtitles: en" in text


def test_cancelled_job_options_dialog_changes_nothing(make_window, monkeypatch):
    import dialogs

    w = make_window()
    job = _paused_job(w, max_height=1080)
    w._job_info[job.id] = _info_with_subs()

    class FakeDialog:
        def __init__(self, *a, **k):
            pass

        def set_info(self, info, note=""):
            pass

        def exec(self):
            return dialogs.QDialog.DialogCode.Rejected

    monkeypatch.setattr("main_window.JobOptionsDialog", FakeDialog)
    w._edit_job_options(job.id)
    assert job.options["max_height"] == 1080


def test_job_options_refused_for_finished_jobs(make_window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    w = make_window()
    job = w._queue.add("https://x/v", "out")
    w._queue_table.update_from_job(job)
    assert _wait(lambda: job.status is JobStatus.DONE)
    seen = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: seen.append(a[2]))
    w._edit_job_options(job.id)
    assert seen and "can't change" in seen[0]


def _async_fake_dialog(monkeypatch, got):
    """A stand-in dialog whose exec() waits until the background lookup has filled it in."""
    import dialogs

    class FakeDialog:
        def __init__(self, parent, title, options, info, note="", loading=False):
            got["loading"] = loading
            self.filled = False

        def set_info(self, info, note=""):
            got.update(info=info, note=note)
            self.filled = True

        def exec(self):
            got["filled"] = _wait(lambda: self.filled)
            return dialogs.QDialog.DialogCode.Rejected

    monkeypatch.setattr("main_window.JobOptionsDialog", FakeDialog)


def test_job_options_dialog_opens_at_once_and_is_filled_when_the_lookup_ends(make_window, monkeypatch):
    w = make_window()
    job = _paused_job(w)
    info = ytcore.MediaInfo(title="T", uploader=None, is_playlist=False, count=1, qualities=[])
    monkeypatch.setattr(ytcore, "fetch_info", lambda url, **kw: info)
    got: dict = {}
    _async_fake_dialog(monkeypatch, got)
    w._edit_job_options(job.id)
    assert got["loading"] is True and got["filled"] is True
    assert got["info"] is info and got["note"] == ""
    assert w._job_info[job.id] is info and job.id not in w._job_info_pending


def test_job_options_lookup_failure_still_fills_the_dialog_with_a_note(make_window, monkeypatch):
    w = make_window()
    job = _paused_job(w)

    def boom(url, **kw):
        raise RuntimeError("offline")

    monkeypatch.setattr(ytcore, "fetch_info", boom)
    got: dict = {}
    _async_fake_dialog(monkeypatch, got)
    w._edit_job_options(job.id)
    assert got["filled"] is True and got["info"] is None and "offline" in got["note"]
    assert job.id not in w._job_info and job.id not in w._job_info_pending


def test_enqueue_keeps_the_fetched_info_for_the_job_and_removal_forgets_it(make_window):
    w = make_window()
    info = _info_with_subs()
    w._fetched_info, w._fetched_url = info, "https://youtu.be/a"
    w._url_input.setText("https://youtu.be/a")
    assert w._enqueue_url("https://youtu.be/a", clear_inputs=True)
    job = w._queue.jobs[0]
    assert w._job_info[job.id] is info
    assert _wait(lambda: job.status is JobStatus.DONE)
    w._clear_finished()
    assert job.id not in w._job_info


def _playlist_info(n=3):
    return ytcore.MediaInfo(
        title="Course",
        uploader=None,
        is_playlist=True,
        count=n,
        qualities=[],
        entries=[ytcore.PlaylistItem(i, f"V{i}", f"https://x/{i}") for i in range(1, n + 1)],
    )


def test_split_playlist_replaces_the_job_with_one_job_per_video(make_window, monkeypatch):
    w = make_window()
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: (_ for _ in ()).throw(RuntimeError("x")))
    job = _paused_job(w, playlist=True, max_height=720)
    w._job_info[job.id] = _playlist_info()
    w._split_playlist(job.id)
    assert job.id not in w._queue_table and job.id not in w._job_info
    jobs = [j for j in w._queue.jobs if j.id != job.id]
    assert [j.url for j in jobs] == ["https://x/1", "https://x/2", "https://x/3"]
    assert all(j.options["playlist"] is False and j.options["max_height"] == 720 for j in jobs)
    assert [j.options["filename_prefix"] for j in jobs] == ["01 - ", "02 - ", "03 - "]
    assert all(j.id in w._queue_table for j in jobs)


def test_split_playlist_fetches_entries_when_not_cached(make_window, monkeypatch):
    w = make_window()
    job = _paused_job(w, playlist=True)
    calls = []

    def fake_fetch(url, **kw):
        calls.append(kw.get("playlist"))
        return _playlist_info(2)

    monkeypatch.setattr(ytcore, "fetch_info", fake_fetch)
    w._split_playlist(job.id)
    assert _wait(lambda: job.id not in w._queue_table)
    assert calls == [True]
    assert len([j for j in w._queue.jobs if j.url.startswith("https://x/")]) == 2


def test_split_playlist_failure_keeps_the_job(make_window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    w = make_window()
    job = _paused_job(w, playlist=True)
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[2]))

    def boom(url, **kw):
        raise RuntimeError("offline")

    monkeypatch.setattr(ytcore, "fetch_info", boom)
    w._split_playlist(job.id)
    assert _wait(lambda: bool(seen))
    assert "offline" in seen[0] and job.id in w._queue_table


def test_split_ignores_single_video_jobs_and_declined_large_splits(make_window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    w = make_window()
    single = _paused_job(w)
    w._split_playlist(single.id)
    assert single.id in w._queue_table and not w._job_info_pending

    big = _paused_job(w, playlist=True)
    w._job_info[big.id] = _playlist_info(30)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    w._split_playlist(big.id)
    assert big.id in w._queue_table and len(w._queue.jobs) == 2


def test_hold_and_release_from_the_queue_and_counters(make_window, monkeypatch):
    w = make_window()
    job = _paused_job(w)
    w._hold_job(job.id)
    assert job.status is JobStatus.HELD
    assert _wait(lambda: "ON HOLD" in w._queue_table._rows[job.id].text(2))
    assert "On hold: 1" in w._summary_lbl.text()
    assert w._overall_bar.format() == "No downloads"  # skipped jobs aren't part of the overall progress
    w._release_job(job.id)
    assert _wait(lambda: job.status is JobStatus.DONE)
    assert "On hold" not in w._summary_lbl.text()


def test_held_jobs_do_not_block_the_power_action(make_window):
    w = make_window()
    job = _paused_job(w)
    w._hold_job(job.id)
    c = w._queue.counts()
    assert c[JobStatus.HELD] == 1 and not c[JobStatus.RUNNING] and not c[JobStatus.PENDING]


def test_held_job_survives_a_restart_as_held(make_window):
    import settings

    w = make_window()
    job = _paused_job(w)
    w._hold_job(job.id)
    settings.save_jobs(w._queue.unfinished_snapshot())
    w2 = make_window()
    assert [j.status for j in w2._queue.jobs] == [JobStatus.HELD]


def test_status_styles_cover_every_status():
    from theme import progress_fill, status_style

    for status in JobStatus:
        for theme in ("dark", "light"):
            assert len(status_style(status, theme)) == 3
        assert progress_fill(status).startswith("#")


def test_action_bar_follows_the_selected_download(make_window):
    from dlqueue import Job
    from widgets import JobActionBar

    w = make_window()
    table = w._queue_table
    bar = w._action_bar
    assert isinstance(bar, JobActionBar)
    assert not any(b.isEnabled() for b in bar._buttons)  # nothing selected yet

    job = Job(id=980, url="https://x/v", output_dir="out")
    job.status = JobStatus.PAUSED
    table.update_from_job(job)
    assert table.selected_job_ids() == [980]  # the first row is selected for you
    labels = {b.text(): b.isEnabled() for b in bar._buttons}
    assert labels["Resume"] and labels["Cancel"] and labels["Quality / Subtitles..."]
    assert labels["File Name..."] and labels["Hold"] and labels["Remove"]
    assert not labels["Retry"] and not labels["Split Playlist"]

    job.status = JobStatus.HELD
    table.update_from_job(job)
    assert any(b.text() == "Start" and b.isEnabled() for b in bar._buttons)

    job.status = JobStatus.RUNNING
    table.update_from_job(job)
    labels = {b.text(): b.isEnabled() for b in bar._buttons}
    assert labels["Pause"] and not labels["Quality / Subtitles..."] and not labels["Remove"]


def test_action_bar_button_fires_the_same_signal_as_the_menu(make_window):
    from dlqueue import Job

    w = make_window()
    table = w._queue_table
    job = Job(id=981, url="https://x/v", output_dir="out")
    job.status = JobStatus.PAUSED
    table.update_from_job(job)
    seen: list[int] = []
    # The window's own slot would open a real (modal) dialog and block the test run, so replace it.
    table.options_requested.disconnect()
    table.options_requested.connect(seen.append)
    next(b for b in w._action_bar._buttons if b.text() == "Quality / Subtitles...").click()
    assert seen == [981]
    assert "options" in table.actions_for([job])


def test_split_button_only_for_playlist_downloads(make_window):
    from dlqueue import Job

    w = make_window()
    job = Job(id=982, url="https://x/p", output_dir="out", options={"playlist": True})
    job.status = JobStatus.PAUSED
    w._queue_table.update_from_job(job)
    labels = {b.text(): b.isEnabled() for b in w._action_bar._buttons}
    assert labels["Split Playlist"] and not labels["File Name..."]


def test_options_are_split_into_tabs(make_window):
    w = make_window()
    tabs = w._opt_tabs
    assert [tabs.tabText(i) for i in range(tabs.count())] == ["Basic", "Advanced"]
    # Per-download choices stay visible in the strip under the URL card;
    # the rest lives on the Options tab.
    for ctl in (w._quality_cb, w._format_cb, w._audio_fmt_cb, w._audio_chk, w._playlist_chk):
        assert w._strip_card.isAncestorOf(ctl)
        assert not tabs.isAncestorOf(ctl)
    assert tabs.widget(0).isAncestorOf(w._dir_input)
    assert tabs.widget(1).isAncestorOf(w._clip_start_input)


def test_every_dialog_setting_is_copied_back_after_saving(make_window):
    """Regression: use_aria2c / aria2c_connections were edited in the dialog but never applied."""
    import main_window
    from dialogs import SettingsDialog

    w = make_window()
    dlg = SettingsDialog(w, dict(w._settings), lambda *_: None)
    handled_elsewhere = {
        "theme", "font_scale", "output_dir", "workers", "audio_format", "save_thumbnail",
        "embed_thumbnail", "subtitles_en", "subtitles_fa", "sponsorblock_remove", "clear_archive",
    }
    assert set(dlg.values()) - handled_elsewhere == set(main_window._DIALOG_ONLY_KEYS)


def test_playlist_details_show_downloaded_and_estimated_total(make_window):
    from dlqueue import Job, PlaylistSizeTracker
    from widgets import job_size_text, playlist_summary

    w = make_window()
    tracker = PlaylistSizeTracker(
        durations=[60, 60, 60], estimates=[600, 600, 600], completed={1: 500}
    )
    tracker.note_current(2, 250, 500)
    job = Job(
        id=992,
        url="https://x/pl",
        output_dir="out",
        options={"playlist": True},
        status=JobStatus.RUNNING,
        index=2,
        total=3,
        downloaded_bytes=250,
        total_bytes=500,
        playlist_size=tracker,
    )
    # Size column stays current-item only; the playlist total is in details.
    assert job_size_text(job) == "250 B / 500 B"
    assert playlist_summary(job) == "Downloading item 2 of 3  •  Playlist: 750 B / ~1.6 KB"
    w._queue.adopt_jobs([job])
    w._queue_table.update_from_job(job)
    w._refresh_details()
    assert "Playlist: 750 B / ~1.6 KB" in w._details_lbl.text()


def test_scheduled_new_download_and_queue_actions(make_window, monkeypatch):
    from datetime import datetime, timedelta

    from dlqueue import Schedule

    started = []
    monkeypatch.setattr(ytcore, "download", lambda url, out, **kw: started.append(url) or 0)
    w = make_window()
    w._set_pending_schedule(Schedule.once(datetime.now() + timedelta(hours=2)))
    assert "Scheduled:" in w._schedule_btn.text()
    w._url_input.setText("https://youtu.be/later")
    w._add_download()
    job = w._queue.jobs[0]
    assert job.status is JobStatus.SCHEDULED and started == []
    assert w._pending_schedule is None and w._schedule_btn.text() == "Schedule..."
    assert "Scheduled: 1" in w._summary_lbl.text()
    row = w._queue_table._rows[job.id]
    assert "SCHEDULED" in row.text(2)
    actions = w._queue_table.actions_for([job])
    assert {"schedule", "start_now", "cancel_schedule"} <= set(actions)
    # Cancel Schedule parks it On hold; Start Now from scheduled runs it.
    w._cancel_schedule_job(job.id)
    assert job.status is JobStatus.HELD and job.schedule is None
    assert w._queue.schedule_job(job.id, Schedule.once(datetime.now() + timedelta(hours=1)))
    w._start_now_job(job.id)
    assert _wait(lambda: job.status is JobStatus.DONE)
    assert started == ["https://youtu.be/later"] and job.schedule is None


def test_scheduled_job_blocks_when_finished_power_action(make_window, monkeypatch):
    from datetime import datetime, timedelta

    import power
    from dlqueue import Schedule

    calls = []
    monkeypatch.setattr(power, "run", lambda action: (calls.append(action) or (True, "")))
    w = make_window()
    monkeypatch.setattr(w, "_confirm_power_action", lambda action: True)
    idx = w._after_cb.findData(power.SHUTDOWN)
    if idx < 0:
        pytest.skip("shutdown is not offered on this system")
    job = w._queue.add(
        "https://youtu.be/later",
        "out",
        schedule=Schedule.once(datetime.now() + timedelta(hours=2)),
    )
    w._queue_table.update_from_job(job)
    w._after_cb.setCurrentIndex(idx)
    w._update_counters()
    assert calls == []  # must not power off before the scheduled job runs
    w._start_now_job(job.id)
    assert _wait(lambda: job.status is JobStatus.DONE)
    assert _wait(lambda: calls == [power.SHUTDOWN])


def test_quality_change_recalculates_playlist_estimate(make_window):
    from dlqueue import Job, PlaylistSizeTracker

    w = make_window()
    tracker = PlaylistSizeTracker(durations=[100, 100], estimates=[1000, 1000])
    job = Job(
        id=993,
        url="https://x/pl",
        output_dir="out",
        options={"playlist": True, "max_height": 1080, "audio_only": False},
        status=JobStatus.SCHEDULED,
        total=2,
        playlist_size=tracker,
    )
    from datetime import datetime, timedelta

    from dlqueue import Schedule

    job.schedule = Schedule.once(datetime.now() + timedelta(hours=1))
    w._queue.adopt_jobs([job])
    w._queue_table.update_from_job(job)
    w._job_info[job.id] = ytcore.MediaInfo(
        title="pl",
        uploader=None,
        is_playlist=True,
        count=2,
        qualities=[ytcore.Quality(1080, 30, 900), ytcore.Quality(720, 30, 450)],
        probed_duration=100,
        best_audio_filesize=100,
    )
    w._apply_job_options(job, {"audio_only": False, "max_height": 720, "manual_format": None})
    assert tracker.estimates == [550, 550]
    # No probed info: stale estimate is dropped, not shown.
    w._job_info.pop(job.id)
    w._apply_job_options(job, {"audio_only": False, "max_height": 1080, "manual_format": None})
    assert tracker.estimates == [None, None]
    assert tracker.estimated_total(2) is None
