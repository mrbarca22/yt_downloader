"""Reusable GUI widgets and formatting/OS helpers."""
from __future__ import annotations

import csv
import logging
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTime, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import ytcore
from dlqueue import Job, JobStatus, schedule_summary
from settings import DEFAULT_OUTPUT_DIR
from theme import TABLE_COLORS, normalize_theme, progress_fill, status_style
from ytcore import compress_indices_to_spec, parse_indices_spec

log = logging.getLogger("ytdl.gui")


def human_size(n: float | None) -> str:
    if not n:
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return "?"


def human_speed(bps: float | None) -> str:
    if not bps or bps <= 0:
        return ""
    return f"{human_size(bps)}/s"


def human_eta(sec: float | None) -> str:
    if sec is None or sec < 0:
        return ""
    s = int(sec)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    if h:
        return f"ETA {h}h {m:02d}m"
    if m:
        return f"ETA {m}m {s:02d}s"
    return f"ETA {s}s"


def human_duration(sec: int | None) -> str:
    if not sec or sec < 0:
        return ""
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def detect_wsl_drives() -> list[tuple[str, Path]]:
    mnt = Path("/mnt")
    if not mnt.is_dir():
        return []
    drives: list[tuple[str, Path]] = []
    for p in sorted(mnt.iterdir()):
        if len(p.name) == 1 and p.name.isalpha() and p.is_dir():
            drives.append((f"{p.name.upper()}:", p))
    return drives


