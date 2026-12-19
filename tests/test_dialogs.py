import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

import presets
import settings


@pytest.fixture()
def make_dialog(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(settings, "SETTINGS_FILE", tmp_path / "cfg" / "settings.json")
    monkeypatch.setattr(settings, "_LEGACY_SETTINGS_FILE", tmp_path / "legacy.json")
    made = []

    def _make():
        from dialogs import SettingsDialog

        dlg = SettingsDialog(None, settings.default_settings(), lambda *_: None)
        made.append(dlg)
        return dlg

    yield _make
    for dlg in made:
        dlg.deleteLater()
    app.processEvents()


def _answer_name(monkeypatch, text, ok=True):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (text, ok))


def _answer_yes(monkeypatch, yes=True):
    reply = QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: reply)


def _no_warning(monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: shown.append(a[2]))
    return shown


def _set_workers(dlg, value):
    """Pick a numeric settings value from its drop-down list (by stored data)."""
    cb = dlg._workers_cb
    cb.setCurrentIndex(cb.findData(value))


def _set_aria_connections(dlg, value):
    cb = dlg._aria_cb
    cb.setCurrentIndex(cb.findData(value))


def test_starts_with_no_presets_and_buttons_disabled(make_dialog):
    dlg = make_dialog()
    assert dlg._preset_cb.count() == 0
    assert not dlg._preset_btns["load"].isEnabled()
    assert dlg._preset_btns["new"].isEnabled()
    assert "No presets yet" in dlg._preset_state_lbl.text()


def test_create_preset_persists_and_is_reported_as_matching(make_dialog, monkeypatch):
    dlg = make_dialog()
    _set_workers(dlg, 6)
    _answer_name(monkeypatch, "  Fast  ")
    dlg._preset_new()
    assert dlg._preset_cb.currentData() == "Fast"
    assert presets.load_presets().get("Fast")["workers"] == 6
    assert "match the preset “Fast”" in dlg._preset_state_lbl.text()
    _set_workers(dlg, 2)
    QApplication.processEvents()
    assert "don't match" in dlg._preset_state_lbl.text()


def test_load_preset_sets_widgets_but_keeps_theme_and_proxy(make_dialog, monkeypatch):
    dlg = make_dialog()
    _set_workers(dlg, 7)
    dlg._audio_fmt_cb.setCurrentText("opus")
    _answer_name(monkeypatch, "Music")
    dlg._preset_new()
    _set_workers(dlg, 1)
    dlg._audio_fmt_cb.setCurrentText("mp3")
    dlg._proxy_edit.setText("http://proxy:8080")
    dlg._theme_cb.setCurrentIndex(1)
    dlg._preset_load()
    vals = dlg.values()
    assert vals["workers"] == 7 and vals["audio_format"] == "opus"
    assert vals["proxy"] == "http://proxy:8080"
    assert vals["theme"] == "light"


def test_duplicate_name_and_content_are_refused_with_a_message(make_dialog, monkeypatch):
    dlg = make_dialog()
    warnings = _no_warning(monkeypatch)
    _answer_name(monkeypatch, "A")
    dlg._preset_new()
    _answer_name(monkeypatch, "A")
    _set_workers(dlg, 5)
    dlg._preset_new()
    assert "already exists" in warnings[-1]
    _answer_name(monkeypatch, "B")
    _set_workers(dlg, dlg._presets.get("A")["workers"])
    dlg._preset_new()
    assert "already contains" in warnings[-1]
    assert dlg._presets.names() == ["A"]


def test_overwrite_requires_confirmation(make_dialog, monkeypatch):
    dlg = make_dialog()
    _answer_name(monkeypatch, "A")
    _set_workers(dlg, 3)
    dlg._preset_new()
    _set_workers(dlg, 5)
    _answer_yes(monkeypatch, False)
    dlg._preset_overwrite()
    assert dlg._presets.get("A")["workers"] == 3
    _answer_yes(monkeypatch, True)
    dlg._preset_overwrite()
    assert dlg._presets.get("A")["workers"] == 5
    assert presets.load_presets().get("A")["workers"] == 5


