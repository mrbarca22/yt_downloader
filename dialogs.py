"""Modal dialogs: BatchImportDialog, HelpDialog, and SettingsDialog."""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QDate, QEvent, QObject, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDateEdit,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTextBrowser,
    QTimeEdit,
    QVBoxLayout,
    QWidget,
)

import help_content
import presets
import ytcore
from dlqueue import Schedule
from settings import (
    DEFAULT_OUTPUT_DIR,
    LOG_FILE,
    SETTINGS_FILE,
    SPONSORBLOCK_CATEGORIES,
    default_settings,
    normalize_sponsorblock_categories,
)
from theme import THEMES
from widgets import AutoCloseComboBox, ElidedLabel, FlowLayout, human_size, open_folder


class BatchImportDialog(QDialog):
    """Dialog for pasting multiple URLs or loading them from a .txt file."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch Import URLs — YT Downloader")
        self.resize(580, 420)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        hdr = QLabel("Paste one media URL per line (or load a .txt file):")
        hdr.setObjectName("SectionTitle")
        hdr.setWordWrap(True)
        root.addWidget(hdr)

        top_btns = QHBoxLayout()
        paste_btn = QPushButton("Paste Clipboard")
        paste_btn.setObjectName("SmallBtn")
        paste_btn.clicked.connect(self._paste_clip)
        top_btns.addWidget(paste_btn)

        load_btn = QPushButton("Load .txt File...")
        load_btn.setObjectName("SmallBtn")
        load_btn.clicked.connect(self._load_txt)
        top_btns.addWidget(load_btn)

        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("SmallBtn")
        clear_btn.clicked.connect(lambda: self._text.clear())
        top_btns.addWidget(clear_btn)

        top_btns.addStretch()
        self._count_lbl = QLabel()
        self._count_lbl.setObjectName("Dim")
        top_btns.addWidget(self._count_lbl)
        root.addLayout(top_btns)

        self._text = QPlainTextEdit()
        self._text.setPlaceholderText(
            "https://www.youtube.com/watch?v=...\nhttps://www.youtube.com/watch?v=..."
        )
        self._text.textChanged.connect(self._update_count)
        root.addWidget(self._text, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        add_btn = QPushButton("+ Queue All")
        add_btn.setObjectName("Primary")
        add_btn.clicked.connect(self.accept)
        btn_row.addWidget(add_btn)
        root.addLayout(btn_row)
        self._update_count()

    def _paste_clip(self) -> None:
        clip = QApplication.clipboard().text()
        if clip:
            cur = self._text.toPlainText().strip()
            self._text.setPlainText(f"{cur}\n{clip}" if cur else clip)

    def _load_txt(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open URL List", str(Path.home()), "Text Files (*.txt);;All Files (*)"
        )
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8", errors="ignore")
            cur = self._text.toPlainText().strip()
            self._text.setPlainText(f"{cur}\n{content}" if cur else content)
        except OSError as exc:
            QMessageBox.warning(self, "Read Error", f"Could not read file:\n{exc}")

    def _scan(self) -> tuple[list[str], int]:
        """(unique valid links, number of non-empty lines skipped because they are not links)."""
        out: list[str] = []
        seen: set[str] = set()
        skipped = 0
        for line in self._text.toPlainText().splitlines():
            u = line.strip()
            if not u or u.startswith("#"):
                continue
            if not ytcore.looks_like_url(u):
                skipped += 1
            elif u not in seen:
                seen.add(u)
                out.append(u)
        return out, skipped

    def urls(self) -> list[str]:
        return self._scan()[0]

    def _update_count(self) -> None:
        urls, skipped = self._scan()
        if skipped:
            self._count_lbl.setText(f"{len(urls)} URL(s), {skipped} line(s) skipped (not a link)")
        else:
            self._count_lbl.setText(f"{len(urls)} URL(s)")


class PowerCountdownDialog(QDialog):
    """'Shutting down in N s' with Cancel / Do it now; accepted when the countdown ends or on 'now'."""

    def __init__(self, parent: QWidget, action_label: str, seconds: int = 60) -> None:
        super().__init__(parent)
        self.setWindowTitle("Queue finished")
        self.setModal(True)
        self._left = max(1, int(seconds))
        self._action = action_label.lower()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(14)
        self._lbl = QLabel()
        self._lbl.setObjectName("SectionTitle")
        self._lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self._lbl)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        now = QPushButton("Do it now")
        now.setObjectName("Primary")
        now.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(now)
        row.addStretch()
        lay.addLayout(row)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._show_left()
        self._timer.start()

    def _show_left(self) -> None:
        self._lbl.setText(f"All downloads finished.\nWill {self._action} in {self._left} s")

    def _tick(self) -> None:
        self._left -= 1
        if self._left <= 0:
            self._timer.stop()
            self.accept()
        else:
            self._show_left()


class HelpDialog(QDialog):
    """User Guide with Quick Start, Proxy/Cookies Tutorial & Troubleshooting."""

    def __init__(self, parent: QWidget, initial_tab: int = 0) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            self.resize(max(760, int(avail.width() * 0.62)), max(620, int(avail.height() * 0.80)))
        else:
            self.resize(820, 680)
        self.setMinimumSize(640, 500)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        top = QHBoxLayout()
        self._hdr_lbl = QLabel()
        self._hdr_lbl.setObjectName("Title")
        top.addWidget(self._hdr_lbl)
        top.addStretch()

        root.addLayout(top)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        self._close_btn = QPushButton("Close")
        self._close_btn.setObjectName("Primary")
        self._close_btn.clicked.connect(self.accept)
        btn_row.addWidget(self._close_btn)
        root.addLayout(btn_row)

        self._render(initial_tab)

    def _render(self, tab_idx: int) -> None:
        data = help_content.get_help_dialog_content()
        self.setWindowTitle(data["title"])
        self._hdr_lbl.setText(data["title"])
        self._close_btn.setText(data["close_btn"])

        self._tabs.clear()
        for tab_title, html in data["tabs"]:
            browser = QTextBrowser()
            browser.setOpenExternalLinks(True)
            browser.setHtml(html)
            self._tabs.addTab(browser, tab_title)

        if 0 <= tab_idx < self._tabs.count():
            self._tabs.setCurrentIndex(tab_idx)



class LogViewerDialog(QDialog):
    """In-app viewer for the rotating app.log file with level filter & live search."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWindowTitle("Application Log — YT Downloader")
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        self.resize(860, 560)
        self.setMinimumSize(620, 400)
        self._raw_lines: list[str] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        path_lbl = QLabel(f"Log file: {LOG_FILE}")
        path_lbl.setObjectName("Dim")
        path_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        root.addWidget(path_lbl)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)

        filter_row.addWidget(QLabel("Level:"))
        self._level_cb = AutoCloseComboBox()
        self._level_cb.addItem("All Levels", "ALL")
        self._level_cb.addItem("ERROR / CRITICAL", "ERROR")
        self._level_cb.addItem("WARNING+", "WARNING")
        self._level_cb.addItem("INFO", "INFO")
        self._level_cb.currentIndexChanged.connect(self._apply_filter)
        filter_row.addWidget(self._level_cb)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Search log messages (e.g. ffmpeg, 429, Job 1)...")
        self._search_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._search_edit, 1)

        clr_search_btn = QPushButton("Clear")
        clr_search_btn.setObjectName("SmallBtn")
        clr_search_btn.clicked.connect(self._reset_filters)
        filter_row.addWidget(clr_search_btn)

        self._match_lbl = QLabel("")
        self._match_lbl.setObjectName("Dim")
        filter_row.addWidget(self._match_lbl)
        root.addLayout(filter_row)

        self._text = QPlainTextEdit()
        self._text.setReadOnly(True)
        self._text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        root.addWidget(self._text, 1)

        btn_row = QHBoxLayout()
        refresh_btn = QPushButton("Refresh")
        refresh_btn.setObjectName("SmallBtn")
        refresh_btn.clicked.connect(self._load_log)
        btn_row.addWidget(refresh_btn)

        copy_btn = QPushButton("Copy Shown")
        copy_btn.setObjectName("SmallBtn")
        copy_btn.clicked.connect(self._copy_all)
        btn_row.addWidget(copy_btn)

        folder_btn = QPushButton("Open Log Folder")
        folder_btn.setObjectName("SmallBtn")
        folder_btn.clicked.connect(lambda: open_folder(str(LOG_FILE.parent)))
        btn_row.addWidget(folder_btn)

        clear_btn = QPushButton("Clear Log")
        clear_btn.setObjectName("DangerSmall")
        clear_btn.clicked.connect(self._clear_log)
        btn_row.addWidget(clear_btn)

        btn_row.addStretch()
        close_btn = QPushButton("Close")
        close_btn.setObjectName("Primary")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        root.addLayout(btn_row)

        self._load_log()

    def _reset_filters(self) -> None:
        self._level_cb.setCurrentIndex(0)
        self._search_edit.clear()

    def _load_log(self) -> None:
        if not LOG_FILE.is_file():
            self._raw_lines = []
            self._text.setPlainText("(Log file is empty or has not been created yet.)")
            self._match_lbl.setText("0 lines")
            return
        try:
            content = LOG_FILE.read_text(encoding="utf-8", errors="replace")
            self._raw_lines = content.splitlines()
            self._apply_filter()
        except OSError as exc:
            self._raw_lines = []
            self._text.setPlainText(f"Could not read log file:\n{exc}")
            self._match_lbl.setText("")

    def _apply_filter(self) -> None:
        if not self._raw_lines:
            self._text.setPlainText("(Log file is empty.)")
            self._match_lbl.setText("0 lines")
            return

        level = str(self._level_cb.currentData() or "ALL")
        needle = self._search_edit.text().strip().lower()

        filtered: list[str] = []
        keep_continuation = level == "ALL"
        for line in self._raw_lines:
            has_level = any(tok in line for tok in (" INFO ", " WARNING ", " ERROR ", " CRITICAL ", " DEBUG "))
            if has_level:
                if level == "ALL":
                    level_ok = True
                elif level == "ERROR":
                    level_ok = (" ERROR " in line) or (" CRITICAL " in line)
                elif level == "WARNING":
                    level_ok = (" WARNING " in line) or (" ERROR " in line) or (" CRITICAL " in line)
                else:
                    level_ok = " INFO " in line
                keep_continuation = level_ok
            else:
                # Keep multi-line traceback lines attached to their parent log entry.
                level_ok = keep_continuation

            if not level_ok:
                continue
            if needle and needle not in line.lower():
                continue
            filtered.append(line)

        self._text.setPlainText("\n".join(filtered) if filtered else "(No matching log lines.)")
        self._match_lbl.setText(f"{len(filtered)} / {len(self._raw_lines)} lines")
        sb = self._text.verticalScrollBar()
        sb.setValue(sb.maximum())

    def _copy_all(self) -> None:
        QApplication.clipboard().setText(self._text.toPlainText())

    def _clear_log(self) -> None:
        try:
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            LOG_FILE.write_text("", encoding="utf-8")
            self._load_log()
        except OSError as exc:
            QMessageBox.warning(self, "Clear Log Failed", f"Could not clear log file:\n{exc}")