def open_folder(path_str: str) -> bool:
    """Open a folder in the system file manager. Shows a warning and returns False on failure."""
    path = Path(path_str or DEFAULT_OUTPUT_DIR)
    try:
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif Path("/mnt/c").is_dir():
            try:
                win_path = subprocess.check_output(
                    ["wslpath", "-w", str(path.resolve())], text=True
                ).strip()
                subprocess.Popen(["explorer.exe", win_path])
            except (OSError, subprocess.SubprocessError):
                subprocess.Popen(["xdg-open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except OSError as exc:
        log.warning("Could not open folder %s: %s", path, exc)
        QMessageBox.warning(
            None, "Open Folder", f"Could not open the folder:\n{path}\n\n{exc}"
        )
        return False
    return True


class FlowLayout(QLayout):
    """Left-to-right layout that wraps onto extra rows when the width runs out.

    Used for toolbars/option rows so a big font or a narrow window moves widgets down instead of
    squeezing them into (and overlapping) their neighbours.
    """

    def __init__(
        self, parent: QWidget | None = None, margin: int = 0, hspacing: int = 8, vspacing: int = 8
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._hspace = hspacing
        self._vspace = vspacing
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        """Preferred size = everything on a single row (so wide windows look unchanged)."""
        m = self.contentsMargins()
        visible = [it for it in self._items if not it.isEmpty()]
        width = sum(it.sizeHint().width() for it in visible) + self._hspace * max(0, len(visible) - 1)
        height = max((it.sizeHint().height() for it in visible), default=0)
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    def minimumSize(self) -> QSize:  # noqa: N802
        """Narrowest possible: one (the widest) widget per row."""
        m = self.contentsMargins()
        width = height = 0
        for it in self._items:
            if it.isEmpty():
                continue
            ms = it.minimumSize()
            width = max(width, ms.width())
            height = max(height, ms.height())
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y = area.x(), area.y()
        row: list[tuple[QLayoutItem, int, int, int]] = []  # (item, x, width, height) of the current row
        row_h = 0

        def place_row(row_top: int, height: int) -> None:
            if test_only:
                return
            for it, ix, iw, ih in row:
                it.setGeometry(QRect(QPoint(ix, row_top + (height - ih) // 2), QSize(iw, ih)))

        for it in self._items:
            if it.isEmpty():
                continue
            hint = it.sizeHint()
            w = min(hint.width(), max(area.width(), 1))  # never wider than the whole row
            if row and x + w > area.right() + 1:
                place_row(y, row_h)
                row = []
                x = area.x()
                y += row_h + self._vspace
                row_h = 0
            row.append((it, x, w, hint.height()))
            x += w + self._hspace
            row_h = max(row_h, hint.height())
        place_row(y, row_h)
        return y + row_h - rect.y() + m.bottom()


class AutoCloseComboBox(QComboBox):
    """QComboBox that reliably closes its dropdown popup as soon as an item is chosen.

    Works around Qt 6 / WSLg / Wayland quirks where clicking an item in a styled
    QComboBox popup can leave the popup open until clicking outside.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.activated.connect(self._close_popup_now)
        self.view().clicked.connect(self._close_popup_now)

    def _close_popup_now(self, *_args: object) -> None:
        self.hidePopup()
        QTimer.singleShot(0, self.hidePopup)

    def showPopup(self) -> None:
        """Widen the popup to fit the longest item instead of eliding it.

        By default Qt sizes the popup to the combo's own width, so long
        format entries were cut off in the middle ("2160p · WEBM · ...").
        Measure the items and give the popup enough room (capped so it
        cannot grow wider than the window in practice).
        """
        try:
            metrics = QFontMetrics(self.font())
            widest = max(
                (metrics.horizontalAdvance(self.itemText(i)) for i in range(self.count())),
                default=0,
            )
            if widest:
                self.view().setMinimumWidth(min(max(widest + 48, 230), 560))
        except Exception:  # never break opening the popup over a width fit
            pass
        super().showPopup()


class _PaddedSpinBox(QSpinBox):
    """Spin box that always shows two digits (02, 05, 59)."""

    def textFromValue(self, value: int) -> str:  # noqa: N802 - Qt override
        return f"{value:02d}"


class TimeBox(QWidget):
    """12-hour time picker: separate hour/minute spin boxes plus AM/PM.

    Each part has its own steppers, so hours and minutes adjust
    independently without first clicking a section (the QTimeEdit
    behaviour this replaces). The value is exposed as a 24-hour
    :class:`QTime` via :meth:`time` / :meth:`setTime`.
    """

    time_changed = Signal(QTime)

    def __init__(self, parent: QWidget | None = None, time: QTime | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        self._hour = _PaddedSpinBox()
        self._hour.setRange(1, 12)
        self._hour.setWrapping(True)
        self._hour.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hour.setToolTip("Hour (1–12)")
        self._hour.setFixedWidth(66)

        colon = QLabel(":")
        colon.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self._minute = _PaddedSpinBox()
        self._minute.setRange(0, 59)
        self._minute.setWrapping(True)
        self._minute.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._minute.setToolTip("Minute (0–59)")
        self._minute.setFixedWidth(66)

        self._ampm = AutoCloseComboBox()
        self._ampm.addItems(["AM", "PM"])
        self._ampm.setToolTip("AM or PM")
        # Wide enough for "PM" plus the theme's combo padding/arrow.
        self._ampm.setFixedWidth(94)

        layout.addWidget(self._hour)
        layout.addWidget(colon)
        layout.addWidget(self._minute)
        layout.addWidget(self._ampm)

        for widget in (self._hour, self._minute):
            widget.valueChanged.connect(self._emit_changed)
        self._ampm.currentIndexChanged.connect(self._emit_changed)
        self.setTime(time or QTime(12, 0))

    def _emit_changed(self, *_args: object) -> None:
        self.time_changed.emit(self.time())

    def time(self) -> QTime:
        """Current value as a 24-hour QTime (12 AM = 00, 12 PM = 12)."""
        hour = self._hour.value() % 12
        if self._ampm.currentText() == "PM":
            hour += 12
        return QTime(hour, self._minute.value())

    def setTime(self, time: QTime) -> None:  # noqa: N802 - Qt-style API
        """Show a 24-hour QTime in 12-hour form (14:05 -> 02:05 PM)."""
        if not time.isValid():
            time = QTime(0, 0)
        hour24 = time.hour()
        self._hour.setValue(hour24 % 12 or 12)
        self._minute.setValue(time.minute())
        self._ampm.setCurrentText("PM" if hour24 >= 12 else "AM")


_STATUS_ICONS = {
    JobStatus.PENDING: "◷",
    JobStatus.RUNNING: "↓",
    JobStatus.PAUSED: "❚❚",
    JobStatus.HELD: "⊘",
    JobStatus.SCHEDULED: "◷",
    JobStatus.DONE: "✓",
    JobStatus.FAILED: "✕",
    JobStatus.CANCELLED: "■",
}


def playlist_size_text(job: Job) -> str:
    """'Playlist: downloaded / ~estimated total' for the details under the queue.

    The Size column remains current-item only. With no estimate basis this
    shows downloaded-so-far only, never an invented total.
    """
    tracker = job.playlist_size
    if tracker is None:
        return ""
    downloaded = tracker.downloaded_so_far()
    total = tracker.estimated_total(job.total)
    downloaded_text = human_size(downloaded) if downloaded else "0 B"
    if total:
        # No "~" once every item has settled at a real size.
        settled = len(tracker.completed) >= max(tracker.count, job.total or 0)
        return f"Playlist: {downloaded_text} / {'' if settled else '~'}{human_size(total)}"
    if downloaded:
        return f"Playlist downloaded: {downloaded_text}"
    return ""


def playlist_summary(job: Job) -> str:
    """Playlist position plus downloaded/estimated-total size, when known."""
    total = job.total or (job.playlist_size.count if job.playlist_size else 0)
    if total < 2:
        return ""
    size_text = playlist_size_text(job)
    if job.status is JobStatus.DONE:
        text = f"✓ All {total} items downloaded"
        return f"{text}  •  {size_text}" if size_text else text
    idx = min(max(job.index or 0, 0), total)
    if idx == 0:
        text = f"{total} items in this playlist"
        return f"{text}  •  {size_text}" if size_text else text
    verb = {
        JobStatus.RUNNING: "Downloading item",
        JobStatus.PAUSED: "Paused at item",
        JobStatus.SCHEDULED: "Scheduled at item",
        JobStatus.FAILED: "Stopped at item",
        JobStatus.CANCELLED: "Stopped at item",
    }.get(job.status, "Item")
    if size_text:
        text = f"{verb} {idx} of {total}  •  {size_text}"
    else:
        text = f"{verb} {idx} of {total}  •  {idx - 1} done  •  {total - idx} left"
    current = job.item_title or job.title
    if current:
        text += f"\n▶  {current if len(current) <= 90 else current[:87] + '...'}"
    return text


def job_size_text(job: Job) -> str:
    """Downloaded / total size for the current item, when yt-dlp has reported it."""
    total = job.total_bytes
    downloaded = job.downloaded_bytes
    if total:
        total_text = f"{'~' if job.total_bytes_estimated else ''}{human_size(total)}"
        if downloaded is not None and job.status in (JobStatus.RUNNING, JobStatus.PAUSED):
            downloaded_text = human_size(downloaded) if downloaded else "0 B"
            return f"{downloaded_text} / {total_text}"
        return total_text
    return human_size(downloaded) if downloaded else ""


def job_details(job: Job) -> str:
    """Stage / size / speed / ETA, then the error or the destination folder, on one line."""
    parts: list[str] = []
    if job.status is JobStatus.RUNNING:
        if job.stage:
            parts.append(job.stage)
        parts.extend(s for s in (job_size_text(job), human_speed(job.speed), human_eta(job.eta)) if s)
    elif job.status is JobStatus.SCHEDULED and job.stage:
        parts.append(job.stage)
    if job.schedule is not None and job.status not in (JobStatus.SCHEDULED,):
        label = "Schedule on hold" if job.schedule_manual_pause else "Schedule"
        parts.append(f"{label}: {schedule_summary(job.schedule)}")
    custom = job.options.get("custom_filename")
    if custom:
        parts.append(f"File name: {custom}")
    if job.options.get("audio_only"):
        parts.append(f"Audio only ({job.options.get('audio_format') or 'mp3'})")
    elif job.options.get("max_height"):
        parts.append(f"Up to {job.options['max_height']}p")
    if job.options.get("subtitles") and job.options.get("sub_langs"):
        parts.append(f"Subtitles: {job.options['sub_langs']}")
    parts.append(f"Error: {job.error}" if job.error else f"Folder: {job.output_dir}")
    return "  •  ".join(parts)


def job_title_text(job: Job) -> str:
    """Playlist jobs show 'playlist  ▸  current item'; single videos just their title."""
    if (job.total or 0) >= 2 and job.label:
        current = job.item_title or ""
        return f"{job.label}  ▸  {current}" if current else job.label
    return job.title or job.label or job.url


_ROLE_JOB = Qt.ItemDataRole.UserRole  # job id on column 0
_ROLE_PCT = Qt.ItemDataRole.UserRole + 1  # progress 0..100 on the progress column
_ROLE_FILL = Qt.ItemDataRole.UserRole + 2  # bar colour on the progress column


class _ProgressDelegate(QStyledItemDelegate):
    """Draws a rounded progress bar with its percentage inside a table cell."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.track = QColor("#1b1a1a")
        self.text = QColor("#f7f7f4")

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:  # noqa: N802
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        style = opt.widget.style() if opt.widget is not None else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)  # row background
        pct = float(index.data(_ROLE_PCT) or 0.0)
        pct = max(0.0, min(100.0, pct))
        bar = option.rect.adjusted(8, 6, -8, -6)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(self.track)
        painter.drawRoundedRect(bar, 4, 4)
        fill_w = int(bar.width() * pct / 100.0)
        if fill_w > 0:
            painter.setBrush(QColor(str(index.data(_ROLE_FILL) or "#b05348")))
            painter.drawRoundedRect(QRect(bar.left(), bar.top(), fill_w, bar.height()), 4, 4)
        painter.setPen(self.text)
        painter.drawText(bar, Qt.AlignmentFlag.AlignCenter, f"{pct:.0f}%")
        painter.restore()


class QueueTable(QTreeWidget):
    """The download queue as a table: one row per job, right-click menu for per-job actions."""

    pause_requested = Signal(int)
    resume_requested = Signal(int)
    cancel_requested = Signal(int)
    retry_requested = Signal(int)
    remove_requested = Signal(list)
    rename_requested = Signal(int)
    options_requested = Signal(int)
    split_requested = Signal(int)
    hold_requested = Signal(int)
    release_requested = Signal(int)
    schedule_requested = Signal(int)
    start_now_requested = Signal(int)
    cancel_schedule_requested = Signal(int)
    rows_changed = Signal()  # the selected row changed or rows were removed (for the action bar)
    output_requested = Signal()
    selection_changed = Signal()

    HEADERS = ("#", "Title", "Status", "Progress", "Size", "Speed", "ETA", "Item", "Folder")
    _WIDTHS = {0: 46, 2: 130, 3: 160, 4: 150, 5: 95, 6: 80, 7: 70, 8: 220}

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Queue")
        self.setColumnCount(len(self.HEADERS))
        self.setHeaderLabels(list(self.HEADERS))
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(True)
        self.setSelectionMode(QTreeWidget.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)
        self.itemDoubleClicked.connect(self._on_double_click)
        self.itemSelectionChanged.connect(self.selection_changed.emit)

        header = self.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col, width in self._WIDTHS.items():
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Interactive)
            self.setColumnWidth(col, width)

        self._delegate = _ProgressDelegate(self)
        self.setItemDelegateForColumn(3, self._delegate)
        self._rows: dict[int, QTreeWidgetItem] = {}
        self._jobs: dict[int, Job] = {}
        self._theme = "dark"

        self._empty = QLabel(
            '<div align="center"><b>No downloads yet</b></div>'
            '<div align="center">Paste a media link above to start.</div>',
            self.viewport(),
        )
        self._empty.setTextFormat(Qt.TextFormat.RichText)
        self._empty.setObjectName("EmptyState")
        self._empty.setWordWrap(True)
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._empty.show()

    # ---- content ----
    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._empty.setGeometry(self.viewport().rect())

    def __contains__(self, job_id: object) -> bool:
        return job_id in self._rows

    def __len__(self) -> int:
        return len(self._rows)

    def job(self, job_id: int) -> Job | None:
        return self._jobs.get(job_id)

    def selected_job_ids(self) -> list[int]:
        return [int(it.data(0, _ROLE_JOB)) for it in self.selectedItems()]

    def update_from_job(self, job: Job) -> None:
        row = self._rows.get(job.id)
        if row is None:
            row = QTreeWidgetItem(self)
            row.setData(0, _ROLE_JOB, job.id)
            row.setTextAlignment(0, Qt.AlignmentFlag.AlignCenter)
            self._rows[job.id] = row
            self._empty.hide()
            if not self.selectedItems():
                row.setSelected(True)  # something is always selected, so the action bar has a target
        self._jobs[job.id] = job

        row.setText(0, str(job.id))
        title = job_title_text(job)
        row.setText(1, title)
        row.setToolTip(1, title)
        icon = _STATUS_ICONS.get(job.status, "")
        label, fg, _bg = status_style(job.status, self._theme)
        row.setText(2, f"{icon}  {label}".strip())
        row.setForeground(2, QColor(fg))
        row.setToolTip(2, job.error or job.stage or "")
        row.setData(3, _ROLE_PCT, float(job.progress))
        row.setData(3, _ROLE_FILL, progress_fill(job.status))
        running = job.status is JobStatus.RUNNING
        row.setText(4, job_size_text(job))
        row.setText(5, human_speed(job.speed) if running else "")
        row.setText(6, human_eta(job.eta) if running else "")
        row.setText(7, f"{job.index}/{job.total}" if job.index and (job.total or 0) > 1 else "")
        row.setText(8, job.output_dir)
        row.setToolTip(8, job.output_dir)
        if row.isSelected():
            self.rows_changed.emit()

    def remove_jobs(self, job_ids: list[int]) -> None:
        for jid in job_ids:
            row = self._rows.pop(jid, None)
            self._jobs.pop(jid, None)
            if row is not None:
                self.takeTopLevelItem(self.indexOfTopLevelItem(row))
        self._empty.setVisible(not self._rows)
        self.rows_changed.emit()

    def set_theme(self, theme: str) -> None:
        """Re-colour the rows and the progress cells for a new light/dark theme."""
        self._theme = normalize_theme(theme)
        colors = TABLE_COLORS[self._theme]
        self._delegate.track = QColor(colors["track"])
        self._delegate.text = QColor(colors["text"])
        for job in list(self._jobs.values()):
            self.update_from_job(job)
        self.viewport().update()

    # ---- actions ----
    def _on_double_click(self, item: QTreeWidgetItem, _col: int) -> None:
        job = self._jobs.get(int(item.data(0, _ROLE_JOB)))
        if job is not None:
            open_folder(job.output_dir)

    def selected_jobs(self) -> list[Job]:
        return [self._jobs[i] for i in self.selected_job_ids() if i in self._jobs]

    def actions_for(self, jobs: list[Job]) -> dict[str, tuple[str, Callable[[], None]]]:
        """key -> (text, callback) for what can be done with `jobs` right now.

        The right-click menu and the action bar under the table both read this, so they never differ.
        """
        acts: dict[str, tuple[str, Callable[[], None]]] = {}
        if not jobs:
            return acts
        active = (JobStatus.RUNNING, JobStatus.PENDING)
        idle_states = (
            JobStatus.PENDING,
            JobStatus.PAUSED,
            JobStatus.SCHEDULED,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        )

        def add(key: str, text: str, statuses: tuple[JobStatus, ...], signal: Signal) -> None:
            ids = [j.id for j in jobs if j.status in statuses]
            if ids:
                acts[key] = (text, lambda: [signal.emit(i) for i in ids])

        add("pause", "Pause", active, self.pause_requested)
        # Plain Resume only for unscheduled paused jobs; a manually paused
        # scheduled job gets Start Now / Schedule instead (see below).
        resume_ids = [j.id for j in jobs if j.status is JobStatus.PAUSED and j.schedule is None]
        if resume_ids:
            acts["resume"] = ("Resume", lambda: [self.resume_requested.emit(i) for i in resume_ids])
        add(
            "cancel",
            "Cancel",
            (*active, JobStatus.PAUSED, JobStatus.SCHEDULED),
            self.cancel_requested,
        )
        add("retry", "Retry", (JobStatus.FAILED, JobStatus.CANCELLED), self.retry_requested)
        add("hold", "Hold", idle_states, self.hold_requested)
        add("release", "Start", (JobStatus.HELD,), self.release_requested)
        start_now_ids = [
            j.id
            for j in jobs
            if j.status is JobStatus.SCHEDULED
            or (j.status is JobStatus.PAUSED and j.schedule is not None)
        ]
        if start_now_ids:
            acts["start_now"] = (
                "Start Now",
                lambda: [self.start_now_requested.emit(i) for i in start_now_ids],
            )
        cancel_schedule_ids = [j.id for j in jobs if j.schedule is not None]
        if cancel_schedule_ids:
            acts["cancel_schedule"] = (
                "Cancel Schedule",
                lambda: [self.cancel_schedule_requested.emit(i) for i in cancel_schedule_ids],
            )

        first = jobs[0]
        single = len(jobs) == 1
        editable = first.status not in (JobStatus.RUNNING, JobStatus.DONE)
        acts["output"] = ("View Output", self.output_requested.emit)
        removable = [j.id for j in jobs if j.status not in active]
        if removable:
            acts["remove"] = ("Remove from List", lambda: self.remove_requested.emit(removable))
        if single and editable and not first.options.get("playlist"):
            acts["rename"] = ("Set File Name...", lambda: self.rename_requested.emit(first.id))
        if single and editable and first.options.get("playlist"):
            acts["split"] = ("Split Playlist (one download per video)", lambda: self.split_requested.emit(first.id))
        if single and editable:
            acts["options"] = ("Select Quality / Subtitles...", lambda: self.options_requested.emit(first.id))
        if single and first.status is not JobStatus.DONE:
            label = "Reschedule..." if first.schedule is not None else "Schedule..."
            acts["schedule"] = (label, lambda: self.schedule_requested.emit(first.id))
        acts["folder"] = ("Open Folder", lambda: open_folder(first.output_dir))
        acts["copy"] = ("Copy URL", lambda: QApplication.clipboard().setText("\n".join(j.url for j in jobs)))
        return acts

    _MENU_ORDER = (
        ("pause", "resume", "start_now", "cancel", "retry", "hold", "release"),
        ("schedule", "cancel_schedule", "output", "remove"),
        ("rename", "split", "options", "folder", "copy"),
    )

    def _show_menu(self, pos: QPoint) -> None:
        item = self.itemAt(pos)
        if item is not None and not item.isSelected():
            self.clearSelection()
            item.setSelected(True)
        acts = self.actions_for(self.selected_jobs())
        if not acts:
            return
        menu = QMenu(self)
        for group in self._MENU_ORDER:
            present = [k for k in group if k in acts]
            if present and not menu.isEmpty():
                menu.addSeparator()
            for key in present:
                text, callback = acts[key]
                menu.addAction(text, callback)
        menu.exec(self.viewport().mapToGlobal(pos))


class JobActionBar(QWidget):
    """Buttons for the selected download(s), so nothing depends on finding the right-click menu.

    A button is greyed out (not hidden) when it does not apply, so the layout never jumps.
    """

    # (keys tried in order, label) - e.g. one button that is Pause for a running job, Resume for a paused one
    _SLOTS = (
        (("pause", "resume"), "Pause"),
        (("cancel",), "Cancel"),
        (("retry",), "Retry"),
        (("options",), "Quality / Subtitles..."),
        (("rename",), "File Name..."),
        (("split",), "Split Playlist"),
        (("start_now", "release", "hold"), "Hold"),
        (("schedule",), "Schedule..."),
        (("cancel_schedule",), "Cancel Schedule"),
        (("folder",), "Open Folder"),
        (("remove",), "Remove"),
    )
    _LABELS = {
        "pause": "Pause",
        "resume": "Resume",
        "hold": "Hold",
        "release": "Start",
        "start_now": "Start Now",
        "schedule": "Schedule...",
        "cancel_schedule": "Cancel Schedule",
    }

    def __init__(self, table: QueueTable) -> None:
        super().__init__()
        self._table = table
        lay = FlowLayout(hspacing=8, vspacing=6)
        lay.setContentsMargins(0, 0, 0, 0)
        self.setLayout(lay)
        self._buttons: list[QPushButton] = []
        self._callbacks: dict[int, Callable[[], None] | None] = {}
        for i, (_keys, label) in enumerate(self._SLOTS):
            btn = QPushButton(label)
            btn.setObjectName("SmallBtn")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=i: self._fire(i))
            lay.addWidget(btn)
            self._buttons.append(btn)
            self._callbacks[i] = None
        table.selection_changed.connect(self.refresh)
        table.rows_changed.connect(self.refresh)
        self.refresh()

    def _fire(self, index: int) -> None:
        callback = self._callbacks.get(index)
        if callback is not None:
            callback()

    def refresh(self) -> None:
        acts = self._table.actions_for(self._table.selected_jobs())
        for i, (keys, default) in enumerate(self._SLOTS):
            key = next((k for k in keys if k in acts), None)
            btn = self._buttons[i]
            btn.setEnabled(key is not None)
            btn.setText(
                acts[key][0] if key == "schedule" else (self._LABELS.get(key, default) if key else default)
            )
            self._callbacks[i] = acts[key][1] if key else None


_ROLE_INDEX = Qt.ItemDataRole.UserRole  # 1-based playlist index
_ROLE_SEARCH = Qt.ItemDataRole.UserRole + 1  # lower-cased "index title" for the filter


class ElidedLabel(QLabel):
    """A one-line label that shortens long text with "…" instead of forcing its row wider."""

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self._full = ""
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = text
        self.setToolTip(text)
        self._refresh()

    def resizeEvent(self, event) -> None:  # type: ignore[override]  # noqa: N802
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self) -> None:
        super().setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.width())))