def test_rename_and_delete(make_dialog, monkeypatch):
    dlg = make_dialog()
    _answer_name(monkeypatch, "Old")
    dlg._preset_new()
    _answer_name(monkeypatch, "New")
    dlg._preset_rename()
    assert dlg._presets.names() == ["New"] and dlg._preset_cb.currentData() == "New"
    _answer_yes(monkeypatch, False)
    dlg._preset_delete()
    assert dlg._presets.names() == ["New"]
    _answer_yes(monkeypatch, True)
    dlg._preset_delete()
    assert dlg._presets.names() == []
    assert not presets.presets_file().exists()
    assert not dlg._preset_btns["delete"].isEnabled()


def test_cancelled_name_prompt_changes_nothing(make_dialog, monkeypatch):
    dlg = make_dialog()
    _answer_name(monkeypatch, "X", ok=False)
    dlg._preset_new()
    assert dlg._presets.names() == []


def test_presets_are_loaded_from_disk_on_open(make_dialog):
    store = presets.PresetStore()
    store.create("Saved", {**settings.default_settings(), "retries": 4})
    presets.save_presets(store)
    dlg = make_dialog()
    assert dlg._preset_cb.count() == 1 and dlg._preset_cb.itemText(0) == "Saved"
    assert dlg._preset_btns["load"].isEnabled()


# ----- JobOptionsDialog -----
import ytcore  # noqa: E402


def _info(subs=(), heights=(1080, 720)):
    return ytcore.MediaInfo(
        title="T",
        uploader=None,
        is_playlist=False,
        count=1,
        qualities=[ytcore.Quality(h) for h in heights],
        subtitles=list(subs),
    )


TRACKS = (
    ytcore.SubtitleTrack("en", "English"),
    ytcore.SubtitleTrack("fr", "French"),
    ytcore.SubtitleTrack("de", "German", auto=True),
)


@pytest.fixture()
def make_job_dialog():
    app = QApplication.instance() or QApplication([])
    made = []

    def _make(options=None, info=None, note=""):
        from dialogs import JobOptionsDialog

        dlg = JobOptionsDialog(None, "My title", options or {}, info, note=note)
        made.append(dlg)
        return dlg

    yield _make
    for dlg in made:
        dlg.deleteLater()
    app.processEvents()


def _check(dlg, *langs):
    from PySide6.QtCore import Qt

    for i in range(dlg._list.count()):
        item = dlg._list.item(i)
        want = item.data(Qt.ItemDataRole.UserRole) in langs
        item.setCheckState(Qt.CheckState.Checked if want else Qt.CheckState.Unchecked)


def test_job_dialog_prefills_from_options(make_job_dialog):
    dlg = make_job_dialog(
        {"max_height": 720, "subtitles": True, "sub_langs": "fr", "audio_format": "opus"}, _info(TRACKS)
    )
    assert dlg._quality_cb.currentData() == 720
    assert dlg._audio_fmt_cb.currentText() == "opus"
    assert dlg._checked_langs() == ["fr"]
    assert dlg.values()["max_height"] == 720


def test_job_dialog_audio_only_disables_quality_and_clears_height(make_job_dialog):
    dlg = make_job_dialog({"max_height": 720}, _info())
    dlg._audio_chk.setChecked(True)
    assert dlg._audio_fmt_cb.isEnabled() and not dlg._quality_cb.isEnabled()
    vals = dlg.values()
    assert vals["audio_only"] is True and vals["max_height"] is None