class ScheduleDialog(QDialog):
    """Pick a one-off start date/time or a repeating daily download window."""

    def __init__(
        self,
        parent: QWidget | None,
        schedule: Schedule | None = None,
        *,
        allow_clear: bool = False,
        now: datetime | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Schedule Download — YT Downloader")
        self.setMinimumWidth(500)
        self._cleared = False
        now = now or datetime.now()

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        head = QLabel("When may this download run?")
        head.setObjectName("SectionTitle")
        root.addWidget(head)

        self._once_radio = QRadioButton("Start once at:")
        # Separate date and time boxes: the calendar popup covers the date,
        # and the time gets its own stepper box instead of being typed into
        # the tail of a combined date-time field.
        self._once_date = QDateEdit()
        self._once_date.setDisplayFormat("yyyy-MM-dd")
        self._once_date.setCalendarPopup(True)
        self._once_date.setToolTip("Pick a date")
        self._once_time = QTimeEdit()
        self._once_time.setToolTip("Pick a time (24-hour)")
        default_once = (now + timedelta(hours=1)).replace(second=0, microsecond=0)
        self._once_date.setDate(QDate(default_once.date()))
        self._once_time.setTime(QTime(default_once.hour, default_once.minute))
        self._once_date_lbl = QLabel("Date")
        self._once_time_lbl = QLabel("Time")
        once_row = QHBoxLayout()
        once_row.addWidget(self._once_radio)
        once_row.addWidget(self._once_date_lbl)
        once_row.addWidget(self._once_date, 1)
        once_row.addWidget(self._once_time_lbl)
        once_row.addWidget(self._once_time)
        root.addLayout(once_row)

        self._daily_radio = QRadioButton("Every day between:")
        self._window_start = QTimeEdit(QTime(2, 0))
        self._window_end = QTimeEdit(QTime(7, 0))
        for edit in (self._once_time, self._window_start, self._window_end):
            edit.setDisplayFormat("HH:mm")
            edit.setWrapping(True)
            # Steppers adjust minutes first; click the hour to step hours.
            edit.setCurrentSection(QTimeEdit.Section.MinuteSection)
        daily_row = QHBoxLayout()
        daily_row.addWidget(self._daily_radio)
        daily_row.addWidget(self._window_start)
        daily_row.addWidget(QLabel("and"))
        daily_row.addWidget(self._window_end)
        daily_row.addStretch(1)
        root.addLayout(daily_row)

        note = QLabel(
            "A daily window may cross midnight (for example 23:00–07:00). "
            "At the window end, running scheduled downloads pause and resume in the next window. "
            "The app must stay open or minimized for schedules to fire; it does not wake the computer."
        )
        note.setObjectName("Dim")
        note.setWordWrap(True)
        root.addWidget(note)

        if schedule is not None and schedule.mode == "daily":
            self._daily_radio.setChecked(True)
            self._window_start.setTime(QTime.fromString(schedule.window_start or "02:00", "HH:mm"))
            self._window_end.setTime(QTime.fromString(schedule.window_end or "07:00", "HH:mm"))
        else:
            self._once_radio.setChecked(True)
            if schedule is not None and schedule.start_at is not None:
                self._once_date.setDate(QDate(schedule.start_at.date()))
                self._once_time.setTime(QTime(schedule.start_at.hour, schedule.start_at.minute))
        self._sync_enabled()
        self._once_radio.toggled.connect(self._sync_enabled)
        self._daily_radio.toggled.connect(self._sync_enabled)

        btn_row = QHBoxLayout()
        if allow_clear and schedule is not None:
            clear_btn = QPushButton("No Schedule")
            clear_btn.setObjectName("SmallBtn")
            clear_btn.clicked.connect(self._clear)
            btn_row.addWidget(clear_btn)
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        ok_btn = QPushButton("OK")
        ok_btn.setObjectName("Primary")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)

    def _once_datetime(self) -> datetime:
        day = self._once_date.date().toPython()
        clock = self._once_time.time().toPython()
        return datetime(day.year, day.month, day.day, clock.hour, clock.minute)

    def _sync_enabled(self, *_args: object) -> None:
        once = self._once_radio.isChecked()
        for widget in (self._once_date, self._once_time, self._once_date_lbl, self._once_time_lbl):
            widget.setEnabled(once)
        daily = self._daily_radio.isChecked()
        self._window_start.setEnabled(daily)
        self._window_end.setEnabled(daily)

    def _clear(self) -> None:
        self._cleared = True
        super().accept()

    @property
    def cleared(self) -> bool:
        return self._cleared

    def schedule(self) -> Schedule | None:
        if self._cleared:
            return None
        if self._daily_radio.isChecked():
            return Schedule.daily(
                self._window_start.time().toString("HH:mm"),
                self._window_end.time().toString("HH:mm"),
            )
        return Schedule.once(self._once_datetime())

    def accept(self) -> None:  # noqa: D102 - Qt override
        if self._daily_radio.isChecked() and self._window_start.time() == self._window_end.time():
            QMessageBox.warning(
                self,
                "Schedule Download",
                "The daily window cannot start and end at the same time.",
            )
            return
        if self._once_radio.isChecked():
            start = self._once_datetime()
            if start <= datetime.now():
                QMessageBox.warning(
                    self,
                    "Schedule Download",
                    "Choose a start date and time in the future, or use Start Now.",
                )
                return
        super().accept()