class PlaylistSelectorCard(QFrame):
    """Interactive checklist of all items inside a fetched playlist with filter, duration & Export/Copy."""

    selection_changed = Signal(str, int, int)
    export_status = Signal(str)
    queue_selected_requested = Signal()
    close_requested = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Card")
        self._rows: list[QListWidgetItem] = []
        self._queued: set[int] = set()  # items already sent to the queue: greyed out, never selected again
        self._items_by_index: dict[int, ytcore.PlaylistItem] = {}
        self._playlist_title: str = ""
        self._playlist_title_raw: str = ""
        self._total = 0
        self._syncing = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)

        self._title_lbl = ElidedLabel("Playlist Items")
        self._title_lbl.setObjectName("SectionTitle")
        top.addWidget(self._title_lbl, 1)

        self._count_lbl = QLabel("")
        self._count_lbl.setObjectName("Dim")
        top.addWidget(self._count_lbl)

        self._close_btn = QPushButton("✕")
        self._close_btn.setObjectName("SmallBtn")
        self._close_btn.setToolTip("Close this playlist (fetch it again to start over)")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self.close_requested.emit)
        top.addWidget(self._close_btn)

        # Title on its own row, then one tidy row of buttons: selection tools left, the main action right.
        btns = QHBoxLayout()
        btns.setSpacing(8)

        self._all_btn = QPushButton("Select All")
        self._all_btn.setObjectName("SmallBtn")
        self._all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._all_btn.clicked.connect(self.select_all)
        btns.addWidget(self._all_btn)

        self._none_btn = QPushButton("Select None")
        self._none_btn.setObjectName("SmallBtn")
        self._none_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._none_btn.clicked.connect(self.select_none)
        btns.addWidget(self._none_btn)

        self._inv_btn = QPushButton("Invert")
        self._inv_btn.setObjectName("SmallBtn")
        self._inv_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._inv_btn.clicked.connect(self.invert_selection)
        btns.addWidget(self._inv_btn)

        self._export_btn = QPushButton("Export...")
        self._export_btn.setObjectName("SmallBtn")
        self._export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        export_menu = QMenu(self._export_btn)
        for entry in (
            ("Save URLs (.txt)", lambda: self._export_to_file("urls")),
            ("Save Numbered Titles (.txt)", lambda: self._export_to_file("titles")),
            ("Save Full List (.txt)", lambda: self._export_to_file("full_txt")),
            ("Save Full List (.csv for Excel)", lambda: self._export_to_file("csv")),
            None,
            ("Copy URLs to Clipboard", lambda: self._copy_to_clipboard("urls")),
            ("Copy Numbered Titles to Clipboard", lambda: self._copy_to_clipboard("titles")),
        ):
            if entry is None:
                export_menu.addSeparator()
            else:
                en_text, handler = entry
                export_menu.addAction(en_text, handler)
        self._export_btn.setMenu(export_menu)
        btns.addWidget(self._export_btn)

        btns.addStretch(1)
        self._queue_sel_btn = QPushButton("Queue Selected")
        self._queue_sel_btn.setObjectName("Primary")
        self._queue_sel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._queue_sel_btn.clicked.connect(self.queue_selected_requested.emit)
        btns.addWidget(self._queue_sel_btn)

        lay.addLayout(top)
        lay.addLayout(btns)
        self._export_btn.setToolTip("Export or copy URLs / numbered titles of selected playlist items")
        self._show_title()

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._filter_row = filter_row
        self._filter_edit = QLineEdit()
        self._filter_edit.setPlaceholderText("Filter playlist items by title or #...")
        self._filter_edit.textChanged.connect(self._apply_filter)
        filter_row.addWidget(self._filter_edit, 1)

        clr_filter_btn = QPushButton("Clear Filter")
        clr_filter_btn.setObjectName("SmallBtn")
        clr_filter_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clr_filter_btn.clicked.connect(self._filter_edit.clear)
        filter_row.addWidget(clr_filter_btn)
        lay.addLayout(filter_row)

        # One light-weight list item per video (instead of a QFrame + QCheckBox each): stays fast
        # with thousands of entries. The check box is drawn from the item's check state; a click
        # anywhere on the row toggles it.
        self._list = QListWidget()
        # Short by default (~5 rows) but uncapped: the list lives on its own
        # tab now, so it grows with the window instead of pushing the page taller.
        self._list.setMinimumHeight(150)
        self._list.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._list.setUniformItemSizes(True)
        self._list.setWordWrap(False)
        self._list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setSelectionMode(QListWidget.SelectionMode.NoSelection)
        self._list.setCursor(Qt.CursorShape.PointingHandCursor)
        self._list.itemClicked.connect(self._on_item_clicked)
        self._list.itemChanged.connect(self._on_any_toggled)
        lay.addWidget(self._list, 1)

    def adopt_range_field(self, field: QWidget) -> None:
        """Show the item-range field (e.g. "1-5,8") at the left of the row right above the list."""
        self._filter_row.insertWidget(0, field)
        field.show()

    def _show_title(self) -> None:
        if self._playlist_title_raw:
            self._title_lbl.setText(f"Playlist Items — {self._playlist_title_raw}")
        else:
            self._title_lbl.setText("Playlist Items")

    @property
    def total(self) -> int:
        """Number of items in the loaded playlist."""
        return self._total

    @property
    def queued_count(self) -> int:
        """How many items were already sent to the queue from this list."""
        return len(self._queued)

    def selected_indices(self) -> list[int]:
        """1-based indices of the currently checked items (queued ones never count)."""
        return [
            self._row_index(it)
            for it in self._rows
            if self._is_checked(it) and self._row_index(it) not in self._queued
        ]

    def queued_indices(self) -> list[int]:
        """1-based indices of the items already sent to the queue (greyed out)."""
        return sorted(self._queued)

    def mark_queued(self, indices: list[int]) -> None:
        """Grey out items that were just queued so the rest can be picked and queued next."""
        wanted = set(indices) - self._queued
        if not wanted:
            return
        self._syncing = True
        self._list.blockSignals(True)
        try:
            for it in self._rows:
                idx = self._row_index(it)
                if idx in wanted:
                    self._queued.add(idx)
                    it.setCheckState(Qt.CheckState.Unchecked)
                    it.setFlags(Qt.ItemFlag.NoItemFlags)  # not clickable, drawn dimmed
                    it.setText(f"{it.text()}   ✓ queued")
        finally:
            self._list.blockSignals(False)
            self._syncing = False
        self._emit_current_state()

    def unmark_queued(self, indices: list[int]) -> None:
        """Make previously queued items pickable again (their job left the queue).

        The freed items come back unchecked, like fresh ones: the user ticks
        what they want instead of getting the old selection back.
        """
        wanted = set(indices) & self._queued
        if not wanted:
            return
        self._syncing = True
        self._list.blockSignals(True)
        try:
            for it in self._rows:
                idx = self._row_index(it)
                if idx in wanted:
                    self._queued.discard(idx)
                    it.setFlags(
                        Qt.ItemFlag.ItemIsSelectable
                        | Qt.ItemFlag.ItemIsUserCheckable
                        | Qt.ItemFlag.ItemIsEnabled
                    )
                    it.setCheckState(Qt.CheckState.Unchecked)
                    it.setText(it.toolTip())  # the tooltip holds the original label
        finally:
            self._list.blockSignals(False)
            self._syncing = False
        self._emit_current_state()

    def set_items(
        self,
        playlist_title: str,
        items: list[ytcore.PlaylistItem],
        selected_indices: list[int] | None = None,
        queued_indices: list[int] | None = None,
    ) -> None:
        self._syncing = True
        self._list.setUpdatesEnabled(False)
        self._list.blockSignals(True)
        try:
            self._list.clear()
            self._rows.clear()
            self._queued.clear()
            self._items_by_index = {it.index: it for it in items}
            self._playlist_title = playlist_title or "playlist"
            self._total = len(items)
            self._playlist_title_raw = playlist_title or ""
            self._show_title()
            queued = set(queued_indices or [])

            for p_item in items:
                dur_s = human_duration(p_item.duration)
                label_txt = f"{p_item.index:02d}. {p_item.title}"
                if dur_s:
                    label_txt += f"  [{dur_s}]"
                row = QListWidgetItem(label_txt)
                row.setToolTip(label_txt)
                row.setData(_ROLE_INDEX, p_item.index)
                row.setData(_ROLE_SEARCH, f"{p_item.index} {p_item.title}".lower())
                is_queued = p_item.index in queued
                if is_queued:
                    self._queued.add(p_item.index)
                wanted = selected_indices is None or p_item.index in selected_indices
                row.setCheckState(
                    Qt.CheckState.Checked
                    if wanted and not is_queued and not ytcore.is_unavailable_title(p_item.title)
                    else Qt.CheckState.Unchecked
                )
                if is_queued:
                    row.setFlags(Qt.ItemFlag.NoItemFlags)  # not clickable, drawn dimmed
                    row.setText(f"{label_txt}   ✓ queued")
                self._list.addItem(row)
                self._rows.append(row)
            self._apply_filter(self._filter_edit.text())
        finally:
            self._list.blockSignals(False)
            self._list.setUpdatesEnabled(True)
            self._syncing = False
        self._emit_current_state()

    def clear_items(self) -> None:
        self._syncing = True
        try:
            self._list.clear()
            self._rows.clear()
            self._queued.clear()
            self._items_by_index.clear()
            self._playlist_title = ""
            self._playlist_title_raw = ""
            self._show_title()
            self._total = 0
            self._filter_edit.clear()
            self._count_lbl.setText("")
        finally:
            self._syncing = False

    def select_all(self) -> None:
        self._set_all_checked(True)

    def select_none(self) -> None:
        self._set_all_checked(False)

    def invert_selection(self) -> None:
        """Invert the *visible* (filtered) rows; hidden rows keep their state."""
        self._set_checked_rows(self._visible_rows(), None)

    def apply_spec(self, spec: str) -> None:
        if not self._rows or self._total <= 0:
            return
        wanted = parse_indices_spec(spec, self._total)
        if not wanted and (spec or "").strip():
            return  # unparsable / out-of-range text (e.g. "abc") must not wipe the selection
        wanted = wanted - self._queued
        self._syncing = True
        self._list.blockSignals(True)
        try:
            for it in self._rows:
                it.setCheckState(Qt.CheckState.Checked if self._row_index(it) in wanted else Qt.CheckState.Unchecked)
        finally:
            self._list.blockSignals(False)
            self._syncing = False
        self._update_count_label(len(wanted), self._total)

    def _set_all_checked(self, checked: bool) -> None:
        """Select All / None act on the visible (filtered) rows only."""
        self._set_checked_rows(self._visible_rows(), checked)

    def _set_checked_rows(self, rows: list[QListWidgetItem], checked: bool | None) -> None:
        """Set `rows` checked/unchecked (None = invert each) with one refresh at the end."""
        self._syncing = True
        self._list.blockSignals(True)
        try:
            for it in rows:
                if self._row_index(it) in self._queued:
                    continue
                new = (not self._is_checked(it)) if checked is None else checked
                it.setCheckState(Qt.CheckState.Checked if new else Qt.CheckState.Unchecked)
        finally:
            self._list.blockSignals(False)
            self._syncing = False
        self._emit_current_state()

    @staticmethod
    def _row_index(item: QListWidgetItem) -> int:
        return int(item.data(_ROLE_INDEX))

    @staticmethod
    def _is_checked(item: QListWidgetItem) -> bool:
        return item.checkState() == Qt.CheckState.Checked

    def _visible_rows(self) -> list[QListWidgetItem]:
        return [it for it in self._rows if not it.isHidden()]

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        item.setCheckState(Qt.CheckState.Unchecked if self._is_checked(item) else Qt.CheckState.Checked)

    def _on_any_toggled(self, _item: QListWidgetItem) -> None:
        if self._syncing:
            return
        self._emit_current_state()

    def _apply_filter(self, txt: str) -> None:
        needle = (txt or "").strip().lower()
        self._list.setUpdatesEnabled(False)
        try:
            for it in self._rows:
                it.setHidden(bool(needle) and needle not in str(it.data(_ROLE_SEARCH) or ""))
        finally:
            self._list.setUpdatesEnabled(True)

    def _update_count_label(self, sel_n: int, tot_n: int) -> None:
        sec_sum = 0
        for it in self._rows:
            idx = self._row_index(it)
            if self._is_checked(it) and idx in self._items_by_index:
                d = self._items_by_index[idx].duration
                if d and d > 0:
                    sec_sum += d
        dur_part = f"  •  {human_duration(sec_sum)}" if sec_sum > 0 else ""
        queued_part = f"  •  {len(self._queued)} queued" if self._queued else ""
        self._count_lbl.setText(f"({sel_n} of {tot_n} selected{queued_part}{dur_part})")

    def _emit_current_state(self) -> None:
        tot_n = self._total
        sel_indices = self.selected_indices()
        sel_n = len(sel_indices)
        self._update_count_label(sel_n, tot_n)
        if tot_n <= 0:
            self.selection_changed.emit("", 0, 0)
            return
        if sel_n == 0:
            self.selection_changed.emit("", 0, tot_n)
            return
        compressed = compress_indices_to_spec(sel_indices, tot_n)
        self.selection_changed.emit(compressed or "", sel_n, tot_n)


    def selected_items(self) -> list[ytcore.PlaylistItem]:
        return [self._items_by_index[i] for i in self.selected_indices() if i in self._items_by_index]

    def _format_items_text(self, items: list[ytcore.PlaylistItem], mode: str) -> str:
        if mode == "urls":
            return "\n".join(it.url for it in items) + "\n"
        if mode == "titles":
            lines = []
            for it in items:
                dur = human_duration(it.duration)
                lines.append(f"{it.index:02d}. {it.title}" + (f" [{dur}]" if dur else ""))
            return "\n".join(lines) + "\n"
        # full_txt
        lines = [f"Playlist: {self._playlist_title} ({len(items)} items)", "=" * 60]
        for it in items:
            dur = human_duration(it.duration)
            lines.append(f"{it.index:02d}. {it.title}" + (f" [{dur}]" if dur else ""))
            lines.append(f"    {it.url}")
        return "\n".join(lines) + "\n"

    def _copy_to_clipboard(self, mode: str) -> None:
        items = self.selected_items()
        if not items:
            QMessageBox.warning(self, "No Items Selected", "Please check at least one playlist item first.")
            return
        text = self._format_items_text(items, mode)
        QApplication.clipboard().setText(text)
        label = "URLs" if mode == "urls" else "numbered titles"
        self.export_status.emit(f"Copied {len(items)} {label} to clipboard.")

    def _export_to_file(self, mode: str) -> None:
        items = self.selected_items()
        if not items:
            QMessageBox.warning(self, "No Items Selected", "Please check at least one playlist item first.")
            return
        safe_base = ytcore.sanitize_filename_part(self._playlist_title or "playlist", max_len=60) or "playlist"
        if mode == "csv":
            default_name = f"{safe_base}_list.csv"
            flt = "CSV Files (*.csv);;All Files (*)"
        elif mode == "urls":
            default_name = f"{safe_base}_urls.txt"
            flt = "Text Files (*.txt);;All Files (*)"
        elif mode == "titles":
            default_name = f"{safe_base}_titles.txt"
            flt = "Text Files (*.txt);;All Files (*)"
        else:
            default_name = f"{safe_base}_full.txt"
            flt = "Text Files (*.txt);;All Files (*)"

        path, _ = QFileDialog.getSaveFileName(self, "Export Playlist", str(Path.home() / default_name), flt)
        if not path:
            return
        try:
            if mode == "csv":
                with open(path, "w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["Index", "Title", "Duration", "URL"])
                    for it in items:
                        writer.writerow(
                            [f"{it.index:02d}", ytcore.csv_safe_cell(it.title),
                             human_duration(it.duration), ytcore.csv_safe_cell(it.url)]
                        )
            else:
                Path(path).write_text(self._format_items_text(items, mode), encoding="utf-8")
            self.export_status.emit(f"Exported {len(items)} playlist item(s) to: {path}")
            QMessageBox.information(
                self, "Export Complete", f"Saved {len(items)} item(s) to:\n{path}"
            )
        except OSError as exc:
            QMessageBox.warning(self, "Export Failed", f"Could not save file:\n{exc}")