def test_job_dialog_subtitle_selection_and_auto_flag(make_job_dialog):
    dlg = make_job_dialog({}, _info(TRACKS))
    _check(dlg, "en", "fr")
    vals = dlg.values()
    assert vals["subtitles"] is True and vals["sub_langs"] == "en,fr" and vals["auto_subtitles"] is False
    _check(dlg, "en", "de")
    vals = dlg.values()
    assert vals["sub_langs"] == "en,de" and vals["auto_subtitles"] is True
    dlg._clear_selection()
    vals = dlg.values()
    assert vals["subtitles"] is False and vals["sub_langs"] == ""


def test_job_dialog_filter_hides_non_matching_languages(make_job_dialog):
    dlg = make_job_dialog({}, _info(TRACKS))
    dlg._filter.setText("fre")
    hidden = [dlg._list.item(i).isHidden() for i in range(dlg._list.count())]
    assert hidden == [True, False, True]  # list order follows TRACKS (en, fr, de)
    dlg._filter.setText("")
    assert not any(dlg._list.item(i).isHidden() for i in range(dlg._list.count()))


def test_job_dialog_keeps_unlisted_languages_for_playlists_only(make_job_dialog):
    opts = {"subtitles": True, "sub_langs": "en,fa", "auto_subtitles": True}
    single = make_job_dialog(dict(opts), _info(TRACKS)).values()
    assert single["sub_langs"] == "en"
    playlist = make_job_dialog({**opts, "playlist": True}, _info(TRACKS)).values()
    assert playlist["sub_langs"] == "en,fa" and playlist["auto_subtitles"] is True


def test_job_dialog_without_tracks_leaves_subtitle_options_alone(make_job_dialog):
    for info in (None, _info(())):
        vals = make_job_dialog({"subtitles": True, "sub_langs": "en"}, info).values()
        assert "subtitles" not in vals and "sub_langs" not in vals and "auto_subtitles" not in vals


def test_job_dialog_keeps_a_current_height_the_site_does_not_list(make_job_dialog):
    dlg = make_job_dialog({"max_height": 480}, None, note="lookup failed")
    assert dlg._quality_cb.currentData() == 480
    assert dlg.values()["max_height"] == 480


# ----- aria2c controls -----
def test_aria_connections_enabled_only_with_aria_and_saved_in_values(make_dialog, monkeypatch):
    import ytcore

    monkeypatch.setattr(ytcore, "aria2c_path", lambda: "/usr/bin/aria2c")
    dlg = make_dialog()
    assert not dlg._aria_cb.isEnabled()
    dlg._aria_chk.setChecked(True)
    _set_aria_connections(dlg, 10)
    assert dlg._aria_cb.isEnabled() and dlg._aria_note.isHidden()
    vals = dlg.values()
    assert vals["use_aria2c"] is True and vals["aria2c_connections"] == 10