class JobOptionsDialog(QDialog):
    """Quality and subtitle choices for one queued download ("Select Quality / Subtitles...").

    Modelled on the per-item formats / subtitle windows of ytdlp-interface (MIT). `info` holds what
    the site offers. The dialog can open before it is known (`loading=True`) and be filled by
    `set_info()` when the lookup ends; without info (the lookup failed) only the audio / quality
    basics can be changed.
    """

    AUDIO_FORMATS = ("mp3", "m4a", "opus")
    ROW_HEIGHT = 32

    def __init__(
        self,
        parent: QWidget | None,
        title: str,
        options: dict,
        info: ytcore.MediaInfo | None,
        note: str = "",
        loading: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Quality & Subtitles — YT Downloader")
        self.setMinimumSize(460, 420)
        self.resize(520, 560)
        self._tracks: list[ytcore.SubtitleTrack] = []
        self._playlist = bool(options.get("playlist"))
        self._orig_auto = bool(options.get("auto_subtitles", True))
        self._cur_height = options.get("max_height")
        self._cur_manual_format = options.get("manual_format")
        wanted = [x.strip() for x in str(options.get("sub_langs") or "").split(",") if x.strip()]
        self._wanted = wanted if options.get("subtitles") else []

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        head = ElidedLabel(title)
        head.setObjectName("SectionTitle")
        root.addWidget(head)
        self._note_lbl = QLabel(note)
        self._note_lbl.setObjectName("Dim")
        self._note_lbl.setWordWrap(True)
        self._note_lbl.setVisible(bool(note))
        root.addWidget(self._note_lbl)

        form = QFormLayout()
        form.setSpacing(10)
        self._audio_chk = QCheckBox("Audio only")
        self._audio_chk.setChecked(bool(options.get("audio_only", False)))
        self._audio_fmt_cb = AutoCloseComboBox()
        self._audio_fmt_cb.addItems(self.AUDIO_FORMATS)
        fmt = str(options.get("audio_format") or "mp3").lower()
        if fmt in self.AUDIO_FORMATS:
            self._audio_fmt_cb.setCurrentText(fmt)
        audio_row = QHBoxLayout()
        audio_row.addWidget(self._audio_chk)
        audio_row.addWidget(self._audio_fmt_cb)
        audio_row.addStretch(1)
        form.addRow("Type:", audio_row)

        self._quality_cb = AutoCloseComboBox()
        form.addRow("Quality:", self._quality_cb)
        self._format_cb = AutoCloseComboBox()
        self._format_cb.setToolTip("Optional exact format; Auto uses the Quality choice")
        form.addRow("Exact Format:", self._format_cb)
        root.addLayout(form)
        self._audio_chk.toggled.connect(self._sync_audio)

        sec = QLabel("Subtitles")
        sec.setObjectName("SectionTitle")
        root.addWidget(sec)

        self._status_lbl = QLabel("")
        self._status_lbl.setObjectName("Dim")
        self._status_lbl.setWordWrap(True)
        root.addWidget(self._status_lbl)

        self._filter = QLineEdit()
        self._filter.setPlaceholderText("Filter languages...")
        self._filter.setClearButtonEnabled(True)
        self._filter.textChanged.connect(self._apply_filter)
        root.addWidget(self._filter)

        self._list = QListWidget()
        self._list.setSpacing(2)
        self._list.setUniformItemSizes(True)
        self._list.itemChanged.connect(lambda *_: self._update_count())
        root.addWidget(self._list, 1)

        self._count_lbl = QLabel("")
        self._count_lbl.setObjectName("Dim")
        self._clear_btn = QPushButton("Clear selection")
        self._clear_btn.setObjectName("SmallBtn")
        self._clear_btn.clicked.connect(self._clear_selection)
        self._list_row = QWidget()
        row = QHBoxLayout(self._list_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._count_lbl, 1)
        row.addWidget(self._clear_btn)
        root.addWidget(self._list_row)
        root.addStretch(0)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        ok_btn = QPushButton("OK")
        ok_btn.setObjectName("Primary")
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self.accept)
        btn_row.addWidget(ok_btn)
        root.addLayout(btn_row)

        self._loaded = False
        if loading:
            self._show_loading()
        else:
            self.set_info(info, note)
        self._sync_audio(self._audio_chk.isChecked())

    # ---- filling in what the site offers ----
    def _show_loading(self) -> None:
        self._quality_cb.clear()
        self._quality_cb.addItem("Best Available", None)
        self._quality_cb.addItem("Looking up the available qualities...", None)
        self._quality_cb.setCurrentIndex(0)
        self._format_cb.clear()
        self._format_cb.addItem("Auto (use Quality)", None)
        self._format_cb.addItem("Looking up exact formats...", None)
        self._status_lbl.setText("Looking up the available subtitles... (you can already change the type above)")
        self._status_lbl.show()
        self._filter.hide()
        self._list.hide()
        self._list_row.hide()

    def set_info(self, info: ytcore.MediaInfo | None, note: str = "") -> None:
        """Fill the quality and subtitle lists (called once the lookup has finished, or with None if it failed)."""
        self._loaded = True
        self._note_lbl.setText(note)
        self._note_lbl.setVisible(bool(note))

        self._quality_cb.clear()
        self._quality_cb.addItem("Best Available", None)
        heights = set()
        if info is not None:
            for q in info.qualities:
                size = f"  (~{human_size(q.filesize)})" if q.filesize else ""
                self._quality_cb.addItem(f"{q.label}{size}", q.height)
                heights.add(q.height)
        if isinstance(self._cur_height, int) and self._cur_height not in heights:
            self._quality_cb.addItem(f"Up to {self._cur_height}p (current)", self._cur_height)
        idx = self._quality_cb.findData(self._cur_height if isinstance(self._cur_height, int) else None)
        self._quality_cb.setCurrentIndex(max(0, idx))

        self._format_cb.clear()
        self._format_cb.addItem("Auto (use Quality)", None)
        selectors = set()
        if info is not None:
            for fmt in info.formats:
                size = f"  (~{human_size(fmt.filesize)})" if fmt.filesize else ""
                self._format_cb.addItem(f"{fmt.label}{size}  [{fmt.format_id}]", fmt.selector)
                selectors.add(fmt.selector)
        if isinstance(self._cur_manual_format, str) and self._cur_manual_format not in selectors:
            self._format_cb.addItem(f"Current exact format [{self._cur_manual_format}]", self._cur_manual_format)
        fidx = self._format_cb.findData(self._cur_manual_format if isinstance(self._cur_manual_format, str) else None)
        self._format_cb.setCurrentIndex(max(0, fidx))

        self._tracks = list(info.subtitles) if info is not None else []
        self._list.clear()
        if self._tracks:
            self._status_lbl.hide()
            self._fill_tracks()
            self._filter.show()
            self._list.show()
            self._list_row.show()
            self._update_count()
        else:
            self._status_lbl.setText(
                "No subtitles are available for this video." if info is not None else "Subtitle list unavailable."
            )
            self._status_lbl.show()
            self._filter.hide()
            self._list.hide()
            self._list_row.hide()

    def _sync_audio(self, audio_only: bool) -> None:
        self._audio_fmt_cb.setEnabled(audio_only)
        self._quality_cb.setEnabled(not audio_only)
        self._format_cb.setEnabled(not audio_only)

    def _fill_tracks(self) -> None:
        chosen = set(self._wanted)
        self._list.blockSignals(True)
        for track in self._tracks:
            item = QListWidgetItem(track.label)
            item.setData(Qt.ItemDataRole.UserRole, track.lang)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if track.lang in chosen else Qt.CheckState.Unchecked)
            # An explicit height: sizes worked out before the list is styled and shown came out too small,
            # which made the rows overlap until one of them was ticked.
            item.setSizeHint(QSize(0, self.ROW_HEIGHT))
            self._list.addItem(item)
        self._list.blockSignals(False)

    def showEvent(self, event) -> None:  # type: ignore[override]  # noqa: N802
        super().showEvent(event)
        self._list.doItemsLayout()

    def _apply_filter(self, text: str) -> None:
        needle = text.strip().casefold()
        for i in range(self._list.count()):
            item = self._list.item(i)
            item.setHidden(bool(needle) and needle not in item.text().casefold())

    def _clear_selection(self) -> None:
        for i in range(self._list.count()):
            self._list.item(i).setCheckState(Qt.CheckState.Unchecked)

    def _checked_langs(self) -> list[str]:
        return [
            str(self._list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self._list.count())
            if self._list.item(i).checkState() == Qt.CheckState.Checked
        ]

    def _update_count(self) -> None:
        n = len(self._checked_langs())
        self._count_lbl.setText(f"{n} selected" if n else "No subtitles selected")

    def values(self) -> dict:
        """Options to store on the job. Subtitle keys are left out when no track list was shown."""
        audio_only = self._audio_chk.isChecked()
        out: dict = {
            "audio_only": audio_only,
            "audio_format": self._audio_fmt_cb.currentText().lower(),
        }
        if self._loaded:
            out["max_height"] = None if audio_only else self._quality_cb.currentData()
            out["manual_format"] = None if audio_only else self._format_cb.currentData()
        else:
            # Still looking up: the quality list is only a placeholder, so keep the job's own value.
            out["max_height"] = None if audio_only else self._cur_height
            out["manual_format"] = None if audio_only else self._cur_manual_format
        if self._tracks:
            picked = self._checked_langs()
            offered = {t.lang for t in self._tracks}
            # A playlist only shows the first video's tracks; languages asked for earlier that
            # aren't listed there may still exist on the other videos, so they are kept.
            kept = [x for x in self._wanted if x not in offered] if self._playlist else []
            langs = picked + [x for x in kept if x not in picked]
            auto_langs = {t.lang for t in self._tracks if t.auto}
            out["subtitles"] = bool(langs)
            out["sub_langs"] = ",".join(langs)
            out["auto_subtitles"] = any(x in auto_langs for x in picked) or (bool(kept) and self._orig_auto)
        return out