# ----- numeric settings are fixed lists, not spin boxes -----
def test_numeric_settings_are_lists_and_round_trip(make_dialog, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QComboBox, QSpinBox

    from dialogs import SettingsDialog

    dlg = make_dialog()
    for attr in (
        "_scale_cb",
        "_workers_cb",
        "_fetch_workers_cb",
        "_retries_cb",
        "_frag_retries_cb",
        "_ratelimit_cb",
        "_aria_cb",
    ):
        widget = getattr(dlg, attr)
        assert isinstance(widget, QComboBox), attr
        assert not isinstance(widget, QSpinBox), attr
    assert dlg._wheel_guard is not None
    _set_workers(dlg, 6)
    dlg._ratelimit_cb.setCurrentIndex(dlg._ratelimit_cb.findData(1024))
    vals = dlg.values()
    assert vals["workers"] == 6
    assert vals["ratelimit_kbps"] == 1024

    # A saved value outside the fixed lists is kept as a custom entry.
    custom = settings.default_settings()
    custom["ratelimit_kbps"] = 300
    custom["retries"] = 7
    dlg2 = SettingsDialog(None, custom, lambda *_: None)
    assert dlg2.values()["ratelimit_kbps"] == 300
    assert dlg2.values()["retries"] == 7
    dlg2.deleteLater()


def test_aria_note_appears_when_aria2c_is_missing(make_dialog, monkeypatch):
    import ytcore

    monkeypatch.setattr(ytcore, "aria2c_path", lambda: None)
    dlg = make_dialog()
    dlg._aria_chk.setChecked(True)
    assert not dlg._aria_note.isHidden() and "not found" in dlg._aria_note.text()


def test_job_dialog_can_open_before_the_lookup_and_be_filled_later():
    from dialogs import JobOptionsDialog

    app = QApplication.instance() or QApplication([])
    dlg = JobOptionsDialog(None, "T", {"max_height": 720}, None, loading=True)
    assert dlg._list.isHidden() and "Looking up" in dlg._status_lbl.text()
    assert dlg.values()["max_height"] == 720  # the placeholder quality list never changes the job
    dlg.set_info(_info(TRACKS, heights=(1080, 720)), note="")
    assert dlg._quality_cb.currentData() == 720
    assert dlg._list.count() == 3 and not dlg._list.isHidden() and dlg._status_lbl.isHidden()
    dlg.set_info(None, note="lookup failed")
    assert dlg._list.isHidden() and dlg._list.count() == 0 and not dlg._note_lbl.isHidden()
    dlg.deleteLater()
    app.processEvents()


def test_job_dialog_subtitle_rows_get_an_explicit_height(make_job_dialog):
    dlg = make_job_dialog({}, _info(TRACKS))
    heights = {dlg._list.item(i).sizeHint().height() for i in range(dlg._list.count())}
    assert heights == {dlg.ROW_HEIGHT}  # not left to a size computed before the list was styled


def test_ffmpeg_path_is_saved_in_values_and_reset_clears_it(make_dialog):
    dlg = make_dialog()
    dlg._ffmpeg_path_edit.setText("  /opt/ff/ffmpeg ")
    assert dlg.values()["ffmpeg_path"] == "/opt/ff/ffmpeg"
    for key, (_get, setter) in dlg._bindings().items():
        setter(settings.default_settings()[key])
    assert dlg.values()["ffmpeg_path"] == ""


# ----- ScheduleDialog -----
def test_schedule_dialog_once_daily_and_clear():
    from datetime import datetime

    from PySide6.QtCore import QDate, QTime
    from PySide6.QtWidgets import QDateEdit

    from dialogs import ScheduleDialog
    from dlqueue import Schedule
    from widgets import TimeBox

    app = QApplication.instance() or QApplication([])
    dlg = ScheduleDialog(None, now=datetime(2026, 1, 1, 12, 0))
    # Separate date and time boxes, defaulting to now + 1 hour.
    assert isinstance(dlg._once_date, QDateEdit) and dlg._once_date.calendarPopup()
    assert isinstance(dlg._once_time, TimeBox)
    assert dlg._once_date.displayFormat() == "yyyy-MM-dd"
    # Default 13:00 shows as 01:00 PM in the 12-hour box.
    assert dlg._once_time._hour.value() == 1
    assert dlg._once_time._ampm.currentText() == "PM"
    assert dlg.schedule() == Schedule.once(datetime(2026, 1, 1, 13, 0))

    dlg._once_date.setDate(QDate(2026, 1, 2))
    dlg._once_time.setTime(QTime(2, 30))
    assert dlg.schedule() == Schedule.once(datetime(2026, 1, 2, 2, 30))

    dlg._daily_radio.setChecked(True)
    dlg._window_start.setTime(QTime(23, 0))
    dlg._window_end.setTime(QTime(7, 0))
    assert dlg.schedule() == Schedule.daily("23:00", "07:00")
    assert not dlg._once_date.isEnabled() and not dlg._once_time.isEnabled()
    assert dlg._window_start.isEnabled() and dlg._window_end.isEnabled()

    existing = Schedule.daily("02:00", "07:00")
    dlg2 = ScheduleDialog(None, existing, allow_clear=True)
    assert dlg2._daily_radio.isChecked()
    dlg2._clear()
    assert dlg2.cleared and dlg2.schedule() is None
    dlg.deleteLater()
    dlg2.deleteLater()
    app.processEvents()


def test_time_box_conversions_and_steppers():
    from PySide6.QtCore import QTime

    from widgets import TimeBox

    app = QApplication.instance() or QApplication([])
    box = TimeBox()
    for hour, minute, shown in [
        (0, 0, (12, 0, "AM")),
        (12, 0, (12, 0, "PM")),
        (0, 30, (12, 30, "AM")),
        (13, 5, (1, 5, "PM")),
        (23, 59, (11, 59, "PM")),
        (2, 0, (2, 0, "AM")),
    ]:
        box.setTime(QTime(hour, minute))
        assert (box._hour.value(), box._minute.value(), box._ampm.currentText()) == shown
        assert box.time() == QTime(hour, minute)  # round-trips to 24-hour

    # Hour and minute steppers are independent.
    box.setTime(QTime(14, 5))
    box._hour.stepUp()
    assert box.time() == QTime(15, 5)
    box._minute.stepDown()
    assert box.time() == QTime(15, 4)
    # Wrapping: minute 59 -> 00, hour 12 -> 1 (AM/PM untouched).
    box.setTime(QTime(12, 59))
    box._minute.stepUp()
    box._hour.stepUp()
    assert box.time() == QTime(13, 0)
    box.deleteLater()
    app.processEvents()


def test_schedule_dialog_rejects_equal_daily_window(monkeypatch):
    from datetime import datetime

    from PySide6.QtCore import QTime
    from PySide6.QtWidgets import QDialog

    import dialogs
    from dialogs import ScheduleDialog

    app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(
        dialogs.QMessageBox,
        "warning",
        staticmethod(lambda *args: warnings.append(args)),
    )
    dlg = ScheduleDialog(None, now=datetime(2026, 1, 1, 12, 0))
    dlg._daily_radio.setChecked(True)
    dlg._window_start.setTime(QTime(2, 0))
    dlg._window_end.setTime(QTime(2, 0))
    dlg.accept()
    assert warnings and "same time" in warnings[0][2]
    assert dlg.result() != QDialog.DialogCode.Accepted
    dlg.deleteLater()
    app.processEvents()


def test_schedule_dialog_existing_once_round_trips():
    from datetime import datetime

    from dialogs import ScheduleDialog
    from dlqueue import Schedule

    app = QApplication.instance() or QApplication([])
    existing = Schedule.once(datetime(2027, 3, 4, 5, 6))
    dlg = ScheduleDialog(None, existing, allow_clear=True)
    assert dlg._once_radio.isChecked()
    assert dlg._once_date.date().toPython().isoformat() == "2027-03-04"
    assert dlg._once_time.time().toString("HH:mm") == "05:06"
    assert dlg.schedule() == existing
    dlg.deleteLater()
    app.processEvents()


def test_schedule_dialog_rejects_past_once(monkeypatch):
    from datetime import datetime

    from PySide6.QtCore import QDate, QTime
    from PySide6.QtWidgets import QDialog

    import dialogs
    from dialogs import ScheduleDialog

    app = QApplication.instance() or QApplication([])
    warnings = []
    monkeypatch.setattr(
        dialogs.QMessageBox,
        "warning",
        staticmethod(lambda *args: warnings.append(args)),
    )
    dlg = ScheduleDialog(None, now=datetime(2026, 1, 1, 12, 0))
    dlg._once_date.setDate(QDate(2020, 1, 1))
    dlg._once_time.setTime(QTime(2, 0))
    dlg.accept()
    assert warnings and "in the future" in warnings[0][2]
    assert dlg.result() != QDialog.DialogCode.Accepted
    dlg.deleteLater()
    app.processEvents()