class _DialogWheelGuard(QObject):
    """Stops an unfocused combo box in the settings pages from eating the mouse wheel.

    A wheel turn over one of these must scroll the page instead of silently
    changing the value under the cursor. The enclosing QScrollArea is found
    by walking up the parents, so one guard covers every settings tab.
    """

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            parent = obj.parent()
            while parent is not None and not isinstance(parent, QScrollArea):
                parent = parent.parent()
            if parent is not None:
                bar = parent.verticalScrollBar()
                bar.setValue(bar.value() - event.angleDelta().y() // 2)
            return True
        return False


def _int_combo(values: list[int], current: int, label_for=None) -> AutoCloseComboBox:
    """A drop-down list of fixed integer choices (no spin box, no wheel accidents).

    `label_for` maps a value to its display text; values without a custom
    label just show the number. A current value outside the list is kept as
    a "Custom (...)" entry so saved settings are never lost.
    """
    cb = AutoCloseComboBox()
    for v in values:
        text = label_for(v) if label_for else str(v)
        cb.addItem(text, v)
    idx = cb.findData(current)
    if idx < 0:
        cb.addItem(f"Custom ({current})", current)
        idx = cb.count() - 1
    cb.setCurrentIndex(idx)
    return cb


class SettingsDialog(QDialog):
    """Dedicated Settings dialog for appearance, defaults, and yt-dlp / ffmpeg tools."""

    update_requested = Signal()
    recheck_requested = Signal()
    install_ffmpeg_requested = Signal()
    install_deno_requested = Signal()
    help_requested = Signal(int)

    def __init__(self, parent: QWidget, current_settings: dict, on_live_preview) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings — YT Downloader")
        self.setWindowFlags(
            self.windowFlags()
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowMinimizeButtonHint
        )
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            w = max(780, int(avail.width() * 0.68))
            h = max(700, int(avail.height() * 0.86))
            self.resize(w, h)
        else:
            self.resize(860, 780)
        self.setMinimumSize(680, 560)
        self._on_live_preview = on_live_preview

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)

        # One tab per topic, so nothing needs long scrolling to be found.
        tabs = QTabWidget()
        self._tabs = tabs

        def _page(title: str) -> QFormLayout:
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            card = QFrame()
            card.setObjectName("Card")
            page_form = QFormLayout(card)
            page_form.setContentsMargins(16, 14, 16, 14)
            page_form.setSpacing(11)
            # Long labels move above their field in a narrow dialog instead of crushing it.
            page_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            scroll.setWidget(card)
            tabs.addTab(scroll, title)
            return page_form

        def _make_hint_lbl(key: str) -> QLabel:
            lbl = QLabel()
            lbl.setObjectName("Dim")
            lbl.setWordWrap(True)
            lbl.setProperty("hint_key", key)
            return lbl

        self._hint_labels: list[QLabel] = []

        self._presets = presets.load_presets()
        form = _page("Presets")
        self._build_presets_rows(form, _make_hint_lbl("hint_presets"))

        form = _page("General")

        # Theme selector
        self._theme_cb = AutoCloseComboBox()
        for key, label in THEMES:
            self._theme_cb.addItem(label, key)
        cur_theme = str(current_settings.get("theme", "dark"))
        idx = self._theme_cb.findData(cur_theme)
        self._theme_cb.setCurrentIndex(idx if idx >= 0 else 0)
        self._theme_cb.currentIndexChanged.connect(self._emit_preview)
        form.addRow("Theme:", self._theme_cb)

        # Font scale (-2 .. +6) as a fixed list so scrolling can't change it
        self._scale_cb = _int_combo(
            list(range(-2, 7)),
            int(current_settings.get("font_scale", 0)),
            lambda v: {0: "0 (default)", -2: "-2 (smallest)", 6: "+6 (largest)"}.get(v, f"+{v}" if v > 0 else str(v)),
        )
        self._scale_cb.currentIndexChanged.connect(self._emit_preview)
        form.addRow("Font Scale:", self._scale_cb)

        # Default folder
        dir_box = QHBoxLayout()
        self._dir_edit = QLineEdit(str(current_settings.get("output_dir", DEFAULT_OUTPUT_DIR)))
        dir_box.addWidget(self._dir_edit, 1)
        browse_btn = QPushButton("Browse...")
        browse_btn.setObjectName("SmallBtn")
        browse_btn.clicked.connect(self._pick_dir)
        dir_box.addWidget(browse_btn)
        form.addRow("Default Folder:", dir_box)

        # Parallel workers
        self._workers_cb = _int_combo(
            list(range(1, 9)), max(1, min(8, int(current_settings.get("workers", 3))))
        )
        form.addRow("Parallel Workers:", self._workers_cb)

        self._fetch_workers_cb = _int_combo(
            list(range(1, 7)), max(1, min(6, int(current_settings.get("fetch_workers", 2))))
        )
        self._fetch_workers_cb.setToolTip("How many Fetch Info lookups may run at the same time")
        form.addRow("Info Lookups:", self._fetch_workers_cb)

        # Default audio format
        self._audio_fmt_cb = AutoCloseComboBox()
        self._audio_fmt_cb.addItems(["mp3", "m4a", "opus"])
        fmt = str(current_settings.get("audio_format", "mp3")).lower()
        if fmt in ("mp3", "m4a", "opus"):
            self._audio_fmt_cb.setCurrentText(fmt)
        form.addRow("Audio Format:", self._audio_fmt_cb)

        # Subtitle defaults (separate EN & FA + auto-captions + optional extra languages)
        self._extra_sub_langs_edit = QLineEdit(str(current_settings.get("extra_sub_langs", "")))
        self._extra_sub_langs_edit.setPlaceholderText("Optional extra langs (e.g. de,fr,ar)")
        form.addRow("Extra Subtitle Langs:", self._extra_sub_langs_edit)

        # Default checkboxes
        self._thumb_chk = QCheckBox("Save Thumbnail (.jpg)")
        self._thumb_chk.setChecked(bool(current_settings.get("save_thumbnail", True)))
        form.addRow("", self._thumb_chk)

        self._embed_chk = QCheckBox("Embed Thumbnail into File")
        self._embed_chk.setChecked(bool(current_settings.get("embed_thumbnail", False)))
        form.addRow("", self._embed_chk)

        self._sub_en_chk = QCheckBox("Download English Subtitles (EN) by Default")
        self._sub_en_chk.setChecked(bool(current_settings.get("subtitles_en", False)))
        form.addRow("", self._sub_en_chk)

        self._sub_fa_chk = QCheckBox("Download Persian Subtitles (FA) by Default")
        self._sub_fa_chk.setChecked(bool(current_settings.get("subtitles_fa", False)))
        form.addRow("", self._sub_fa_chk)

        self._auto_subs_chk = QCheckBox("Include Auto-Generated Subtitles (uncheck if hitting HTTP 429)")
        self._auto_subs_chk.setChecked(bool(current_settings.get("auto_subtitles", True)))
        form.addRow("", self._auto_subs_chk)

        self._clipboard_chk = QCheckBox("Fill the URL box from the clipboard when the window is focused")
        self._clipboard_chk.setChecked(bool(current_settings.get("clipboard_autofill", False)))
        self._clipboard_chk.setToolTip("Only a web link is used, and only when the URL box is empty.")
        form.addRow("Clipboard:", self._clipboard_chk)

        form = _page("Network")

        # Network resilience options (Recommended defaults)
        self._continuedl_chk = QCheckBox("Resume Partial Downloads (Recommended)")
        self._continuedl_chk.setChecked(bool(current_settings.get("continuedl", True)))
        form.addRow("Network:", self._continuedl_chk)

        self._retries_cb = _int_combo(
            [0, 1, 2, 5, 10, 15, 20, 25],
            max(0, min(25, int(current_settings.get("retries", 10)))),
            lambda v: "10 (recommended)" if v == 10 else str(v),
        )
        form.addRow("Download Retries (Rec: 10):", self._retries_cb)

        self._frag_retries_cb = _int_combo(
            [0, 1, 2, 5, 10, 15, 20, 25],
            max(0, min(25, int(current_settings.get("fragment_retries", 10)))),
            lambda v: "10 (recommended)" if v == 10 else str(v),
        )
        form.addRow("Fragment Retries (Rec: 10):", self._frag_retries_cb)

        # Proxy (HTTP / SOCKS5)
        self._proxy_edit = QLineEdit(str(current_settings.get("proxy", "")))
        self._proxy_edit.setPlaceholderText("Optional: socks5://127.0.0.1:10808 or http://127.0.0.1:10809")
        form.addRow("Proxy (HTTP/SOCKS5):", self._proxy_edit)
        h_net = _make_hint_lbl("hint_network")
        h_px = _make_hint_lbl("hint_proxy")
        self._hint_labels.extend([h_net, h_px])
        form.addRow("", h_px)
        form.addRow("", h_net)

        # Speed Limit (KB/s) as a fixed list of common limits
        self._ratelimit_cb = _int_combo(
            [0, 256, 512, 1024, 2048, 5120, 10240, 20480, 51200, 102400],
            max(0, int(current_settings.get("ratelimit_kbps", 0))),
            lambda v: "Unlimited" if v == 0 else f"{v} KB/s",
        )
        form.addRow("Speed Limit:", self._ratelimit_cb)

        # Optional aria2c downloader (multi-connection)
        self._aria_chk = QCheckBox("Use aria2c for downloads")
        self._aria_chk.setChecked(bool(current_settings.get("use_aria2c", False)))
        self._aria_cb = _int_combo(
            [1, 2, 4, 6, 8, 10, 12, 16],
            max(1, min(16, int(current_settings.get("aria2c_connections", 6)))),
            lambda v: f"{v} connections",
        )
        aria_row = QHBoxLayout()
        aria_row.addWidget(self._aria_chk)
        aria_row.addWidget(self._aria_cb)
        aria_row.addStretch(1)
        form.addRow("aria2c:", aria_row)
        self._aria_note = QLabel("")
        self._aria_note.setObjectName("Dim")
        self._aria_note.setWordWrap(True)
        form.addRow("", self._aria_note)
        self._aria_chk.toggled.connect(self._sync_aria)
        self._sync_aria()

        self._no_mtime_chk = QCheckBox("Keep the download date (don't set the file date to the video's upload date)")
        self._no_mtime_chk.setChecked(bool(current_settings.get("no_mtime", False)))
        self._no_mtime_chk.setToolTip("Passes --no-mtime to yt-dlp.")
        form.addRow("File Date:", self._no_mtime_chk)

        form = _page("Cookies && Filters")

        # Cookies (Browser or cookies.txt)
        self._cookies_browser_cb = AutoCloseComboBox()
        for label_txt, val in [
            ("None", "none"),
            ("Chrome", "chrome"),
            ("Firefox", "firefox"),
            ("Edge", "edge"),
            ("Brave", "brave"),
            ("Opera", "opera"),
            ("Chromium", "chromium"),
        ]:
            self._cookies_browser_cb.addItem(label_txt, val)
        cur_cb = str(current_settings.get("cookies_from_browser", "none")).lower()
        for idx in range(self._cookies_browser_cb.count()):
            if self._cookies_browser_cb.itemData(idx) == cur_cb:
                self._cookies_browser_cb.setCurrentIndex(idx)
                break
        form.addRow("Cookies (Browser):", self._cookies_browser_cb)

        cookies_file_row = QHBoxLayout()
        self._cookies_file_edit = QLineEdit(str(current_settings.get("cookies_file", "")))
        self._cookies_file_edit.setPlaceholderText("Optional path to cookies.txt (overrides browser)")
        cookies_file_row.addWidget(self._cookies_file_edit, 1)
        cf_browse = QPushButton("Browse...")
        cf_browse.setObjectName("SmallBtn")
        cf_browse.clicked.connect(self._pick_cookies_file)
        cookies_file_row.addWidget(cf_browse)
        form.addRow("Cookies File:", cookies_file_row)
        h_ck = _make_hint_lbl("hint_cookies")
        self._hint_labels.append(h_ck)
        form.addRow("", h_ck)

        # Download Archive (Skip duplicates)
        arch_row = QHBoxLayout()
        self._archive_chk = QCheckBox("Skip Already Downloaded (Archive)")
        self._archive_chk.setChecked(bool(current_settings.get("use_archive", False)))
        arch_row.addWidget(self._archive_chk, 1)
        self._archive_clear_pending = False  # applied only when the dialog is saved
        self._archive_path = str(
            current_settings.get("archive_file", SETTINGS_FILE.parent / "download_archive.txt")
        )
        clear_arch_btn = QPushButton("Clear Archive")
        clear_arch_btn.setObjectName("SmallBtn")
        clear_arch_btn.clicked.connect(self._clear_archive_file)
        arch_row.addWidget(clear_arch_btn)
        form.addRow("Duplicates:", arch_row)
        h_ar = _make_hint_lbl("hint_archive")
        self._hint_labels.append(h_ar)
        form.addRow("", h_ar)

        # SponsorBlock
        self._sponsorblock_chk = QCheckBox("SponsorBlock: Auto-remove Sponsor / Intro / Outro")
        self._sponsorblock_chk.setChecked(bool(current_settings.get("sponsorblock_remove", False)))
        form.addRow("SponsorBlock:", self._sponsorblock_chk)

        self._sb_action_cb = AutoCloseComboBox()
        self._sb_action_cb.addItem("Remove the segments from the video", "remove")
        self._sb_action_cb.addItem("Only mark them as chapters", "mark")
        idx = self._sb_action_cb.findData(str(current_settings.get("sponsorblock_action", "remove")))
        self._sb_action_cb.setCurrentIndex(max(0, idx))
        form.addRow("SponsorBlock Action:", self._sb_action_cb)

        sb_labels = {
            "sponsor": "Sponsor", "selfpromo": "Self-promotion", "interaction": "Interaction reminder",
            "intro": "Intro", "outro": "Outro / credits", "preview": "Preview / recap",
            "filler": "Filler", "music_offtopic": "Non-music part",
        }
        chosen = set(
            normalize_sponsorblock_categories(current_settings.get("sponsorblock_categories", "")).split(",")
        )
        sb_cats_row = FlowLayout(hspacing=16, vspacing=6)
        self._sb_cat_chks: dict[str, QCheckBox] = {}
        for cat in SPONSORBLOCK_CATEGORIES:
            chk = QCheckBox(sb_labels[cat])
            chk.setChecked(cat in chosen)
            self._sb_cat_chks[cat] = chk
            sb_cats_row.addWidget(chk)
        form.addRow("SponsorBlock Segments:", sb_cats_row)

        form = _page("Naming")

        # Custom Filename & Naming Preset
        self._naming_cb = AutoCloseComboBox()
        self._naming_cb.addItem("Default (Title / 01 - Title)", "default")
        self._naming_cb.addItem("Channel - Title", "channel_title")
        self._naming_cb.addItem("Date - Title", "date_title")
        self._naming_cb.addItem("Custom Template", "custom")
        cur_preset = str(current_settings.get("naming_preset", "default")).lower()
        for idx in range(self._naming_cb.count()):
            if self._naming_cb.itemData(idx) == cur_preset:
                self._naming_cb.setCurrentIndex(idx)
                break
        self._naming_cb.currentIndexChanged.connect(self._update_naming_preview)
        form.addRow("File Naming:", self._naming_cb)

        self._pad_cb = AutoCloseComboBox()
        self._pad_cb.addItem("Two digits (01, 02, ...)", "2")
        self._pad_cb.addItem("Match the playlist size (001 for 100+ videos)", "auto")
        self._pad_cb.addItem("No zeros (1, 2, ...)", "off")
        idx = self._pad_cb.findData(str(current_settings.get("playlist_index_pad", "2")))
        self._pad_cb.setCurrentIndex(max(0, idx))
        self._pad_cb.currentIndexChanged.connect(self._update_naming_preview)
        form.addRow("Playlist Numbers:", self._pad_cb)

        self._subfolder_chk = QCheckBox("Put playlist videos in a folder named after the playlist")
        self._subfolder_chk.setChecked(bool(current_settings.get("playlist_subfolder", True)))
        self._subfolder_chk.toggled.connect(self._update_naming_preview)
        form.addRow("Playlist Folder:", self._subfolder_chk)

        affix_row = QHBoxLayout()
        affix_row.setSpacing(8)
        self._prefix_edit = QLineEdit(str(current_settings.get("filename_prefix", "")))
        self._prefix_edit.setPlaceholderText("Prefix (e.g. [HD] )")
        self._prefix_edit.textChanged.connect(self._update_naming_preview)
        affix_row.addWidget(self._prefix_edit, 1)

        self._suffix_edit = QLineEdit(str(current_settings.get("filename_suffix", "")))
        self._suffix_edit.setPlaceholderText("Suffix (e.g.  - @Channel)")
        self._suffix_edit.textChanged.connect(self._update_naming_preview)
        affix_row.addWidget(self._suffix_edit, 1)
        form.addRow("Prefix / Suffix:", affix_row)

        custom_tmpl_col = QVBoxLayout()
        custom_tmpl_col.setSpacing(6)
        self._custom_tmpl_edit = QLineEdit(str(current_settings.get("custom_template", "")))
        self._custom_tmpl_edit.setPlaceholderText("e.g. %(uploader)s - %(title)s [%(resolution)s]")
        self._custom_tmpl_edit.textChanged.connect(self._update_naming_preview)
        custom_tmpl_col.addWidget(self._custom_tmpl_edit)

        tokens_row = FlowLayout(hspacing=6, vspacing=6)
        self._tmpl_token_btns: list[QPushButton] = []
        self._tmpl_tokens: list[tuple[QPushButton, str]] = []
        token_defs = [
            ("+ Title", "%(title)s"),
            ("+ Channel", "%(uploader)s"),
            ("+ Date", "%(upload_date)s"),
            ("+ Resolution", "%(resolution)s"),
            ("+ Playlist #", "%(playlist_index)02d"),
            ("+ ID", "%(id)s"),
            (" - ", " - "),
        ]
        for btn_lbl, token_val in token_defs:
            t_btn = QPushButton(btn_lbl)
            t_btn.setObjectName("SmallBtn")
            t_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._tmpl_tokens.append((t_btn, token_val))
            t_btn.clicked.connect(lambda _=False, tok=token_val: self._insert_template_token(tok))
            tokens_row.addWidget(t_btn)
            self._tmpl_token_btns.append(t_btn)

        clr_tok_btn = QPushButton("Clear")
        clr_tok_btn.setObjectName("SmallBtn")
        clr_tok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clr_tok_btn.clicked.connect(lambda: self._custom_tmpl_edit.clear())
        tokens_row.addWidget(clr_tok_btn)
        self._tmpl_token_btns.append(clr_tok_btn)
        custom_tmpl_col.addLayout(tokens_row)

        form.addRow("Custom Template:", custom_tmpl_col)

        self._naming_preview_lbl = QLabel("")
        self._naming_preview_lbl.setObjectName("Dim")
        self._naming_preview_lbl.setWordWrap(True)
        form.addRow("Preview:", self._naming_preview_lbl)
        h_nam = _make_hint_lbl("hint_naming")
        self._hint_labels.append(h_nam)
        form.addRow("", h_nam)
        self._update_naming_preview()

        form = _page("Tools")

        # Tools row: Update yt-dlp & Check ffmpeg
        tools_box = FlowLayout(hspacing=8, vspacing=6)
        upd_btn = QPushButton("Update yt-dlp")
        upd_btn.setObjectName("SmallBtn")
        upd_btn.clicked.connect(self.update_requested.emit)
        tools_box.addWidget(upd_btn)
        if getattr(sys, "frozen", False):
            upd_btn.hide()  # pip self-update is unavailable in a frozen build

        chk_btn = QPushButton("Check Dependencies")
        chk_btn.setObjectName("SmallBtn")
        chk_btn.clicked.connect(self.recheck_requested.emit)
        tools_box.addWidget(chk_btn)

        self._install_ff_btn = QPushButton("Install ffmpeg")
        self._install_btn_en = "Install ffmpeg"
        self._install_ff_btn.setObjectName("SmallBtn")
        self._install_ff_btn.clicked.connect(self.install_ffmpeg_requested.emit)
        tools_box.addWidget(self._install_ff_btn)

        self._install_deno_btn = QPushButton("Install Deno")
        self._install_deno_btn.setObjectName("SmallBtn")
        self._install_deno_btn.clicked.connect(self.install_deno_requested.emit)
        tools_box.addWidget(self._install_deno_btn)

        view_log_btn = QPushButton("View Log")
        view_log_btn.setObjectName("SmallBtn")
        view_log_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._view_log_btn = view_log_btn
        view_log_btn.clicked.connect(self._open_log_viewer)
        tools_box.addWidget(view_log_btn)

        self._guide_btn = QPushButton()
        self._guide_btn.setObjectName("SmallBtn")
        self._guide_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._guide_btn.clicked.connect(lambda: self.help_requested.emit(1))
        tools_box.addWidget(self._guide_btn)

        form.addRow("Tools:", tools_box)

        ffmpeg_row = QHBoxLayout()
        self._ffmpeg_path_edit = QLineEdit(str(current_settings.get("ffmpeg_path", "")))
        self._ffmpeg_path_edit.setPlaceholderText("Optional: path to ffmpeg (or its folder). Blank = automatic")
        ffmpeg_row.addWidget(self._ffmpeg_path_edit, 1)
        ff_browse = QPushButton("Browse...")
        ff_browse.setObjectName("SmallBtn")
        ff_browse.setCursor(Qt.CursorShape.PointingHandCursor)
        ff_browse.clicked.connect(self._pick_ffmpeg_path)
        ffmpeg_row.addWidget(ff_browse)
        form.addRow("ffmpeg Path:", ffmpeg_row)
        h_ff = _make_hint_lbl("hint_ffmpeg_path")
        self._hint_labels.append(h_ff)
        form.addRow("", h_ff)

        # Live tool status & progress inside Settings dialog
        tool_status_col = QVBoxLayout()
        tool_status_col.setSpacing(6)
        self._tool_status_lbl = QLabel("")
        self._tool_status_lbl.setObjectName("Dim")
        self._tool_status_lbl.setWordWrap(True)
        self._tool_status_lbl.hide()
        tool_status_col.addWidget(self._tool_status_lbl)

        self._tool_progress = QProgressBar()
        self._tool_progress.setRange(0, 100)
        self._tool_progress.setValue(0)
        self._tool_progress.setTextVisible(True)
        self._tool_progress.setFixedHeight(16)
        self._tool_progress.hide()
        tool_status_col.addWidget(self._tool_progress)
        form.addRow("", tool_status_col)

        root.addWidget(tabs, 1)

        # Bottom buttons
        btn_row = QHBoxLayout()
        reset_btn = QPushButton("Reset to Defaults")
        reset_btn.setObjectName("DangerSmall")
        reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._reset_btn = reset_btn
        reset_btn.clicked.connect(self._reset_to_defaults)
        btn_row.addWidget(reset_btn)

        btn_row.addStretch()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)

        save_btn = QPushButton("Save Settings")
        save_btn.setObjectName("Primary")
        save_btn.clicked.connect(self.accept)
        btn_row.addWidget(save_btn)
        root.addLayout(btn_row)

        # Wheel over an unfocused drop-down must scroll the page, never
        # change the value under the cursor.
        self._wheel_guard = _DialogWheelGuard(self)
        for w in self.findChildren(AutoCloseComboBox):
            w.installEventFilter(self._wheel_guard)

        self._connect_preset_tracking(tabs)
        self._apply_static_texts()

    # ----- presets -----
    def _build_presets_rows(self, form: QFormLayout, hint: QLabel) -> None:
        self._hint_labels.append(hint)
        self._preset_cb = AutoCloseComboBox()
        self._preset_cb.setMinimumWidth(220)
        self._preset_cb.currentIndexChanged.connect(self._update_preset_buttons)
        buttons = FlowLayout(hspacing=8, vspacing=6)
        self._preset_btns: dict[str, QPushButton] = {}
        for key, text, tip, slot in (
            ("load", "Load", "Put the selected preset's values here (then Save Settings)", self._preset_load),
            ("save", "Update", "Overwrite the selected preset with the values shown here", self._preset_overwrite),
            ("new", "New...", "Create a new preset from the values shown here", self._preset_new),
            ("rename", "Rename...", "Rename the selected preset", self._preset_rename),
            ("delete", "Delete", "Delete the selected preset", self._preset_delete),
        ):
            btn = QPushButton(text)
            btn.setObjectName("SmallBtn")
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(slot)
            buttons.addWidget(btn)
            self._preset_btns[key] = btn
        row = QVBoxLayout()
        row.setSpacing(6)
        row.addWidget(self._preset_cb)
        row.addLayout(buttons)
        form.addRow("Preset:", row)
        self._preset_state_lbl = QLabel("")
        self._preset_state_lbl.setObjectName("Dim")
        self._preset_state_lbl.setWordWrap(True)
        form.addRow("", self._preset_state_lbl)
        form.addRow("", hint)
        self._refill_presets()

    def _connect_preset_tracking(self, container: QWidget) -> None:
        """Re-evaluate 'does the dialog match a preset' whenever any setting widget changes."""
        self._preset_timer = QTimer(self)
        self._preset_timer.setSingleShot(True)
        self._preset_timer.setInterval(0)
        self._preset_timer.timeout.connect(self._update_preset_state)
        schedule = self._preset_timer.start
        for w in container.findChildren(QCheckBox):
            w.toggled.connect(lambda *_: schedule())
        for w in container.findChildren(QSpinBox):
            w.valueChanged.connect(lambda *_: schedule())
        for w in container.findChildren(QLineEdit):
            w.textChanged.connect(lambda *_: schedule())
        for w in container.findChildren(AutoCloseComboBox):
            if w is not self._preset_cb:
                w.currentIndexChanged.connect(lambda *_: schedule())
        self._update_preset_state()

    def _current_preset_values(self) -> dict:
        return presets.snapshot(self.values())

    def _selected_preset(self) -> str | None:
        name = self._preset_cb.currentData()
        return str(name) if name else None

    def _refill_presets(self, select: str | None = None) -> None:
        keep = select if select is not None else self._selected_preset()
        self._preset_cb.blockSignals(True)
        self._preset_cb.clear()
        for name in self._presets.names():
            self._preset_cb.addItem(name, name)
        idx = self._preset_cb.findData(keep) if keep else -1
        if idx >= 0:
            self._preset_cb.setCurrentIndex(idx)
        self._preset_cb.blockSignals(False)
        self._update_preset_buttons()
        if hasattr(self, "_preset_timer"):
            self._update_preset_state()

    def _update_preset_buttons(self) -> None:
        has = self._selected_preset() is not None
        for key in ("load", "save", "rename", "delete"):
            self._preset_btns[key].setEnabled(has)

    def _update_preset_state(self) -> None:
        match = self._presets.find_match(self._current_preset_values())
        if match is not None:
            text = f"These settings match the preset “{match}”."
        elif not len(self._presets):
            text = "No presets yet. Set things up below, then click New... to save them."
        else:
            text = "These settings don't match any preset."
        self._preset_state_lbl.setText(text)

    def _persist_presets(self) -> None:
        if not presets.save_presets(self._presets):
            QMessageBox.warning(self, "Presets", "The presets could not be saved to disk (see the log).")

    def _preset_load(self) -> None:
        name = self._selected_preset()
        if name is None:
            return
        data = self._presets.get(name)
        for key, (_get, setter) in self._bindings().items():
            if key in data:
                setter(data[key])
        self._update_preset_state()
        self.set_tool_status(f"Preset “{name}” loaded. Click 'Save Settings' to apply.")

    def _preset_overwrite(self) -> None:
        name = self._selected_preset()
        if name is None:
            return
        ans = QMessageBox.question(
            self,
            "Update preset",
            f"Overwrite the preset “{name}” with the settings currently shown?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self._presets.overwrite(name, self._current_preset_values())
        except presets.PresetError as exc:
            QMessageBox.warning(self, "Presets", str(exc))
            return
        self._persist_presets()
        self._update_preset_state()

    def _preset_new(self) -> None:
        text, ok = QInputDialog.getText(self, "New preset", "Name for the new preset:")
        if not ok:
            return
        try:
            name = self._presets.create(text, self._current_preset_values())
        except presets.PresetError as exc:
            QMessageBox.warning(self, "Presets", str(exc))
            return
        self._persist_presets()
        self._refill_presets(select=name)

    def _preset_rename(self) -> None:
        old = self._selected_preset()
        if old is None:
            return
        text, ok = QInputDialog.getText(self, "Rename preset", "New name for the preset:", text=old)
        if not ok:
            return
        try:
            name = self._presets.rename(old, text)
        except presets.PresetError as exc:
            QMessageBox.warning(self, "Presets", str(exc))
            return
        self._persist_presets()
        self._refill_presets(select=name)

    def _preset_delete(self) -> None:
        name = self._selected_preset()
        if name is None:
            return
        ans = QMessageBox.question(
            self,
            "Delete preset",
            f"Delete the preset “{name}”?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return
        try:
            self._presets.delete(name)
        except presets.PresetError as exc:
            QMessageBox.warning(self, "Presets", str(exc))
            return
        self._persist_presets()
        self._refill_presets()

    def _apply_static_texts(self) -> None:
        """Set the texts and tooltips that are assigned from code (also re-run after a reset)."""
        self.setWindowTitle("Settings — YT Downloader")
        self._install_ff_btn.setText(self._install_btn_en)
        self._view_log_btn.setToolTip("Inspect app.log (yt-dlp, ffmpeg, and download queue messages)")
        self._reset_btn.setToolTip("Restore all settings to factory defaults")
        for btn, token in self._tmpl_tokens:
            btn.setToolTip(f"Insert {token}")
        self._update_naming_preview()
        self._apply_hints()

    def _open_log_viewer(self) -> None:
        dlg = LogViewerDialog(self)
        dlg.exec()

    def _sync_aria(self) -> None:
        """Enable the connection count only when aria2c is on, and say when aria2c can't be found."""
        self._aria_cb.setEnabled(self._aria_chk.isChecked())
        missing = ytcore.aria2c_path() is None
        self._aria_note.setVisible(missing and self._aria_chk.isChecked())
        self._aria_note.setText(
            "aria2c was not found on PATH, so the built-in downloader is used until you install it."
            if missing
            else ""
        )

    def _emit_preview(self) -> None:
        self._on_live_preview(str(self._theme_cb.currentData()), int(self._scale_cb.currentData()))

    def _apply_hints(self) -> None:
        for lbl in self._hint_labels:
            key = str(lbl.property("hint_key") or "")
            if key:
                lbl.setText(help_content.get_hint(key))
        self._guide_btn.setText(help_content.get_hint("open_guide_btn"))

    def _insert_template_token(self, token: str) -> None:
        # Auto-switch preset to Custom Template if user clicks a token chip
        for idx in range(self._naming_cb.count()):
            if self._naming_cb.itemData(idx) == "custom":
                if self._naming_cb.currentIndex() != idx:
                    self._naming_cb.setCurrentIndex(idx)
                break
        self._custom_tmpl_edit.insert(token)
        self._custom_tmpl_edit.setFocus()

    def _reset_to_defaults(self) -> None:
        ans = QMessageBox.question(
            self,
            "Reset to Defaults",
            "Restore all settings (theme, font size, network, proxy, cookies, "
                "and file naming) to their default values?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans != QMessageBox.StandardButton.Yes:
            return

        defaults = default_settings()
        for key, (_get, setter) in self._bindings().items():
            setter(defaults[key])
        self._apply_static_texts()
        self._emit_preview()
        self.set_tool_status("Settings restored to defaults. Click 'Save Settings' to apply.")

    def _update_naming_preview(self) -> None:
        preset = str(self._naming_cb.currentData() or "default")
        self._custom_tmpl_edit.setEnabled(preset == "custom")
        single_ex = ytcore.preview_filename(
            naming_preset=preset,
            filename_prefix=self._prefix_edit.text(),
            filename_suffix=self._suffix_edit.text(),
            custom_template=self._custom_tmpl_edit.text(),
            playlist=False,
        )
        pl_ex = ytcore.preview_filename(
            naming_preset=preset,
            filename_prefix=self._prefix_edit.text(),
            filename_suffix=self._suffix_edit.text(),
            custom_template=self._custom_tmpl_edit.text(),
            playlist=True,
            playlist_index_pad=str(self._pad_cb.currentData() or "2"),
            playlist_subfolder=self._subfolder_chk.isChecked(),
        )
        self._naming_preview_lbl.setText(
            f"Single: {single_ex}\nPlaylist: {pl_ex}"
        )

    def _pick_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(
            self, "Select Default Folder", self._dir_edit.text().strip() or str(Path.home())
        )
        if chosen:
            self._dir_edit.setText(chosen)

    def _pick_ffmpeg_path(self) -> None:
        filters = "Executables (*.exe);;All Files (*)" if sys.platform.startswith("win") else "All Files (*)"
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select the ffmpeg executable",
            self._ffmpeg_path_edit.text().strip() or str(Path.home()),
            filters,
        )
        if path:
            self._ffmpeg_path_edit.setText(path)

    def _pick_cookies_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select cookies.txt", str(Path.home()), "Text Files (*.txt);;All Files (*)"
        )
        if path:
            self._cookies_file_edit.setText(path)

    def _clear_archive_file(self) -> None:
        """Mark the archive for deletion; the file is removed only on 'Save Settings' (Cancel keeps it)."""
        p = Path(self._archive_path)
        if self._archive_clear_pending:
            self.set_tool_status("Archive will be cleared when you click 'Save Settings'.")
            return
        if not p.exists():
            QMessageBox.information(self, "Download Archive", "Archive is already empty.")
            return
        ans = QMessageBox.question(
            self,
            "Clear Download Archive",
            f"Clear saved download history in:\n{p}\n\n"
            "Previously downloaded videos will be allowed again. This happens when you click 'Save Settings'.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._archive_clear_pending = True
            self.set_tool_status("Archive will be cleared when you click 'Save Settings'.")

    def set_tool_busy(self, busy: bool, btn_text: str = "Install ffmpeg") -> None:
        self._install_ff_btn.setEnabled(not busy)
        self._install_btn_en = btn_text
        self._install_ff_btn.setText(btn_text)

    def set_deno_busy(self, busy: bool) -> None:
        self._install_deno_btn.setEnabled(not busy)
        self._install_deno_btn.setText("Installing..." if busy else "Install Deno")

    def set_tool_status(self, text: str) -> None:
        self._tool_status_lbl.setText(text)
        self._tool_status_lbl.setVisible(bool(text))

    def set_tool_progress(self, visible: bool, pct: int | None = None) -> None:
        if not visible:
            self._tool_progress.hide()
            return
        self._tool_progress.show()
        if pct is None:
            self._tool_progress.setRange(0, 0)  # indeterminate pulsing
        else:
            self._tool_progress.setRange(0, 100)
            self._tool_progress.setValue(max(0, min(100, pct)))

    def _bindings(self) -> dict[str, tuple]:
        """key -> (getter, setter) for every setting backed by a widget in this dialog.

        `values()` and `_reset_to_defaults()` both run off this table, so a new setting only
        needs a default in settings.default_settings() plus one entry here.
        """

        def data_combo(cb, fallback):
            def setter(v):
                idx = cb.findData(v)
                if idx >= 0:
                    cb.setCurrentIndex(idx)

            return (lambda: str(cb.currentData() or fallback)), setter

        def check(cb):
            return (lambda: bool(cb.isChecked())), (lambda v: cb.setChecked(bool(v)))

        def data_int(cb, fallback):
            def setter(v):
                idx = cb.findData(int(v))
                if idx >= 0:
                    cb.setCurrentIndex(idx)

            return (lambda: int(cb.currentData() if cb.currentData() is not None else fallback)), setter

        def line(ed, strip=True):
            return (lambda: ed.text().strip() if strip else ed.text()), (lambda v: ed.setText(str(v)))

        return {
            "theme": data_combo(self._theme_cb, "dark"),
            "font_scale": data_int(self._scale_cb, 0),
            "output_dir": (
                lambda: self._dir_edit.text().strip() or DEFAULT_OUTPUT_DIR,
                lambda v: self._dir_edit.setText(str(v)),
            ),
            "workers": data_int(self._workers_cb, 3),
            "fetch_workers": data_int(self._fetch_workers_cb, 2),
            "audio_format": (
                lambda: self._audio_fmt_cb.currentText().lower(),
                lambda v: self._audio_fmt_cb.setCurrentText(str(v)),
            ),
            "extra_sub_langs": line(self._extra_sub_langs_edit),
            "save_thumbnail": check(self._thumb_chk),
            "embed_thumbnail": check(self._embed_chk),
            "subtitles_en": check(self._sub_en_chk),
            "subtitles_fa": check(self._sub_fa_chk),
            "auto_subtitles": check(self._auto_subs_chk),
            "continuedl": check(self._continuedl_chk),
            "retries": data_int(self._retries_cb, 10),
            "fragment_retries": data_int(self._frag_retries_cb, 10),
            "proxy": line(self._proxy_edit),
            "naming_preset": data_combo(self._naming_cb, "default"),
            "filename_prefix": line(self._prefix_edit, strip=False),
            "filename_suffix": line(self._suffix_edit, strip=False),
            "custom_template": line(self._custom_tmpl_edit),
            "cookies_from_browser": data_combo(self._cookies_browser_cb, "none"),
            "cookies_file": line(self._cookies_file_edit),
            "ffmpeg_path": line(self._ffmpeg_path_edit),
            "use_archive": check(self._archive_chk),
            "ratelimit_kbps": data_int(self._ratelimit_cb, 0),
            "use_aria2c": check(self._aria_chk),
            "aria2c_connections": data_int(self._aria_cb, 6),
            "sponsorblock_remove": check(self._sponsorblock_chk),
            "sponsorblock_action": data_combo(self._sb_action_cb, "remove"),
            "sponsorblock_categories": (self._get_sb_categories, self._set_sb_categories),
            "clipboard_autofill": check(self._clipboard_chk),
            "playlist_index_pad": data_combo(self._pad_cb, "2"),
            "playlist_subfolder": check(self._subfolder_chk),
            "no_mtime": check(self._no_mtime_chk),
        }

    def _get_sb_categories(self) -> str:
        return normalize_sponsorblock_categories(
            ",".join(cat for cat, chk in self._sb_cat_chks.items() if chk.isChecked())
        )

    def _set_sb_categories(self, value: object) -> None:
        chosen = set(normalize_sponsorblock_categories(value).split(","))
        for cat, chk in self._sb_cat_chks.items():
            chk.setChecked(cat in chosen)

    def values(self) -> dict:
        out = {key: get() for key, (get, _set) in self._bindings().items()}
        out["archive_file"] = self._archive_path  # no widget edits it; passed through unchanged
        out["clear_archive"] = self._archive_clear_pending
        return out
