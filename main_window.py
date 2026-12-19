"""Main application window for YT Downloader."""
from __future__ import annotations

import logging
import re
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QProcess, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

import help_content
import power
import ytcore
from dialogs import (
    BatchImportDialog,
    HelpDialog,
    JobOptionsDialog,
    PowerCountdownDialog,
    ScheduleDialog,
    SettingsDialog,
)
from dlqueue import (
    DownloadQueue,
    Job,
    JobStatus,
    PlaylistSizeTracker,
    Schedule,
    schedule_is_due,
    schedule_summary,
)
from settings import (
    DEFAULT_OUTPUT_DIR,
    SETTINGS_FILE,
    clear_archive_file,
    clear_playlist_queued,
    load_jobs,
    load_playlist_state,
    load_settings,
    save_jobs,
    save_playlist_selection,
    save_settings,
    unmark_playlist_queued,
    validate_settings,
)
from theme import build_stylesheet, normalize_theme
from widgets import (
    AutoCloseComboBox,
    FlowLayout,
    JobActionBar,
    PlaylistSelectorCard,
    QueueTable,
    detect_wsl_drives,
    human_duration,
    human_size,
    job_details,
    job_title_text,
    open_folder,
    playlist_summary,
)
from ytcore import compress_indices_to_spec, parse_indices_spec

log = logging.getLogger("ytdl.gui")


def looks_like_url(text: str) -> bool:
    """True for a single-line http(s) link; used to decide whether clipboard text may fill the URL box."""
    t = text.strip()
    return 8 < len(t) <= 2000 and t.lower().startswith(("http://", "https://")) and not any(c.isspace() for c in t)


_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>'\"]+", re.IGNORECASE)


def extract_clipboard_url(text: str) -> str:
    """First http(s) URL in clipboard text, trimmed of sentence punctuation; '' when there is none."""
    match = _URL_IN_TEXT_RE.search(text or "")
    if not match:
        return ""
    url = match.group(0).rstrip(").,;!?]")
    return url if looks_like_url(url) else ""


# Settings that live only in the Settings dialog (no widget on the main window).
_DIALOG_ONLY_KEYS = (
    "auto_subtitles", "extra_sub_langs", "continuedl", "retries", "fragment_retries", "proxy",
    "naming_preset", "filename_prefix", "filename_suffix", "custom_template",
    "cookies_from_browser", "cookies_file", "use_archive", "archive_file", "ratelimit_kbps",
    "sponsorblock_action", "sponsorblock_categories", "clipboard_autofill",
    "playlist_index_pad", "playlist_subfolder", "no_mtime",
    "use_aria2c", "aria2c_connections", "ffmpeg_path", "fetch_workers",
)



class _WheelGuard(QObject):
    """Stops a combo box / spin box that is not focused from eating the mouse wheel.

    The page scrolls now, so a wheel turn over one of these must scroll the page instead of silently
    changing the value under the cursor.
    """

    def __init__(self, scroll: QScrollArea) -> None:
        super().__init__(scroll)
        self._scroll = scroll

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            bar = self._scroll.verticalScrollBar()
            bar.setValue(bar.value() - event.angleDelta().y() // 2)
            return True
        return False


class _FlexibleTabs(QTabWidget):
    """Tabs whose preferred height is their minimum height.

    The tab area takes the leftover room (it has stretch in the page layout),
    so demanding its full preferred height only makes the page scroll on short
    screens. With this, the page scrolls only when the window cannot even fit
    the minimums; the lists inside the tabs still scroll themselves.
    """

    def sizeHint(self) -> QSize:  # type: ignore[override]
        return self.minimumSizeHint()


class YTDownloaderWindow(QMainWindow):
    job_updated = Signal(int)
    info_loaded = Signal(str, object)
    info_failed = Signal(str)
    update_finished = Signal(bool, str)
    ffmpeg_install_status = Signal(str)
    ffmpeg_install_progress = Signal(int, int)
    ffmpeg_install_finished = Signal(bool, str)
    deno_install_status = Signal(str)
    deno_install_progress = Signal(int, int)
    deno_install_finished = Signal(bool, str)
    thumb_loaded = Signal(str, bytes)
    job_info_loaded = Signal(int, object)
    job_info_failed = Signal(int, str)

    _fit_pending = False
    _last_clip_url = ""
    _power_busy_seen = False  # something ran since "when finished" was chosen
    _power_baseline: frozenset[int] = frozenset()  # jobs already finished when it was chosen
    _power_pending = False  # a countdown is on screen

    def __init__(self) -> None:
        super().__init__()
        self._settings = load_settings()
        self._font_scale: int = int(self._settings.get("font_scale", 0))
        self._theme: str = str(self._settings.get("theme", "dark"))

        self.setWindowTitle("YT Downloader")
        icon_path = Path(__file__).resolve().parent / "assets" / "icon.png"
        if getattr(sys, "frozen", False):
            icon_path = Path(getattr(sys, "_MEIPASS", icon_path.parent.parent)) / "assets" / "icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(760, 480)  # smaller than that and the page scrolls instead
        avail = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        self.resize(
            min(1280, avail.width() - 40) if avail else 1280,
            min(920, avail.height() - 90) if avail else 920,
        )

        self._fetched_info: ytcore.MediaInfo | None = None
        self._fetched_url: str = ""
        self._fit_pending = False
        self._fetch_seq = 0  # bumps per fetch; stale results are dropped
        self._updating_items_text = False
        self._active_settings_dlg: SettingsDialog | None = None
        self._installing_ffmpeg = False
        self._installing_deno = False
        self._updating_ytdlp = False
        self._pending_workers: int | None = None  # applied once the queue is idle
        self._dep_status: ytcore.DependencyStatus | None = None
        self._job_info: dict[int, ytcore.MediaInfo] = {}  # what the site offers, per queued job
        # jobs whose info is being fetched right now -> what to do with the result
        self._job_info_pending: dict[int, Callable[[ytcore.MediaInfo | None, str], None]] = {}
        self._pending_schedule: Schedule | None = None  # schedule for the next added download(s)

        workers_init = max(1, min(8, int(self._settings.get("workers", 3))))
        self._queue = DownloadQueue(workers=workers_init, on_update=lambda j: self.job_updated.emit(j.id))
        fetch_workers = max(1, min(6, int(self._settings.get("fetch_workers", 2))))
        self._fetch_pool = ThreadPoolExecutor(max_workers=fetch_workers, thread_name_prefix="ytdl-info")

        self.job_updated.connect(self._on_job_updated)
        self.info_loaded.connect(self._on_info_loaded)
        self.info_failed.connect(self._on_info_failed)
        self.update_finished.connect(self._on_update_finished)
        self.ffmpeg_install_status.connect(self._on_ffmpeg_status)
        self.ffmpeg_install_progress.connect(self._on_ffmpeg_progress)
        self.ffmpeg_install_finished.connect(self._on_ffmpeg_finished)
        self.deno_install_status.connect(self._on_deno_status)
        self.deno_install_progress.connect(self._on_deno_progress)
        self.deno_install_finished.connect(self._on_deno_finished)
        self.thumb_loaded.connect(self._on_thumb_loaded)
        self.job_info_loaded.connect(self._on_job_info_loaded)
        self.job_info_failed.connect(self._on_job_info_failed)

        ytcore.set_custom_ffmpeg_path(str(self._settings.get("ffmpeg_path", "")))
        self._build_ui()
        self._reset_qualities()
        self._sync_audio_widgets(self._audio_chk.isChecked())
        self._apply_appearance(self._theme, self._font_scale, persist=False)
        self._apply_tooltips()
        self._thumb_pixmap = None
        self._compact_mode = None
        self._apply_compact_mode()
        self._run_dependency_check()
        self._restore_unfinished_jobs()
        # Schedules only fire while the app is open/minimized: check every
        # 15 s, and once now so overdue one-off / in-window daily jobs start.
        self._schedule_timer = QTimer(self)
        self._schedule_timer.setInterval(15_000)
        self._schedule_timer.timeout.connect(self._tick_schedule)
        self._schedule_timer.start()
        self._tick_schedule()
        self._update_counters()
        QTimer.singleShot(0, self._autofill_from_clipboard)

    def _restore_unfinished_jobs(self) -> None:
        """Bring back downloads that were still open when the app was last closed (as paused)."""
        restored: list[Job] = []
        for data in load_jobs():
            try:
                job = Job.from_dict(data)
                job.options["proxy"] = str(self._settings.get("proxy", ""))
                restored.append(job)
            except (KeyError, TypeError, ValueError):
                continue
        if not restored:
            return
        self._queue.adopt_jobs(restored)
        for job in restored:
            self._queue_table.update_from_job(job)
        save_jobs([])  # they live in the queue again; closeEvent saves whatever is still open

    def changeEvent(self, event) -> None:  # type: ignore[override]
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            self._autofill_from_clipboard()
        elif event.type() == QEvent.Type.WindowStateChange:
            self._apply_compact_mode()

    def _autofill_from_clipboard(self) -> None:
        """Put a link from the clipboard into the empty URL box (once per link) when the option is on."""
        if not self._settings.get("clipboard_autofill") or self._url_input.text().strip():
            return
        url = extract_clipboard_url(QApplication.clipboard().text())
        if url and url != self._last_clip_url:
            self._last_clip_url = url
            self._url_input.setText(url)

    def resizeEvent(self, event) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        # Changing the minimum height from inside a resize can trigger another resize; do it once the
        # current one is finished (and coalesce several resizes into one pass).
        if not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_minimum_height)

    def _fit_card_heights(self) -> None:
        """Give the cards with wrapping rows the height they need at their current width.

        Qt sizes a FlowLayout as if it never wrapped, so when the window is short (maximized on a
        small screen, large font) the cards were squeezed and their rows drew on top of each other.
        A card's minimum height makes the layout take the space from the queue list instead.
        """
        for card in getattr(self, "_fit_cards", ()):
            lay = card.layout()
            if lay is None or card.width() <= 0:
                continue
            need = lay.totalHeightForWidth(card.width())
            if need > 0 and card.minimumHeight() != need:
                card.setMinimumHeight(need)

    def _fit_option_tabs(self) -> None:
        """Make the options panel tall enough for its fullest tab at the current width."""
        tabs = getattr(self, "_opt_tabs", None)
        if tabs is None or tabs.width() <= 0:
            return
        need = 0
        for i in range(tabs.count()):
            lay = tabs.widget(i).layout()
            if lay is not None:
                need = max(need, lay.totalHeightForWidth(max(1, tabs.width() - 4)))
        need += tabs.tabBar().sizeHint().height() + 6
        if need > 6 and tabs.minimumHeight() != need:
            tabs.setMinimumHeight(need)

    def _set_playlist_tab(self, show: bool) -> None:
        """Show the Playlist tab (and switch to it) or remove it again.

        The playlist lives on its own tab now, like in the original project,
        so it no longer makes the main page taller: the queue keeps its tab
        and each list scrolls inside its own tab. The card object itself is
        never recreated, so its ticks, queued marks and signals all survive.
        """
        tabs = self._body_tabs
        idx = tabs.indexOf(self._playlist_card)
        if show:
            if idx < 0:
                # Between Queue and Options, so the order stays Queue | Playlist | Options.
                tabs.insertTab(1, self._playlist_card, "Playlist")
            tabs.setCurrentWidget(self._playlist_card)
        elif idx >= 0:
            tabs.removeTab(idx)
            tabs.setCurrentIndex(0)

    def eventFilter(self, obj, event) -> bool:  # type: ignore[override]
        if obj is getattr(self, "_url_input", None) and event.type() == QEvent.Type.FocusIn:
            self._autofill_from_clipboard()
        return super().eventFilter(obj, event)

    def _place_items_field(self, in_playlist_card: bool) -> None:
        """The range field sits right above the playlist while it is shown, else on the Advanced tab."""
        if in_playlist_card:
            self._playlist_card.adopt_range_field(self._items_pair)
        else:
            self._more_row.insertWidget(0, self._items_pair)
            self._items_pair.show()

    def _fit_minimum_height(self) -> None:
        """Re-fit wrapping cards and column widths. The page scrolls, so the window is never forced taller."""
        self._fit_pending = False
        self._equalize_option_widths()
        self._fit_card_heights()
        self._fit_option_tabs()

    def _rescale_thumb(self) -> None:
        """Re-scale the fetched thumbnail to the preview label's current size."""
        pix = getattr(self, "_thumb_pixmap", None)
        if pix is None or pix.isNull():
            return
        self._thumb_preview.setPixmap(
            pix.scaled(
                self._thumb_preview.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
        )

    def _apply_compact_mode(self) -> None:
        """Compact the URL card while the window is not maximized; maximized keeps the roomy layout.

        In normal mode the "Video or playlist" label moves next to the field
        (like the slim-strip pairs) and the thumbnail shrinks from 128x72 to
        96x54, freeing ~40px of page height so the page fits without scrolling.
        Maximized windows are untouched.
        """
        if not hasattr(self, "_url_title"):
            return
        compact = not self.isMaximized()
        if compact == self._compact_mode:
            return
        self._compact_mode = compact
        if compact:
            self._url_row.insertWidget(0, self._url_title)
            self._thumb_preview.setFixedSize(96, 54)
        else:
            self._url_lay.insertWidget(0, self._url_title)
            self._thumb_preview.setFixedSize(128, 72)
        self._rescale_thumb()
        if not self._fit_pending:
            self._fit_pending = True
            QTimer.singleShot(0, self._fit_minimum_height)

    def _equalize_option_widths(self) -> None:
        """Give each group of options one common width so wrapped rows line up in tidy columns."""
        for group in getattr(self, "_aligned_groups", ()):
            for w in group:
                w.setMinimumWidth(0)
            width = max(w.sizeHint().width() for w in group)
            for w in group:
                w.setMinimumWidth(width)

    def _build_ui(self) -> None:
        root_w = QWidget()
        root_w.setObjectName("Root")
        # The whole page lives in a scroll area: on a short screen or with a big font nothing is cut off
        # any more, you scroll instead of the window growing past the screen.
        self._page_scroll = QScrollArea()
        self._page_scroll.setObjectName("PageScroll")
        self._page_scroll.setWidgetResizable(True)
        self._page_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._page_scroll.setWidget(root_w)
        # Fixed shell: the scroll area takes the spare room and the progress
        # footer added below stays visible at all times.
        central = QWidget()
        central_lay = QVBoxLayout(central)
        central_lay.setContentsMargins(0, 0, 0, 0)
        central_lay.setSpacing(0)
        central_lay.addWidget(self._page_scroll, 1)
        self.setCentralWidget(central)
        self._wheel_guard = _WheelGuard(self._page_scroll)

        main = QVBoxLayout(root_w)
        # Tight on purpose: the page should fit the window, with the queue
        # table and the playlist list scrolling inside themselves.
        main.setContentsMargins(16, 6, 16, 6)
        main.setSpacing(6)

        # ---- Header + Font Controls + Settings + Updater ----
        hdr = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        t = QLabel("YT Downloader")
        t.setObjectName("Title")
        sub = QLabel("Download videos and playlists with yt-dlp")
        sub.setObjectName("Subtitle")
        sub.setMinimumWidth(0)  # clipped, rather than forcing the window wide, when space is tight
        title_box.addWidget(t)
        title_box.addWidget(sub)
        hdr.addLayout(title_box)
        hdr.addStretch()

        # Counters + toolbar buttons live in a wrapping row: in a narrow window or with a big font
        # they drop onto a second line instead of being squeezed into each other.
        tools_host = QWidget()
        tools = FlowLayout(tools_host, hspacing=8, vspacing=6)

        self._summary_lbl = QLabel()
        self._summary_lbl.setObjectName("Dim")
        tools.addWidget(self._summary_lbl)

        self._font_dec_btn = QPushButton("A-")
        self._font_dec_btn.setObjectName("SmallBtn")
        self._font_dec_btn.setAccessibleName("Decrease font size")
        self._font_dec_btn.setToolTip("Decrease font size")
        self._font_dec_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._font_dec_btn.clicked.connect(lambda: self._step_font_scale(-1))
        tools.addWidget(self._font_dec_btn)

        self._font_lbl = QLabel("100%")
        self._font_lbl.setObjectName("Dim")
        tools.addWidget(self._font_lbl)

        self._font_inc_btn = QPushButton("A+")
        self._font_inc_btn.setObjectName("SmallBtn")
        self._font_inc_btn.setAccessibleName("Increase font size")
        self._font_inc_btn.setToolTip("Increase font size")
        self._font_inc_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._font_inc_btn.clicked.connect(lambda: self._step_font_scale(+1))
        tools.addWidget(self._font_inc_btn)

        self._help_btn = QPushButton("Help")
        self._help_btn.setObjectName("SmallBtn")
        self._help_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._help_btn.clicked.connect(lambda: self._open_help_dialog(0))
        tools.addWidget(self._help_btn)

        self._settings_btn = QPushButton("Settings")
        self._settings_btn.setObjectName("SmallBtn")
        self._settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._settings_btn.clicked.connect(self._open_settings_dialog)
        tools.addWidget(self._settings_btn)

        self._update_btn = QPushButton("Update yt-dlp")
        self._update_btn.setObjectName("SmallBtn")
        self._update_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_btn.clicked.connect(self._start_ytdlp_update)
        tools.addWidget(self._update_btn)
        if getattr(sys, "frozen", False):
            self._update_btn.hide()  # pip self-update is unavailable in a frozen build

        hdr.addWidget(tools_host)

        main.addLayout(hdr)

        # ---- Dependency Warning Banner ----
        self._warn_banner = QFrame()
        self._warn_banner.setObjectName("WarnBanner")
        warn_lay = QHBoxLayout(self._warn_banner)
        warn_lay.setContentsMargins(14, 9, 14, 9)
        warn_lay.setSpacing(10)

        self._warn_lbl = QLabel("")
        self._warn_lbl.setObjectName("WarnText")
        self._warn_lbl.setWordWrap(True)
        warn_lay.addWidget(self._warn_lbl, 1)

        self._banner_install_ff_btn = QPushButton("Install ffmpeg")
        self._banner_install_ff_btn.setObjectName("SmallBtn")
        self._banner_install_ff_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._banner_install_ff_btn.clicked.connect(self._start_ffmpeg_install)
        warn_lay.addWidget(self._banner_install_ff_btn)

        self._banner_install_deno_btn = QPushButton("Install Deno")
        self._banner_install_deno_btn.setObjectName("SmallBtn")
        self._banner_install_deno_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._banner_install_deno_btn.setToolTip(
            "Download Deno, the JavaScript runtime yt-dlp needs for YouTube, into the ./bin folder"
        )
        self._banner_install_deno_btn.clicked.connect(self._start_deno_install)
        self._banner_install_deno_btn.hide()
        warn_lay.addWidget(self._banner_install_deno_btn)

        recheck_btn = QPushButton("Recheck")
        recheck_btn.setObjectName("SmallBtn")
        recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        recheck_btn.clicked.connect(self._check_dependencies_interactive)
        warn_lay.addWidget(recheck_btn)

        self._warn_banner.hide()
        main.addWidget(self._warn_banner)

        # ---- 1. URL Card ----
        url_card = QFrame()
        url_card.setObjectName("Card")
        url_lay = QVBoxLayout(url_card)
        url_lay.setContentsMargins(18, 14, 18, 14)
        url_lay.setSpacing(10)

        url_title = QLabel("Video or playlist")
        url_title.setObjectName("Section")
        url_lay.addWidget(url_title)

        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        # Kept so the compact layout (non-maximized window) can move the title
        # next to the field and move it back when maximized again.
        self._url_title = url_title
        self._url_lay = url_lay
        self._url_row = url_row

        self._url_input = QLineEdit()
        self._url_input.setPlaceholderText("Paste a video, playlist, or album URL")
        self._url_input.setAccessibleName("Media URL")
        self._url_input.installEventFilter(self)
        self._url_input.returnPressed.connect(self._add_download)
        url_row.addWidget(self._url_input, 1)

        self._paste_btn = QPushButton("Paste")
        self._paste_btn.setToolTip("Paste the clipboard URL")
        self._paste_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._paste_btn.clicked.connect(self._paste_url)
        url_row.addWidget(self._paste_btn)

        self._batch_btn = QPushButton("Batch...")
        self._batch_btn.setToolTip("Add several URLs at once")
        self._batch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._batch_btn.clicked.connect(self._open_batch_import)
        url_row.addWidget(self._batch_btn)

        self._fetch_btn = QPushButton("Fetch Info")
        self._fetch_btn.setToolTip("Load title, qualities, subtitles, and playlist items")
        self._fetch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fetch_btn.clicked.connect(self._fetch_info)
        url_row.addWidget(self._fetch_btn)

        self._add_btn = QPushButton("Download")
        self._add_btn.setToolTip("Add this URL to the download queue")
        self._add_btn.setObjectName("Primary")
        self._add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_btn.clicked.connect(self._add_download)
        url_row.addWidget(self._add_btn)

        url_lay.addLayout(url_row)

        info_preview_row = QHBoxLayout()
        info_preview_row.setSpacing(10)

        self._thumb_preview = QLabel()
        self._thumb_preview.setFixedSize(128, 72)
        self._thumb_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._thumb_preview.setObjectName("ThumbPreview")
        self._thumb_preview.hide()
        info_preview_row.addWidget(self._thumb_preview)

        self._info_banner = QLabel()
        self._info_banner.setObjectName("InfoBanner")
        self._info_banner.setWordWrap(True)
        self._say("Ready — paste a link, then fetch info or start the download.")
        info_preview_row.addWidget(self._info_banner, 1)
        url_lay.addLayout(info_preview_row)

        self._ff_main_bar = QProgressBar()
        self._ff_main_bar.setRange(0, 100)
        self._ff_main_bar.setValue(0)
        self._ff_main_bar.setTextVisible(True)
        self._ff_main_bar.setFixedHeight(16)
        self._ff_main_bar.hide()
        url_lay.addWidget(self._ff_main_bar)

        main.addWidget(url_card)

        # ---- 2. Options Card ----
        opt_card = QFrame()
        opt_card.setObjectName("Card")
        # Two tabs (everyday options | advanced options): the panel stays short, so the page does not
        # need to scroll and every option is one click away.
        card_lay = QVBoxLayout(opt_card)
        card_lay.setContentsMargins(10, 8, 10, 10)
        self._opt_tabs = QTabWidget()
        card_lay.addWidget(self._opt_tabs)
        opt_left = QWidget()
        opt_lay = QVBoxLayout(opt_left)
        opt_lay.setContentsMargins(12, 12, 12, 10)
        opt_lay.setSpacing(10)
        opt_right = QWidget()
        more_lay = QVBoxLayout(opt_right)
        more_lay.setContentsMargins(12, 12, 12, 10)
        more_lay.setSpacing(10)
        self._opt_tabs.addTab(opt_left, "Basic")
        self._opt_tabs.addTab(opt_right, "Advanced")

        # Save to + Windows drives share one grid so their labels and fields line up.
        dir_grid = QGridLayout()
        dir_grid.setHorizontalSpacing(10)
        dir_grid.setVerticalSpacing(8)
        save_lbl = QLabel("Save to:")
        dir_grid.addWidget(save_lbl, 0, 0)

        self._dir_input = QLineEdit(str(self._settings.get("output_dir", DEFAULT_OUTPUT_DIR)))
        self._dir_input.editingFinished.connect(self._persist_settings)
        dir_grid.addWidget(self._dir_input, 0, 1)

        browse_btn = QPushButton("Browse...")
        browse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        browse_btn.clicked.connect(lambda: self._browse_folder())
        dir_grid.addWidget(browse_btn, 0, 2)

        open_btn = QPushButton("Open Folder")
        open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_btn.clicked.connect(lambda: open_folder(self._dir_input.text().strip()))
        dir_grid.addWidget(open_btn, 0, 3)
        dir_grid.setColumnStretch(1, 1)
        label_col = [save_lbl]

        wsl_drives = detect_wsl_drives()
        if wsl_drives:
            lbl = QLabel("Windows Drives:")
            lbl.setObjectName("Dim")
            label_col.append(lbl)
            dir_grid.addWidget(lbl, 1, 0)
            drv_host = QWidget()
            drv_row = FlowLayout(drv_host, hspacing=8, vspacing=6)
            for drv_name, drv_path in wsl_drives:
                btn = QPushButton(drv_name)
                btn.setObjectName("SmallBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, p=str(drv_path): self._browse_folder(p))
                drv_row.addWidget(btn)
            dir_grid.addWidget(drv_host, 1, 1, 1, 3)
        opt_lay.addLayout(dir_grid)

        # Per-download choices stay visible in a slim strip under the URL card;
        # everything else lives on the Options tab.
        strip_card = QFrame()
        strip_card.setObjectName("Card")
        strip_lay = FlowLayout(strip_card, hspacing=14, vspacing=8)
        strip_lay.setContentsMargins(12, 8, 12, 8)
        self._strip_card = strip_card

        # Label + field pairs flow onto the next line together when the row is too narrow.
        mid_row = FlowLayout(hspacing=14, vspacing=8)

        self._quality_cb = AutoCloseComboBox()
        self._quality_cb.setMinimumWidth(195)
        strip_lay.addWidget(self._pair(QLabel("Quality:"), self._quality_cb))

        self._format_cb = AutoCloseComboBox()
        # Narrow on purpose: the popup widens to fit its longest item on its own.
        self._format_cb.setMinimumWidth(230)
        self._format_cb.addItem("Auto (use Quality)", None)
        strip_lay.addWidget(self._pair(QLabel("Format:"), self._format_cb))

        self._audio_fmt_cb = AutoCloseComboBox()
        self._audio_fmt_cb.addItems(["mp3", "m4a", "opus"])
        saved_fmt = str(self._settings.get("audio_format", "mp3")).lower()
        if saved_fmt in ("mp3", "m4a", "opus"):
            self._audio_fmt_cb.setCurrentText(saved_fmt)
        self._audio_fmt_cb.setMinimumWidth(120)
        self._audio_fmt_cb.currentTextChanged.connect(lambda _t: self._persist_settings())
        strip_lay.addWidget(self._pair(QLabel("Audio Format:"), self._audio_fmt_cb))

        self._workers_spin = QSpinBox()
        self._workers_spin.setRange(1, 8)
        self._workers_spin.setValue(max(1, min(8, int(self._settings.get("workers", 3)))))
        self._workers_spin.setMinimumWidth(78)
        self._workers_spin.valueChanged.connect(self._apply_workers)
        for w in (self._quality_cb, self._format_cb, self._audio_fmt_cb, self._workers_spin):
            w.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            w.installEventFilter(self._wheel_guard)
        mid_row.addWidget(self._pair(QLabel("Parallel:"), self._workers_spin))

        opt_lay.addLayout(mid_row)

        chk_row = FlowLayout(hspacing=20, vspacing=8)

        self._audio_chk = QCheckBox("Audio Only")
        self._audio_chk.setChecked(bool(self._settings.get("audio_only", False)))
        self._audio_chk.toggled.connect(self._on_audio_toggled)
        strip_lay.addWidget(self._audio_chk)

        self._playlist_chk = QCheckBox("Treat as Playlist")
        strip_lay.addWidget(self._playlist_chk)

        self._add_paused_cb = QCheckBox("Add paused")
        self._add_paused_cb.setChecked(bool(self._settings.get("add_paused", False)))
        self._add_paused_cb.setToolTip(
            "Add new downloads paused (On hold) — start them later with Start"
        )
        self._add_paused_cb.toggled.connect(lambda _on: self._persist_settings())
        strip_lay.addWidget(self._add_paused_cb)

        self._schedule_btn = QPushButton("Schedule...")
        self._schedule_btn.setObjectName("SmallBtn")
        self._schedule_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._schedule_btn.setToolTip(
            "Schedule the next download: start once at a date/time, or only inside a daily window. "
            "The app must stay open or minimized."
        )
        self._schedule_btn.clicked.connect(self._choose_pending_schedule)
        strip_lay.addWidget(self._schedule_btn)

        self._thumb_chk = QCheckBox("Save Thumbnail (.jpg)")
        self._thumb_chk.setChecked(bool(self._settings.get("save_thumbnail", True)))
        self._thumb_chk.toggled.connect(lambda _on: self._persist_settings())
        chk_row.addWidget(self._thumb_chk)

        self._embed_chk = QCheckBox("Embed Thumbnail")
        self._embed_chk.setChecked(bool(self._settings.get("embed_thumbnail", False)))
        self._embed_chk.toggled.connect(lambda _on: self._persist_settings())
        chk_row.addWidget(self._embed_chk)

        opt_lay.addLayout(chk_row)

        # The strip goes right under the URL card, above the tabs.
        main.insertWidget(3, strip_card)

        # Less-used options live on the second tab.
        # One row that never wraps: the fields shrink with the window instead.
        more_row = QHBoxLayout()
        more_row.setSpacing(14)
        self._items_input = QLineEdit()
        self._items_input.setPlaceholderText("e.g. 1-5,8")
        self._items_input.setMaximumWidth(130)
        self._items_input.setMinimumWidth(60)
        self._items_input.textChanged.connect(self._on_items_text_edited)
        items_pair = self._pair(QLabel("Playlist Items:"), self._items_input)
        more_row.addWidget(items_pair)
        self._items_pair = items_pair
        self._more_row = more_row

        self._custom_name_input = QLineEdit()
        self._custom_name_input.setPlaceholderText("Optional (single video)")
        self._custom_name_input.setMinimumWidth(80)
        name_pair = self._pair(QLabel("Custom Name:"), self._custom_name_input)
        more_row.addWidget(name_pair, 1)
        more_lay.addLayout(more_row)

        trim_host = QWidget()
        trim_row = QHBoxLayout(trim_host)
        trim_row.setContentsMargins(0, 0, 0, 0)
        trim_row.setSpacing(8)
        trim_lbl = QLabel("Trim / Clip (Optional):")
        trim_lbl.setObjectName("Dim")
        trim_row.addWidget(trim_lbl)

        self._clip_start_input = QLineEdit()
        self._clip_start_input.setPlaceholderText("Start (e.g. 00:30)")
        self._clip_start_input.setMaximumWidth(135)
        self._clip_start_input.setMinimumWidth(70)
        trim_row.addWidget(self._clip_start_input)

        dash_lbl = QLabel("to")
        dash_lbl.setObjectName("Dim")
        trim_row.addWidget(dash_lbl)

        self._clip_end_input = QLineEdit()
        self._clip_end_input.setPlaceholderText("End (e.g. 02:15)")
        self._clip_end_input.setMaximumWidth(135)
        self._clip_end_input.setMinimumWidth(70)
        trim_row.addWidget(self._clip_end_input)

        self._clear_trim_btn = QPushButton("Clear Trim")
        self._clear_trim_btn.setObjectName("SmallBtn")
        self._clear_trim_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._clear_trim_btn.clicked.connect(self._clear_trim)
        trim_row.addWidget(self._clear_trim_btn)
        more_row.addWidget(trim_host)

        chk2_row = FlowLayout(hspacing=20, vspacing=8)

        self._sub_en_chk = QCheckBox("Sub (EN)")
        self._sub_en_chk.setChecked(bool(self._settings.get("subtitles_en", False)))
        self._sub_en_chk.toggled.connect(lambda _on: self._persist_settings())
        chk2_row.addWidget(self._sub_en_chk)

        self._sub_fa_chk = QCheckBox("Sub (FA)")
        self._sub_fa_chk.setChecked(bool(self._settings.get("subtitles_fa", False)))
        self._sub_fa_chk.toggled.connect(lambda _on: self._persist_settings())
        chk2_row.addWidget(self._sub_fa_chk)

        self._sb_chk = QCheckBox("SponsorBlock")
        self._sb_chk.setToolTip("Auto-remove sponsor, intro, and outro segments")
        self._sb_chk.setChecked(bool(self._settings.get("sponsorblock_remove", False)))
        self._sb_chk.toggled.connect(lambda _on: self._persist_settings())
        chk2_row.addWidget(self._sb_chk)

        more_lay.addLayout(chk2_row)
        opt_lay.addStretch(1)
        more_lay.addStretch(1)
        self._fit_cards = [url_card]
        # Same-width cells make wrapped rows line up in columns instead of ragged edges.
        self._aligned_groups = [
            label_col,
            [
                self._thumb_chk,
                self._embed_chk,
                self._sub_en_chk,
                self._sub_fa_chk,
                self._sb_chk,
            ],
        ]

        # ---- 2b. Interactive Playlist Items Card ----
        self._playlist_card = PlaylistSelectorCard()
        self._playlist_card.selection_changed.connect(self._on_playlist_selection_changed)
        self._playlist_card.export_status.connect(self._say_raw)
        self._playlist_card.queue_selected_requested.connect(self._add_download)
        self._playlist_card.close_requested.connect(self._close_playlist)
        self._playlist_card.hide()

        # ---- 3. Download Queue ----
        queue_card = QFrame()
        queue_card.setObjectName("Card")
        q_lay = QVBoxLayout(queue_card)
        q_lay.setContentsMargins(14, 12, 14, 12)
        q_lay.setSpacing(10)

        q_hdr = QHBoxLayout()
        q_title = QLabel("Download Queue")
        q_title.setObjectName("SectionTitle")
        q_hdr.addWidget(q_title)
        q_hdr.addStretch()

        q_host = QWidget()
        q_btns = FlowLayout(q_host, hspacing=8, vspacing=6)

        self._output_btn = QPushButton("Output")
        self._output_btn.setObjectName("SmallBtn")
        self._output_btn.setCheckable(True)
        self._output_btn.setToolTip("Switch between the queue table and the yt-dlp output of the selected download")
        self._output_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._output_btn.toggled.connect(self._toggle_output)
        q_btns.addWidget(self._output_btn)

        pause_all_btn = QPushButton("Pause All")
        pause_all_btn.setObjectName("SmallBtn")
        pause_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        pause_all_btn.clicked.connect(lambda: self._queue.pause_all())
        q_btns.addWidget(pause_all_btn)

        resume_all_btn = QPushButton("Resume All")
        resume_all_btn.setObjectName("SmallBtn")
        resume_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        resume_all_btn.clicked.connect(lambda: self._queue.resume_all())
        q_btns.addWidget(resume_all_btn)

        retry_failed_btn = QPushButton("Retry Failed")
        retry_failed_btn.setObjectName("SmallBtn")
        retry_failed_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        retry_failed_btn.clicked.connect(self._retry_failed)
        q_btns.addWidget(retry_failed_btn)

        cancel_all_btn = QPushButton("Cancel All")
        cancel_all_btn.setObjectName("SmallBtn")
        cancel_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        cancel_all_btn.clicked.connect(lambda: self._queue.cancel_all())
        q_btns.addWidget(cancel_all_btn)

        clear_btn = QPushButton("Clear Finished")
        clear_btn.setObjectName("SmallBtn")
        clear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_btn.clicked.connect(self._clear_finished)
        q_btns.addWidget(clear_btn)

        q_hdr.addWidget(q_host)
        q_lay.addLayout(q_hdr)

        self._queue_table = QueueTable()
        # Short on purpose (~3 rows): the table scrolls inside itself instead
        # of pushing the page taller.
        self._queue_table.setMinimumHeight(100)
        self._queue_table.pause_requested.connect(self._pause_job)
        self._queue_table.resume_requested.connect(self._resume_job)
        self._queue_table.cancel_requested.connect(self._cancel_job)
        self._queue_table.retry_requested.connect(self._retry_job)
        self._queue_table.selection_changed.connect(self._refresh_details)
        self._queue_table.remove_requested.connect(self._remove_jobs)
        self._queue_table.rename_requested.connect(self._rename_job)
        self._queue_table.options_requested.connect(self._edit_job_options)
        self._queue_table.split_requested.connect(self._split_playlist)
        self._queue_table.hold_requested.connect(self._hold_job)
        self._queue_table.release_requested.connect(self._release_job)
        self._queue_table.schedule_requested.connect(self._schedule_job)
        self._queue_table.start_now_requested.connect(self._start_now_job)
        self._queue_table.cancel_schedule_requested.connect(self._cancel_schedule_job)
        self._queue_table.output_requested.connect(lambda: self._output_btn.setChecked(True))

        # The yt-dlp output of the selected (or running) download, shown in place of the table.
        self._output_view = QPlainTextEdit()
        self._output_view.setObjectName("Output")
        self._output_view.setReadOnly(True)
        self._output_view.setMaximumBlockCount(1000)
        self._output_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self._output_view.setPlaceholderText("Select a download to see its yt-dlp output here.")
        self._output_key: tuple[int, int] = (0, 0)  # (job id, lines already shown)
        self._queue_stack = QStackedWidget()
        self._queue_stack.addWidget(self._queue_table)
        self._queue_stack.addWidget(self._output_view)
        q_lay.addWidget(self._queue_stack, 1)

        # Buttons for whatever is selected in the table (the same actions as the right-click menu).
        self._action_bar = JobActionBar(self._queue_table)
        q_lay.addWidget(self._action_bar)

        self._output_timer = QTimer(self)
        self._output_timer.setInterval(400)
        self._output_timer.timeout.connect(self._refresh_output)

        # Details of the selected download (or the one running): playlist position, speed, folder, error.
        self._details_lbl = QLabel()
        self._details_lbl.setObjectName("Details")
        self._details_lbl.setWordWrap(True)
        self._details_lbl.setMinimumWidth(0)
        q_lay.addWidget(self._details_lbl)

        self._queue_card = queue_card
        # Queue, playlist and options live on separate tabs: the playlist and
        # the options no longer stretch the main page, and each list scrolls
        # inside its own tab. The Playlist tab only exists while a playlist
        # is loaded; Options is always there, last.
        self._body_tabs = _FlexibleTabs()
        self._body_tabs.addTab(queue_card, "Queue")
        self._body_tabs.addTab(opt_card, "Options")
        self._opt_card = opt_card
        main.addWidget(self._body_tabs, 1)

        # ---- 4. Fixed footer: overall progress + what to do when finished ----
        # It lives under the scroll area, so it stays visible on short windows.
        self._overall_bar = QProgressBar()
        self._overall_bar.setObjectName("OverallBar")
        self._overall_bar.setRange(0, 100)
        self._overall_bar.setFormat("No downloads")

        after_lbl = QLabel("When finished:")
        after_lbl.setObjectName("Dim")
        self._after_cb = QComboBox()
        self._after_cb.setMinimumWidth(130)
        self._after_cb.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._after_cb.installEventFilter(self._wheel_guard)
        for act in power.available_actions():
            self._after_cb.addItem(power.LABELS[act], act)
        self._after_cb.setToolTip(
            "What to do when every download has finished. Not remembered between runs."
        )
        self._after_cb.currentIndexChanged.connect(lambda _i: self._on_after_changed())
        footer = QWidget()
        footer_lay = QHBoxLayout(footer)
        footer_lay.setContentsMargins(16, 8, 16, 10)
        footer_lay.setSpacing(10)
        footer_lay.addWidget(self._overall_bar, 1)
        footer_lay.addWidget(self._pair(after_lbl, self._after_cb))
        central_lay.addWidget(footer)

    # ---- Appearance, Settings Dialog & Persistence ----
    def _step_font_scale(self, delta: int) -> None:
        new_scale = max(-2, min(6, self._font_scale + delta))
        self._apply_appearance(self._theme, new_scale, persist=True)

    def _apply_appearance(self, theme: str, scale: int, persist: bool = True) -> None:
        self._theme = normalize_theme(theme)
        self._font_scale = max(-2, min(6, int(scale)))
        app = QApplication.instance()
        if app is not None:
            app.setProperty("ytdl_theme", self._theme)
            app.setStyleSheet(build_stylesheet(self._font_scale, self._theme))
        if hasattr(self, "_queue_table"):
            self._queue_table.set_theme(self._theme)
        pct = 100 + self._font_scale * 8
        self._font_lbl.setText(f"{pct}%")
        QTimer.singleShot(0, self._fit_minimum_height)  # wrapped rows change height with the font
        if persist:
            self._persist_settings()

    def _open_help_dialog(self, initial_tab: int = 0) -> None:
        parent = self._active_settings_dlg or self
        dlg = HelpDialog(parent, initial_tab=initial_tab)
        dlg.exec()

    @staticmethod
    def _pair(label: QLabel, field: QWidget) -> QWidget:
        """A label with its field, kept together as one unit inside a wrapping row."""
        host = QWidget()
        lay = QHBoxLayout(host)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(label)
        lay.addWidget(field)
        return host

    def _say(self, text: str, **fields: object) -> None:
        """Show a message in the info banner; `{name}` placeholders are filled from `fields`."""
        self._info_banner.setText(text.format(**fields))

    def _say_raw(self, text: str) -> None:
        """Show an already-formatted message in the info banner."""
        self._info_banner.setText(text)

    def _apply_tooltips(self) -> None:
        mapping = [
            (self._url_input, "url_input"),
            (self._paste_btn, "paste_btn"),
            (self._batch_btn, "batch_btn"),
            (self._fetch_btn, "fetch_btn"),
            (self._add_btn, "add_btn"),
            (self._help_btn, "help_btn"),
            (self._settings_btn, "settings_btn"),
            (self._update_btn, "update_btn"),
            (self._quality_cb, "quality_cb"),
            (self._format_cb, "format_cb"),
            (self._schedule_btn, "schedule_btn"),
            (self._audio_fmt_cb, "audio_fmt_cb"),
            (self._items_input, "items_input"),
            (self._workers_spin, "workers_spin"),
            (self._custom_name_input, "custom_name"),
            (self._audio_chk, "audio_chk"),
            (self._playlist_chk, "playlist_chk"),
            (self._thumb_chk, "thumb_chk"),
            (self._embed_chk, "embed_chk"),
            (self._sub_en_chk, "sub_en_chk"),
            (self._sub_fa_chk, "sub_fa_chk"),
            (self._sb_chk, "sb_chk"),
            (self._clip_start_input, "clip_start"),
            (self._clip_end_input, "clip_end"),
            (self._clear_trim_btn, "clear_trim"),
            (self._font_dec_btn, "font_dec"),
            (self._font_inc_btn, "font_inc"),
        ]
        for widget, key in mapping:
            widget.setToolTip(help_content.get_tooltip(key))

    def _open_settings_dialog(self) -> None:
        prev_theme = self._theme
        prev_scale = self._font_scale
        dlg = SettingsDialog(
            self,
            {
                **self._settings,
                "theme": self._theme,
                "font_scale": self._font_scale,
                "output_dir": self._dir_input.text().strip() or DEFAULT_OUTPUT_DIR,
                "workers": int(self._workers_spin.value()),
                "audio_format": self._audio_fmt_cb.currentText().lower(),
                "save_thumbnail": bool(self._thumb_chk.isChecked()),
                "embed_thumbnail": bool(self._embed_chk.isChecked()),
                "subtitles_en": bool(self._sub_en_chk.isChecked()),
                "subtitles_fa": bool(self._sub_fa_chk.isChecked()),
                "continuedl": bool(self._settings.get("continuedl", True)),
                "retries": int(self._settings.get("retries", 10)),
                "fragment_retries": int(self._settings.get("fragment_retries", 10)),
                "sponsorblock_remove": bool(self._sb_chk.isChecked()),
            },
            on_live_preview=lambda th, sc: self._apply_appearance(th, sc, persist=False),
        )
        self._active_settings_dlg = dlg
        if self._installing_ffmpeg:
            dlg.set_tool_busy(True, "Installing...")
            dlg.set_tool_status(self._info_banner.text())
            dlg.set_tool_progress(True, None)

        dlg.update_requested.connect(self._start_ytdlp_update)
        dlg.recheck_requested.connect(self._check_dependencies_interactive)
        dlg.install_ffmpeg_requested.connect(self._start_ffmpeg_install)
        dlg.install_deno_requested.connect(self._start_deno_install)
        dlg.help_requested.connect(self._open_help_dialog)

        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
        finally:
            self._active_settings_dlg = None

        if accepted:
            vals = dlg.values()
            self._dir_input.setText(vals["output_dir"])
            self._audio_fmt_cb.setCurrentText(vals["audio_format"])
            self._thumb_chk.setChecked(vals["save_thumbnail"])
            self._embed_chk.setChecked(vals["embed_thumbnail"])
            self._sub_en_chk.setChecked(vals["subtitles_en"])
            self._sub_fa_chk.setChecked(vals["subtitles_fa"])
            for key in _DIALOG_ONLY_KEYS:
                self._settings[key] = vals[key]
            if vals.get("clear_archive"):
                try:
                    clear_archive_file(vals["archive_file"])
                except OSError as exc:
                    QMessageBox.warning(self, "Error", f"Could not clear archive:\n{exc}")
            ytcore.set_custom_ffmpeg_path(str(vals["ffmpeg_path"]))
            self._fetch_pool.shutdown(wait=False, cancel_futures=False)
            self._fetch_pool = ThreadPoolExecutor(
                max_workers=max(1, min(6, int(vals["fetch_workers"]))), thread_name_prefix="ytdl-info"
            )
            self._run_dependency_check()
            self._settings["sponsorblock_remove"] = vals["sponsorblock_remove"]
            self._sb_chk.setChecked(vals["sponsorblock_remove"])
            if int(self._workers_spin.value()) != vals["workers"]:
                self._workers_spin.setValue(vals["workers"])
            self._apply_appearance(vals["theme"], vals["font_scale"], persist=True)
        else:
            self._apply_appearance(prev_theme, prev_scale, persist=False)

    def _persist_settings(self) -> None:
        data = dict(self._settings)
        data.update(
            {
                "theme": self._theme,
                "output_dir": self._dir_input.text().strip() or DEFAULT_OUTPUT_DIR,
                "workers": int(self._workers_spin.value()),
                "font_scale": int(self._font_scale),
                "audio_only": bool(self._audio_chk.isChecked()),
                "add_paused": bool(self._add_paused_cb.isChecked()),
                "audio_format": self._audio_fmt_cb.currentText(),
                "save_thumbnail": bool(self._thumb_chk.isChecked()),
                "embed_thumbnail": bool(self._embed_chk.isChecked()),
                "subtitles_en": bool(self._sub_en_chk.isChecked()),
                "subtitles_fa": bool(self._sub_fa_chk.isChecked()),
                "sponsorblock_remove": bool(self._sb_chk.isChecked()),
            }
        )
        self._settings = validate_settings(data)
        save_settings(self._settings)

    # ---- Dependency Check & yt-dlp Updater ----
    def _run_dependency_check(self) -> ytcore.DependencyStatus:
        status = ytcore.check_dependencies()
        self._dep_status = status
        self._banner_install_ff_btn.setVisible(
            not status.ffmpeg_available or not status.ffprobe_available
        )
        self._banner_install_deno_btn.setVisible(not status.js_runtime_available)
        if status.warnings:
            self._warn_lbl.setText("  |  ".join(w for w in status.warnings))
            self._warn_banner.show()
        else:
            self._warn_banner.hide()
        return status

    def _check_dependencies_interactive(self) -> None:
        status = self._run_dependency_check()
        ff_line = (
            f"ffmpeg: Found ({status.ffmpeg_path})"
            if status.ffmpeg_available
            else "ffmpeg: NOT FOUND (click 'Install ffmpeg' to install locally in ./bin)"
        )
        yt_line = f"yt-dlp: v{status.yt_dlp_version}"
        js_line = (
            f"JavaScript runtime: {status.js_runtime}"
            if status.js_runtime_available
            else "JavaScript runtime: NOT FOUND (click 'Install Deno' in the warning banner)"
        )
        warnings = [w for w in status.warnings]
        summary = f"{ff_line}\n{yt_line}\n{js_line}"
        if warnings:
            summary += "\n\n" + "Warnings:" + "\n• " + "\n• ".join(warnings)
        else:
            summary += "\n\n" + "All dependencies are ready!"

        if warnings:
            self._say("Dependency check: {n} warning(s) found.", n=len(warnings))
        else:
            self._say("Dependencies OK — yt-dlp v{v} | ffmpeg ready", v=status.yt_dlp_version)
        parent = self._active_settings_dlg or self
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_tool_status(
                "All dependencies ready." if not warnings else " | ".join(warnings)
            )
        title = "Dependency Check"
        if warnings:
            QMessageBox.warning(parent, title, summary)
        else:
            QMessageBox.information(parent, title, summary)

    def _start_ffmpeg_install(self) -> None:
        if self._installing_ffmpeg or self._installing_deno:
            return
        self._installing_ffmpeg = True
        self._banner_install_ff_btn.setEnabled(False)
        self._banner_install_ff_btn.setText("Installing...")
        self._say("Connecting to GitHub for ffmpeg download...")
        self._ff_main_bar.setRange(0, 0)
        self._ff_main_bar.show()

        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_tool_busy(True, "Installing...")
            self._active_settings_dlg.set_tool_status("Connecting to GitHub for ffmpeg download...")
            self._active_settings_dlg.set_tool_progress(True, None)

        def worker() -> None:
            ok, msg = ytcore.install_ffmpeg_local(
                on_status=self.ffmpeg_install_status.emit,
                on_progress=self.ffmpeg_install_progress.emit,
                timeout=30,
                proxy=str(self._settings.get("proxy", "")),
            )
            self.ffmpeg_install_finished.emit(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_ffmpeg_status(self, text: str) -> None:
        shown = text
        self._say_raw(shown)
        if "Extracting" in text:
            self._ff_main_bar.setRange(0, 0)
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_tool_status(shown)
            if "Extracting" in text:
                self._active_settings_dlg.set_tool_progress(True, None)

    def _on_ffmpeg_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = int(min(100, (downloaded / total) * 100))
            msg = f"Downloading ffmpeg... {pct}% ({human_size(downloaded)} / {human_size(total)})"
            self._ff_main_bar.setRange(0, 100)
            self._ff_main_bar.setValue(pct)
            self._say_raw(msg)
            if self._active_settings_dlg is not None:
                self._active_settings_dlg.set_tool_status(msg)
                self._active_settings_dlg.set_tool_progress(True, pct)
        else:
            msg = f"Downloading ffmpeg... ({human_size(downloaded)})"
            self._ff_main_bar.setRange(0, 0)
            self._say_raw(msg)
            if self._active_settings_dlg is not None:
                self._active_settings_dlg.set_tool_status(msg)
                self._active_settings_dlg.set_tool_progress(True, None)

    def _on_ffmpeg_finished(self, ok: bool, msg: str) -> None:
        self._installing_ffmpeg = False
        self._banner_install_ff_btn.setEnabled(True)
        self._banner_install_ff_btn.setText("Install ffmpeg")
        self._ff_main_bar.hide()
        self._run_dependency_check()

        parent = self._active_settings_dlg or self
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_tool_busy(False, "Install ffmpeg")
            self._active_settings_dlg.set_tool_progress(False)
            self._active_settings_dlg.set_tool_status(
                f"ffmpeg installed locally: {msg}" if ok else f"Install failed: {msg}"
            )

        if ok:
            self._say("ffmpeg installed locally: {msg}", msg=msg)
            QMessageBox.information(
                parent, "ffmpeg Installed", f"ffmpeg is ready locally at:\n{msg}"
            )
        else:
            self._say("ffmpeg installation failed: {msg}", msg=msg)
            QMessageBox.warning(
                parent, "ffmpeg Install Failed", f"Could not install ffmpeg:\n{msg}"
            )

    # ---- Deno (JavaScript runtime) installer: same flow as ffmpeg, on the banner's progress bar ----
    def _start_deno_install(self) -> None:
        if self._installing_deno or self._installing_ffmpeg:
            return
        self._installing_deno = True
        self._banner_install_deno_btn.setEnabled(False)
        self._banner_install_deno_btn.setText("Installing...")
        self._say("Connecting to GitHub for Deno download...")
        self._ff_main_bar.setRange(0, 0)
        self._ff_main_bar.show()
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_deno_busy(True)
            self._active_settings_dlg.set_tool_status("Connecting to GitHub for Deno download...")
            self._active_settings_dlg.set_tool_progress(True, None)

        def worker() -> None:
            ok, msg = ytcore.install_deno_local(
                on_status=self.deno_install_status.emit,
                on_progress=self.deno_install_progress.emit,
                timeout=30,
                proxy=str(self._settings.get("proxy", "")),
            )
            self.deno_install_finished.emit(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_deno_status(self, text: str) -> None:
        self._say_raw(text)
        if "Extracting" in text or "Verifying" in text:
            self._ff_main_bar.setRange(0, 0)
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_tool_status(text)
            self._active_settings_dlg.set_tool_progress(True, None)

    def _on_deno_progress(self, downloaded: int, total: int) -> None:
        if total > 0:
            pct = int(min(100, (downloaded / total) * 100))
            self._ff_main_bar.setRange(0, 100)
            self._ff_main_bar.setValue(pct)
            msg = f"Downloading Deno... {pct}% ({human_size(downloaded)} / {human_size(total)})"
            self._say_raw(msg)
            if self._active_settings_dlg is not None:
                self._active_settings_dlg.set_tool_status(msg)
                self._active_settings_dlg.set_tool_progress(True, pct)
        else:
            self._ff_main_bar.setRange(0, 0)
            msg = f"Downloading Deno... ({human_size(downloaded)})"
            self._say_raw(msg)
            if self._active_settings_dlg is not None:
                self._active_settings_dlg.set_tool_status(msg)
                self._active_settings_dlg.set_tool_progress(True, None)

    def _on_deno_finished(self, ok: bool, msg: str) -> None:
        self._installing_deno = False
        self._banner_install_deno_btn.setEnabled(True)
        self._banner_install_deno_btn.setText("Install Deno")
        self._ff_main_bar.hide()
        self._run_dependency_check()
        parent = self._active_settings_dlg or self
        if self._active_settings_dlg is not None:
            self._active_settings_dlg.set_deno_busy(False)
            self._active_settings_dlg.set_tool_progress(False)
            self._active_settings_dlg.set_tool_status(
                f"Deno installed locally: {msg}" if ok else f"Deno install failed: {msg}"
            )
        if ok:
            self._say("Deno installed locally: {msg}", msg=msg)
            QMessageBox.information(parent, "Deno Installed", f"Deno is ready locally at:\n{msg}")
        else:
            self._say("Deno installation failed: {msg}", msg=msg)
            QMessageBox.warning(parent, "Deno Install Failed", f"Could not install Deno:\n{msg}")

    def _start_ytdlp_update(self) -> None:
        if self._updating_ytdlp:
            return
        self._updating_ytdlp = True
        self._update_btn.setEnabled(False)
        self._update_btn.setText("Updating...")
        current_version = self._dep_status.yt_dlp_version if self._dep_status else "unknown"
        self._say("Updating yt-dlp (current: {v})...", v=current_version)

        def worker() -> None:
            ok, msg = ytcore.update_yt_dlp()
            self.update_finished.emit(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_finished(self, ok: bool, msg: str) -> None:
        self._updating_ytdlp = False
        self._update_btn.setEnabled(True)
        self._update_btn.setText("Update yt-dlp")
        self._run_dependency_check()
        if ok:
            self._say("yt-dlp updated ({msg}) — restart GUI if a newer extractor is loaded.", msg=msg)
            ans = QMessageBox.question(
                self,
                "Update Complete",
                f"yt-dlp upgraded successfully.\n{msg}\n\nRestart now to use the new version?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans == QMessageBox.StandardButton.Yes:
                self._restart_app()
        else:
            self._say("yt-dlp update failed: {msg}", msg=msg)
            QMessageBox.warning(self, "Update Failed", f"Could not update yt-dlp:\n{msg}")

    def _restart_app(self) -> None:
        """Close (with the usual 'active downloads' question) and, if we did close, start a new instance."""
        self.close()
        if not self.isVisible():
            QProcess.startDetached(sys.executable, sys.argv)

    # ---- Helpers ----
    def _reset_qualities(self) -> None:
        self._quality_cb.clear()
        for label, height in (
            ("Best Available", None),
            ("2160p (4K)", 2160),
            ("1440p (2K)", 1440),
            ("1080p (Full HD)", 1080),
            ("720p (HD)", 720),
            ("480p", 480),
            ("360p", 360),
        ):
            self._quality_cb.addItem(label, height)  # the max height travels as item data
        self._format_cb.clear()
        self._format_cb.addItem("Auto (use Quality)", None)

    def _select_quality(self, height: int | None) -> None:
        """Re-select a max height (if the list offers it) after the list was rebuilt."""
        if height is None:
            return
        idx = self._quality_cb.findData(height)
        if idx >= 0:
            self._quality_cb.setCurrentIndex(idx)

    def _sync_audio_widgets(self, on: bool) -> None:
        self._quality_cb.setEnabled(not on)
        self._format_cb.setEnabled(not on)
        # The audio format stays selectable so it can be chosen before ticking Audio Only; it is only
        # applied to the download when Audio Only is on.

    def _on_audio_toggled(self, on: bool) -> None:
        self._sync_audio_widgets(on)
        self._persist_settings()

    def _paste_url(self) -> None:
        txt = QApplication.clipboard().text().strip()
        if txt:
            self._url_input.setText(txt)

    def _browse_folder(self, start_override: str = "") -> None:
        start_dir = start_override or self._dir_input.text().strip()
        if not start_dir or not Path(start_dir).exists():
            start_dir = "/mnt" if Path("/mnt/c").is_dir() else str(Path.home())

        dlg = QFileDialog(self, "Select Download Folder", start_dir)
        dlg.setFileMode(QFileDialog.FileMode.Directory)
        dlg.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dlg.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        # The app stylesheet gives every QLineEdit 8px vertical padding, which
        # is taller than a file-list row: the "New Folder" rename editor was
        # clipped so the typed name showed only half. Shrink the editor here
        # so it fits inside the row (widget stylesheet wins over the app one).
        dlg.setStyleSheet("QLineEdit { padding: 2px 6px; }")

        urls = [QUrl.fromLocalFile(str(Path.home()))]
        for _, drv_path in detect_wsl_drives():
            urls.append(QUrl.fromLocalFile(str(drv_path)))
        dlg.setSidebarUrls(urls)

        if dlg.exec():
            selected = dlg.selectedFiles()
            if selected:
                self._dir_input.setText(selected[0])
                self._persist_settings()

    def _queue_is_idle(self) -> bool:
        c = self._queue.counts()
        return c[JobStatus.RUNNING] == 0 and c[JobStatus.PENDING] == 0

    def _rebuild_queue(self, workers: int) -> None:
        self._pending_workers = None
        old = self._queue
        history = old.jobs
        old.shutdown(wait=False)
        self._queue = DownloadQueue(workers=workers, on_update=lambda j: self.job_updated.emit(j.id))
        self._queue.adopt_jobs(history)
        self._queue.tick_schedule()

    def _apply_pending_workers(self) -> None:
        if self._pending_workers is not None and self._queue_is_idle():
            self._rebuild_queue(self._pending_workers)

    def _apply_workers(self, val: int) -> None:
        self._persist_settings()
        if val == self._queue.workers:
            self._pending_workers = None
        elif self._queue_is_idle():
            self._rebuild_queue(val)
        else:
            self._pending_workers = val
            self._say("Parallel workers set to {val} — it will apply once the current downloads finish.", val=val)

    # ---- Actions ----
    def _fetch_info(self) -> None:
        url = self._url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Please paste a Media URL first.")
            return

        is_pl = self._playlist_chk.isChecked() or ytcore.is_probably_playlist_url(url)
        self._fetch_btn.setEnabled(False)
        self._say("Fetching video / playlist info...")
        self._fetch_seq += 1
        seq = self._fetch_seq
        proxy = str(self._settings.get("proxy", ""))
        cookies_file = str(self._settings.get("cookies_file", ""))
        cookies_from_browser = str(self._settings.get("cookies_from_browser", "none"))

        def worker() -> None:
            try:
                info = ytcore.fetch_info(
                    url,
                    playlist=is_pl,
                    proxy=proxy,
                    cookies_file=cookies_file,
                    cookies_from_browser=cookies_from_browser,
                )
                if seq != self._fetch_seq:
                    return  # a newer fetch superseded this one
                self.info_loaded.emit(url, info)
            except Exception as exc:  # noqa: BLE001
                log.warning("fetch_info failed for %s: %s", url, exc)
                if seq == self._fetch_seq:
                    self.info_failed.emit(str(exc))

        self._fetch_pool.submit(worker)

    def _on_info_loaded(self, url: str, info: ytcore.MediaInfo) -> None:
        self._fetch_btn.setEnabled(True)
        self._fetched_info = info
        self._fetched_url = url
        self._playlist_chk.setChecked(info.is_playlist)

        kind = f"Playlist ({info.count} items)" if info.is_playlist else "Video"
        site = f"  •  {info.extractor}" if info.extractor else ""
        ch = f"  •  {info.uploader}" if info.uploader else ""
        dur_str = f"  •  {human_duration(info.duration)}" if info.duration else ""
        self._say_raw(f"{kind}: {info.title}{site}{ch}{dur_str}")

        self._thumb_preview.hide()
        if info.thumbnail_url:
            t_url = info.thumbnail_url
            px = str(self._settings.get("proxy", ""))

            def _load_thumb() -> None:
                raw = ytcore.fetch_thumbnail_bytes(t_url, proxy=px)
                if raw:
                    self.thumb_loaded.emit(url, raw)

            threading.Thread(target=_load_thumb, daemon=True).start()

        if info.is_playlist and info.entries:
            state = load_playlist_state(url, info.count)
            saved, queued = state if state is not None else (None, [])
            self._playlist_card.set_items(
                info.title, info.entries, selected_indices=saved, queued_indices=queued
            )
            self._set_playlist_tab(True)
            self._place_items_field(True)
            self._set_items_text("")
        else:
            self._set_playlist_tab(False)
            self._playlist_card.clear_items()
            self._place_items_field(False)

        prev_height = self._quality_cb.currentData()
        self._quality_cb.clear()
        self._quality_cb.addItem("Best Available", None)
        for q in info.qualities:
            size = f"  (~{human_size(q.filesize)})" if q.filesize else ""
            self._quality_cb.addItem(f"{q.label}{size}", q.height)
        self._select_quality(prev_height)
        self._format_cb.clear()
        self._format_cb.addItem("Auto (use Quality)", None)
        for fmt in info.formats:
            size = f"  (~{human_size(fmt.filesize)})" if fmt.filesize else ""
            self._format_cb.addItem(f"{fmt.label}{size}  [{fmt.format_id}]", fmt.selector)

    def _on_info_failed(self, err: str) -> None:
        self._fetch_btn.setEnabled(True)
        self._thumb_preview.hide()
        self._say("Could not fetch info: {err}", err=err)

    def _on_thumb_loaded(self, url: str, data: bytes) -> None:
        if url != self._fetched_url:
            return
        pix = QPixmap()
        if pix.loadFromData(data):
            # Keep the original so the compact layout can re-scale it when the
            # preview label changes size.
            self._thumb_pixmap = pix
            scaled = pix.scaled(
                self._thumb_preview.size(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._thumb_preview.setPixmap(scaled)
            self._thumb_preview.show()

    def _clear_trim(self) -> None:
        self._clip_start_input.clear()
        self._clip_end_input.clear()

    def _open_batch_import(self) -> None:
        dlg = BatchImportDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        urls = dlg.urls()
        if not urls:
            return
        if not self._validate_trim():  # once, not once per URL
            return
        added = 0
        for u in urls:
            if self._enqueue_url(u, clear_inputs=False):
                added += 1
        if added:
            self._say("Batch import: added {added} URL(s) to the download queue.", added=added)
            self._set_pending_schedule(None)  # the schedule was for this batch

    def _set_items_text(self, txt: str) -> None:
        self._updating_items_text = True
        try:
            self._items_input.setText(txt)
        finally:
            self._updating_items_text = False

    def _on_playlist_selection_changed(self, spec: str, sel_n: int, tot_n: int) -> None:
        if self._fetched_url and tot_n > 0:
            save_playlist_selection(
                self._fetched_url,
                self._playlist_card.selected_indices(),
                self._playlist_card.queued_indices(),
            )
        if tot_n <= 0:
            self._set_items_text("")
            return
        if sel_n == 0 or sel_n == tot_n:
            self._set_items_text("")
        else:
            self._set_items_text(spec)

    def _on_items_text_edited(self, txt: str) -> None:
        if self._updating_items_text:
            return
        if self._playlist_card.isVisible():
            self._playlist_card.apply_spec(txt)

    def _confirm_unfetched_download(self) -> str | None:
        """Ask what to do when Download is pressed before Fetch Info.

        Returns "download" (best available quality), "fetch" (load the info
        first so quality and format can be picked), or None (cancel).
        """
        box = QMessageBox(self)
        box.setWindowTitle("Download without Fetch Info?")
        box.setText(
            "No quality or format was picked for this link yet — "
            "it will download with the best available quality."
        )
        box.setInformativeText(
            "Fetch Info first to choose the quality and exact format, "
            "or download now with the best quality."
        )
        download_btn = box.addButton(
            "Download with Best", QMessageBox.ButtonRole.AcceptRole
        )
        fetch_btn = box.addButton(
            "Fetch Info First", QMessageBox.ButtonRole.ActionRole
        )
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(fetch_btn)
        box.exec()
        clicked = box.clickedButton()
        if clicked is fetch_btn:
            return "fetch"
        if clicked is download_btn:
            return "download"
        return None

    def _set_pending_schedule(self, schedule: Schedule | None) -> None:
        self._pending_schedule = schedule
        if schedule is None:
            self._schedule_btn.setText("Schedule...")
        else:
            self._schedule_btn.setText(f"Scheduled: {schedule_summary(schedule)}")

    def _choose_pending_schedule(self) -> None:
        dlg = ScheduleDialog(self, self._pending_schedule, allow_clear=True)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        schedule = dlg.schedule()
        self._set_pending_schedule(schedule)
        if schedule is None:
            self._say_raw("Schedule cleared. The next download will start normally.")
        else:
            self._say_raw(
                f"Next download scheduled ({schedule_summary(schedule)}). "
                "Keep the app open or minimized."
            )

    def _tick_schedule(self) -> None:
        changed = self._queue.tick_schedule()
        for job_id in changed:
            job = self._queue_table.job(job_id)
            if job is not None:
                self._queue_table.update_from_job(job)
        if changed:
            self._update_counters()
            self._refresh_details()

    def _make_playlist_size_tracker(
        self,
        url: str,
        *,
        is_playlist: bool,
        from_card: bool,
        selected_indices: list[int],
        dense_items: str | None,
        audio_only: bool,
        max_height: int | None,
        manual_format: str | None,
        clip_start: str,
        clip_end: str,
    ) -> PlaylistSizeTracker | None:
        """Initial playlist-total estimate from Fetch Info, without probing every item."""
        if not is_playlist:
            return None
        info = self._fetched_info
        if info is None or self._fetched_url != url or not info.entries:
            # No fetched entries: the tracker still accumulates real item
            # sizes as they download and estimates the rest from their average.
            return PlaylistSizeTracker(audio_only=audio_only)
        if from_card:
            wanted = set(selected_indices)
            entries = [e for e in info.entries if e.index in wanted]
        elif dense_items:
            wanted = parse_indices_spec(dense_items, len(info.entries))
            entries = [e for e in info.entries if e.index in wanted] or list(info.entries)
        else:
            entries = list(info.entries)
        start_s = ytcore.parse_time_to_seconds(clip_start) or 0.0
        end_s = ytcore.parse_time_to_seconds(clip_end)
        durations: list[int | None] = []
        for entry in entries:
            if not entry.duration:
                durations.append(None)
                continue
            effective = float(entry.duration)
            if end_s is not None:
                effective = min(effective, end_s)
            effective = max(0.0, effective - start_s)
            durations.append(int(effective) if effective > 0 else None)
        estimates = ytcore.estimate_playlist_item_bytes(
            info,
            durations,
            audio_only=audio_only,
            max_height=max_height,
            manual_format=manual_format,
        )
        return PlaylistSizeTracker(durations=durations, estimates=estimates, audio_only=audio_only)

    def _add_download(self) -> None:
        url = self._url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Missing URL", "Please paste a Media URL first.")
            return
        # The Download button is the big obvious one, so pressing it before
        # Fetch Info used to silently lock in the best quality. Ask instead —
        # unless the download would be audio-only (no quality to pick) or
        # staged paused/scheduled for later (quality can still be changed
        # before it starts; a schedule that is already due does not skip it).
        scheduled_later = (
            self._pending_schedule is not None
            and not schedule_is_due(self._pending_schedule, datetime.now())
        )
        if (
            not self._audio_chk.isChecked()
            and not self._add_paused_cb.isChecked()
            and not scheduled_later
            and (self._fetched_info is None or self._fetched_url != url)
        ):
            choice = self._confirm_unfetched_download()
            if choice == "fetch":
                self._fetch_info()
                return
            if choice != "download":
                return
        self._enqueue_url(url, clear_inputs=True)

    def _validate_trim(self) -> bool:
        """Check the Trim fields once; show a single warning if they're invalid."""
        try:
            s_sec = ytcore.parse_time_to_seconds(self._clip_start_input.text().strip())
            e_sec = ytcore.parse_time_to_seconds(self._clip_end_input.text().strip())
            if s_sec is not None and e_sec is not None and e_sec <= s_sec:
                raise ValueError("Clip end time must be greater than start time.")
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid Trim Time", str(exc))
            return False
        return True

    def _enqueue_url(self, url: str, *, clear_inputs: bool = True) -> bool:
        if not self._validate_trim():
            return False
        clip_start = self._clip_start_input.text().strip()
        clip_end = self._clip_end_input.text().strip()

        out_dir = self._dir_input.text().strip() or DEFAULT_OUTPUT_DIR
        audio_only = self._audio_chk.isChecked()
        audio_fmt = self._audio_fmt_cb.currentText().lower()
        max_height = None if audio_only else self._quality_cb.currentData()
        manual_format = None
        if clear_inputs and not audio_only and self._fetched_url == url:
            manual_format = self._format_cb.currentData()
        if clear_inputs:
            is_pl = self._playlist_chk.isChecked() or ytcore.is_probably_playlist_url(url)
            if self._fetched_info is not None and self._fetched_url == url:
                is_pl = self._fetched_info.is_playlist
            items = self._items_input.text().strip() or None
        else:
            # Batch import: per-URL playlist state/items from the UI don't apply to every URL.
            is_pl = ytcore.is_probably_playlist_url(url)
            items = None
        card = self._playlist_card
        sel_indices: list[int] = []
        # The card only speaks for the link it was fetched from; a different link in the box is its own thing.
        # (No visibility check: the card keeps its selection while its tab is not the current one.)
        from_card = (
            clear_inputs and is_pl and card.total > 0 and self._fetched_url == url
        )
        if from_card:
            sel_indices = card.selected_indices()
            if not sel_indices:
                if card.queued_count >= card.total:
                    QMessageBox.information(self, "Playlist", "Every item of this playlist is already queued.")
                else:
                    QMessageBox.warning(
                        self, "No Items Selected", "Please check at least one playlist item to download."
                    )
                return False
            if len(sel_indices) < card.total:
                items = compress_indices_to_spec(sel_indices, card.total) or items
            else:
                items = None
        dense_items = items
        items = self._to_source_items(items, url, is_pl)
        playlist_size = self._make_playlist_size_tracker(
            url,
            is_playlist=is_pl,
            from_card=from_card,
            selected_indices=sel_indices,
            dense_items=dense_items,
            audio_only=audio_only,
            max_height=max_height,
            manual_format=manual_format,
            clip_start=clip_start,
            clip_end=clip_end,
        )
        label = self._fetched_info.title if (self._fetched_info and self._fetched_url == url) else None
        archive_path = (
            str(self._settings.get("archive_file", SETTINGS_FILE.parent / "download_archive.txt"))
            if bool(self._settings.get("use_archive", False))
            else None
        )

        sub_lang_list: list[str] = []
        if self._sub_en_chk.isChecked():
            sub_lang_list.append("en")
        if self._sub_fa_chk.isChecked():
            sub_lang_list.append("fa")
        for extra_lang in str(self._settings.get("extra_sub_langs", "")).split(","):
            code = extra_lang.strip()
            if code and code not in sub_lang_list:
                sub_lang_list.append(code)

        job = self._queue.add(
            url,
            out_dir,
            label=label,
            hold=self._add_paused_cb.isChecked(),
            schedule=self._pending_schedule,
            playlist_size=playlist_size,
            audio_only=audio_only,
            audio_format=audio_fmt,
            max_height=max_height,
            manual_format=manual_format,
            playlist=is_pl,
            playlist_items=items,
            save_thumbnail=self._thumb_chk.isChecked(),
            embed_thumbnail=self._embed_chk.isChecked(),
            subtitles=bool(sub_lang_list),
            sub_langs=",".join(sub_lang_list),
            auto_subtitles=bool(self._settings.get("auto_subtitles", True)),
            continuedl=bool(self._settings.get("continuedl", True)),
            retries=int(self._settings.get("retries", 10)),
            fragment_retries=int(self._settings.get("fragment_retries", 10)),
            proxy=str(self._settings.get("proxy", "")),
            cookies_file=str(self._settings.get("cookies_file", "")),
            cookies_from_browser=str(self._settings.get("cookies_from_browser", "none")),
            download_archive=archive_path,
            ratelimit_kbps=int(self._settings.get("ratelimit_kbps", 0)),
            use_aria2c=bool(self._settings.get("use_aria2c", False)),
            aria2c_connections=int(self._settings.get("aria2c_connections", 6)),
            sponsorblock_remove=bool(self._sb_chk.isChecked()),
            sponsorblock_action=str(self._settings.get("sponsorblock_action", "remove")),
            sponsorblock_categories=str(self._settings.get("sponsorblock_categories", "")),
            playlist_index_pad=str(self._settings.get("playlist_index_pad", "2")),
            playlist_subfolder=bool(self._settings.get("playlist_subfolder", True)),
            no_mtime=bool(self._settings.get("no_mtime", False)),
            clip_start=clip_start or None,
            clip_end=clip_end or None,
            naming_preset=str(self._settings.get("naming_preset", "default")),
            filename_prefix=str(self._settings.get("filename_prefix", "")),
            filename_suffix=str(self._settings.get("filename_suffix", "")),
            custom_template=str(self._settings.get("custom_template", "")),
            custom_filename=(self._custom_name_input.text().strip() or None) if clear_inputs else None,
        )
        if from_card:
            # Remember which card items this job covers, so removing it from
            # the queue can free exactly those items again (see
            # _forget_removed_playlist_marks). Jobs queued without the card
            # created no queued marks, so they carry nothing to free.
            job.playlist_indices = list(sel_indices)
        if self._fetched_info is not None and self._fetched_url == url:
            self._job_info[job.id] = self._fetched_info
        self._persist_settings()
        self._queue_table.update_from_job(job)
        if from_card:
            # Keep the playlist open: grey out what was queued so more items can be picked right away.
            card.mark_queued(sel_indices)
            left = card.total - card.queued_count
            if left:
                self._say_raw(f"Queued {len(sel_indices)} item(s). {left} left: pick more and press Queue Selected.")
            else:
                self._say_raw(f"Queued {len(sel_indices)} item(s). Every item of this playlist is queued.")
        elif clear_inputs:
            self._url_input.clear()
            self._custom_name_input.clear()
            self._clip_start_input.clear()
            self._clip_end_input.clear()
            self._thumb_preview.hide()
            self._fetched_info = None
            self._fetched_url = ""
            # Don't leak the previous playlist context into the next URL.
            self._playlist_chk.setChecked(False)
            self._set_playlist_tab(False)
            self._playlist_card.clear_items()
            self._place_items_field(False)
            self._set_items_text("")
            # The list may still hold the previous video's resolutions: back to the generic one.
            self._reset_qualities()
            self._select_quality(max_height)
        if clear_inputs:
            self._set_pending_schedule(None)  # one schedule, one download
        self._update_counters()
        self._refresh_details()
        return True

    def _close_playlist(self) -> None:
        """Dismiss the playlist card and forget the fetched playlist (the link stays in the box)."""
        # Closing means starting over with this playlist next time: the
        # greyed-out queued marks go away, the tick selection stays.
        if self._fetched_url:
            clear_playlist_queued(self._fetched_url)
        height = self._quality_cb.currentData()
        self._playlist_chk.setChecked(False)
        self._set_playlist_tab(False)
        self._playlist_card.hide()
        self._playlist_card.clear_items()
        self._place_items_field(False)
        self._set_items_text("")
        self._thumb_preview.hide()
        self._fetched_info = None
        self._fetched_url = ""
        self._reset_qualities()
        self._select_quality(height)

    def _to_source_items(self, items: str | None, url: str, is_pl: bool) -> str | None:
        """Translate dense 1..N item numbers into yt-dlp's original playlist positions."""
        info = self._fetched_info
        if not (items and is_pl and info and info.entries and self._fetched_url == url):
            return items
        if all(e.source_index in (0, e.index) for e in info.entries):
            return items
        dense = parse_indices_spec(items, len(info.entries))
        src = [e.source_index or e.index for e in info.entries if e.index in dense]
        if not src:
            return items
        top = max(e.source_index or e.index for e in info.entries)
        return compress_indices_to_spec(src, top)

    def _hold_job(self, job_id: int) -> None:
        self._queue.hold(job_id)

    def _release_job(self, job_id: int) -> None:
        self._queue.release(job_id)

    def _schedule_job(self, job_id: int) -> None:
        job = self._queue_table.job(job_id)
        if job is None or job.status is JobStatus.DONE:
            return
        dlg = ScheduleDialog(self, job.schedule)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        schedule = dlg.schedule()
        if schedule is not None and self._queue.schedule_job(job_id, schedule):
            self._say_raw(
                f"Scheduled ({schedule_summary(schedule)}). Keep the app open or minimized."
            )
        self._queue_table.update_from_job(job)
        self._update_counters()
        self._refresh_details()

    def _start_now_job(self, job_id: int) -> None:
        job = self._queue_table.job(job_id)
        if job is not None and self._queue.start_now(job_id):
            self._queue_table.update_from_job(job)
            self._update_counters()
            self._refresh_details()

    def _cancel_schedule_job(self, job_id: int) -> None:
        job = self._queue_table.job(job_id)
        if job is not None and self._queue.cancel_schedule(job_id):
            self._queue_table.update_from_job(job)
            self._update_counters()
            self._refresh_details()

    def _pause_job(self, job_id: int) -> None:
        self._queue.pause(job_id)

    def _resume_job(self, job_id: int) -> None:
        self._queue.resume(job_id)

    def _cancel_job(self, job_id: int) -> None:
        # Always resolve the *current* queue; it can be replaced by _apply_workers.
        self._queue.cancel(job_id)

    def _retry_job(self, job_id: int) -> None:
        # Retry in place on the same job & card without creating a duplicate item.
        self._queue.retry(job_id)
        self._update_counters()

    def _retry_failed(self) -> None:
        failed_ids = [
            j.id for j in self._queue.jobs if j.status in (JobStatus.FAILED, JobStatus.CANCELLED)
        ]
        for jid in failed_ids:
            self._queue.retry(jid)
        self._update_counters()

    def _on_job_updated(self, job_id: int) -> None:
        job = next((j for j in self._queue.jobs if j.id == job_id), None)
        if job is not None:
            self._queue_table.update_from_job(job)
            self._update_counters()
            self._refresh_details()
        self._apply_pending_workers()

    def _spec_indices_or_all(self, spec: str, url: str) -> set[int] | None:
        """Dense card indices for a yt-dlp playlist-items spec, or None to free the whole playlist.

        Used only for jobs queued before playlist_indices existed: their spec
        is the only record of what they covered. When the playlist card is
        open, the total is known, so open-ended ranges expand correctly and
        source positions are translated to card positions through the fetched
        entries. When the card is closed, only closed ranges and single
        numbers can be trusted; anything else frees the whole playlist.
        """
        if self._fetched_url == url and self._playlist_card.total > 0:
            parsed = parse_indices_spec(spec, self._playlist_card.total)
            if self._fetched_info is not None and self._fetched_info.entries:
                by_source = {}
                for entry in self._fetched_info.entries:
                    by_source.setdefault(entry.source_index or entry.index, entry.index)
                parsed = {by_source.get(n, n) for n in parsed}
            return parsed
        out: set[int] = set()
        for token in (spec or "").split(","):
            token = token.strip()
            if not token:
                continue
            if "-" in token:
                a_s, b_s = token.split("-", 1)
                a_s, b_s = a_s.strip(), b_s.strip()
                if not a_s.isdigit() or not b_s.isdigit():
                    return None
                for n in range(int(a_s), int(b_s) + 1):
                    if n > 0:
                        out.add(n)
            elif token.isdigit():
                out.add(int(token))
            else:
                return None
        return out

    def _forget_removed_playlist_marks(self, jobs: list[Job]) -> None:
        """Free the playlist items a removed job had covered.

        The queued marks mean "in the queue": once a job leaves the queue, its
        items must be pickable again, or re-adding the same playlist would
        claim they are already queued while the queue is empty. Jobs queued
        from the playlist card carry their exact indices; older jobs fall back
        to their yt-dlp items spec. Whole-playlist jobs queued without the
        card created no marks, so they free nothing. (The split-playlist flow
        removes a job only to re-queue its items right away, so it does not
        call this.)
        """
        for job in jobs:
            url = job.url
            if job.playlist_indices is not None:
                indices: set[int] | None = set(job.playlist_indices)
            elif job.options.get("playlist"):
                spec = job.options.get("playlist_items")
                if not isinstance(spec, str) or not spec.strip():
                    continue
                indices = self._spec_indices_or_all(spec, url)
            else:
                continue
            if indices is None:
                clear_playlist_queued(url)
                indices = set(self._playlist_card.queued_indices())
            elif not indices:
                continue
            unmark_playlist_queued(url, sorted(indices))
            if self._fetched_url == url and self._playlist_card.total > 0:
                self._playlist_card.unmark_queued(sorted(indices))

    def _clear_finished(self) -> None:
        finished = [j for j in self._queue.jobs if j.is_finished]
        removed = self._queue.remove_finished()
        self._forget_removed_playlist_marks([j for j in finished if j.id in removed])
        self._forget_job_info(removed)
        self._queue_table.remove_jobs(removed)
        self._update_counters()
        self._refresh_details()

    def _remove_jobs(self, job_ids: list[int]) -> None:
        jobs = [j for j in self._queue.jobs if j.id in set(job_ids)]
        removed = self._queue.remove(job_ids)
        self._forget_removed_playlist_marks([j for j in jobs if j.id in removed])
        self._forget_job_info(removed)
        self._queue_table.remove_jobs(removed)
        self._update_counters()
        self._refresh_details()

    def _output_job(self) -> Job | None:
        ids = self._queue_table.selected_job_ids()
        job = self._queue_table.job(ids[0]) if ids else None
        return job or next((j for j in self._queue.jobs if j.status is JobStatus.RUNNING), None)

    def _toggle_output(self, shown: bool) -> None:
        self._queue_stack.setCurrentWidget(self._output_view if shown else self._queue_table)
        self._output_btn.setText("Queue" if shown else "Output")
        if shown:
            self._output_key = (0, 0)
            self._refresh_output()
            self._output_timer.start()
        else:
            self._output_timer.stop()

    def _refresh_output(self) -> None:
        """Append the new yt-dlp lines of the shown download (or reload when another one is shown)."""
        job = self._output_job()
        if job is None:
            self._output_view.clear()
            self._output_key = (0, 0)
            return
        lines = job.output_snapshot()
        shown_id, shown = self._output_key
        if shown_id != job.id or shown > len(lines):
            self._output_view.setPlainText("\n".join(lines))
        elif len(lines) > shown:
            self._output_view.appendPlainText("\n".join(lines[shown:]))
        else:
            return
        self._output_key = (job.id, len(lines))
        bar = self._output_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ---- per-download quality / subtitle choice ----
    def _forget_job_info(self, job_ids: list[int]) -> None:
        for jid in job_ids:
            self._job_info.pop(jid, None)

    def _request_job_info(
        self,
        job: Job,
        then: Callable[[ytcore.MediaInfo | None, str], None],
        *,
        need_entries: bool = False,
    ) -> None:
        """Call `then(info, "")` with what the site offers for the job (cached or fetched), or `then(None, error)`."""
        cached = self._job_info.get(job.id)
        if cached is not None and (not need_entries or (cached.is_playlist and cached.entries)):
            then(cached, "")
            return
        if job.id in self._job_info_pending:
            return
        self._job_info_pending[job.id] = then
        self._say_raw(f"Looking up the details of #{job.id}...")
        job_id, url = job.id, job.url
        playlist = bool(job.options.get("playlist"))
        proxy = str(self._settings.get("proxy", ""))
        cookies_file = str(self._settings.get("cookies_file", ""))
        cookies_browser = str(self._settings.get("cookies_from_browser", "none"))

        def worker() -> None:
            try:
                info = ytcore.fetch_info(
                    url,
                    playlist=playlist,
                    proxy=proxy,
                    cookies_file=cookies_file,
                    cookies_from_browser=cookies_browser,
                )
                self.job_info_loaded.emit(job_id, info)
            except Exception as exc:  # noqa: BLE001
                log.warning("fetch_info failed for job %s: %s", job_id, exc)
                self.job_info_failed.emit(job_id, str(exc))

        self._fetch_pool.submit(worker)

    def _on_job_info_loaded(self, job_id: int, info: object) -> None:
        then = self._job_info_pending.pop(job_id, None)
        if not isinstance(info, ytcore.MediaInfo) or self._queue_table.job(job_id) is None:
            return
        self._job_info[job_id] = info
        self._say_raw("")
        if then is not None:
            then(info, "")

    def _on_job_info_failed(self, job_id: int, err: str) -> None:
        then = self._job_info_pending.pop(job_id, None)
        self._say_raw("")
        if then is not None and self._queue_table.job(job_id) is not None:
            then(None, err)

    def _edit_job_options(self, job_id: int) -> None:
        """Open the quality / subtitle dialog for a queued download, looking up what it offers if needed."""
        job = self._queue_table.job(job_id)
        if job is None or job_id in self._job_info_pending:
            return
        if job.status in (JobStatus.RUNNING, JobStatus.DONE):
            QMessageBox.information(
                self, "Quality & Subtitles", "This download is running or finished, so its options can't change."
            )
            return

        # The dialog opens at once ("Looking up ..."); the lookup can take several seconds, and when
        # it finishes the lists are filled in. A cached result (e.g. from Fetch Info) shows instantly.
        dlg = JobOptionsDialog(self, job_title_text(job), dict(job.options), None, loading=True)
        state = {"open": True}

        def loaded(info: ytcore.MediaInfo | None, err: str) -> None:
            if state["open"]:
                note = f"Could not look up what this video offers: {err}" if err else ""
                dlg.set_info(info, note)

        self._request_job_info(job, loaded)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        state["open"] = False
        self._job_info_pending.pop(job_id, None)  # a lookup still running is cached when it ends
        if accepted:
            self._apply_job_options(job, dlg.values())

    # ---- split a playlist download into one download per video ----
    def _split_playlist(self, job_id: int) -> None:
        job = self._queue_table.job(job_id)
        if job is None or job_id in self._job_info_pending or not job.options.get("playlist"):
            return
        if job.status in (JobStatus.RUNNING, JobStatus.DONE):
            QMessageBox.information(
                self, "Split Playlist", "This download is running or finished, so it can't be split."
            )
            return

        def ready(info: ytcore.MediaInfo | None, err: str) -> None:
            if info is None:
                QMessageBox.warning(self, "Split Playlist", f"Could not read the playlist: {err}")
                return
            self._finish_split(job_id, info)

        self._request_job_info(job, ready, need_entries=True)

    def _finish_split(self, job_id: int, info: ytcore.MediaInfo) -> None:
        job = self._queue_table.job(job_id)
        if job is None:
            return
        plan = ytcore.plan_playlist_split(info, job.options, job.output_dir)
        if not plan:
            QMessageBox.information(self, "Split Playlist", "The playlist has no videos to split.")
            return
        if len(plan) > 25:
            ans = QMessageBox.question(
                self,
                "Split Playlist",
                f"Replace this download with {len(plan)} separate downloads?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                return
        schedule, manual_pause = job.schedule, job.schedule_manual_pause
        if job.status is JobStatus.PENDING:
            self._queue.cancel(job_id)
        removed = self._queue.remove([job_id])
        if not removed:  # it started in the meantime; nothing was changed
            QMessageBox.information(self, "Split Playlist", "This download just started, so it can't be split.")
            return
        self._forget_job_info(removed)
        self._queue_table.remove_jobs(removed)
        for item in plan:
            # Split jobs are single videos: no playlist-total tracker, but a
            # schedule on the playlist job carries over to each item.
            new = self._queue.add(
                item.url,
                item.output_dir,
                label=item.label,
                schedule=schedule,
                schedule_manual_pause=manual_pause,
                **item.options,
            )
            self._queue_table.update_from_job(new)
        self._say_raw(f"Split into {len(plan)} downloads.")
        self._update_counters()
        self._refresh_details()

    def _apply_job_options(self, job: Job, values: dict) -> None:
        size_keys = ("audio_only", "max_height", "manual_format")
        old_size_options = {key: job.options.get(key) for key in size_keys}
        applied = all([self._queue.set_option(job.id, key, value) for key, value in values.items()])
        if applied and job.playlist_size is not None and any(
            key in values and values[key] != old_size_options[key] for key in size_keys
        ):
            # Quality/format/audio changed on a held/scheduled/paused playlist:
            # recalculate unfinished estimates from the probed item when we
            # have it, otherwise drop the stale total instead of showing it.
            tracker = job.playlist_size
            info = self._job_info.get(job.id)
            audio_only = bool(job.options.get("audio_only"))
            estimates = (
                ytcore.estimate_playlist_item_bytes(
                    info,
                    tracker.durations,
                    audio_only=audio_only,
                    max_height=job.options.get("max_height"),
                    manual_format=job.options.get("manual_format"),
                )
                if info is not None
                else []
            )
            if estimates and any(estimate is not None for estimate in estimates):
                tracker.replace_estimates(estimates, audio_only=audio_only)
            else:
                tracker.invalidate_estimates()
                tracker.audio_only = audio_only
            if job.index not in tracker.completed:
                job.downloaded_bytes = None
                job.total_bytes = None
                job.total_bytes_estimated = False
        self._queue_table.update_from_job(job)
        self._refresh_details()
        if not applied:
            QMessageBox.information(
                self, "Quality & Subtitles", "This download started in the meantime, so its options can't change."
            )

    def _rename_job(self, job_id: int) -> None:
        job = self._queue_table.job(job_id)
        if job is None:
            return
        text, ok = QInputDialog.getText(
            self,
            "Set File Name",
            "File name for this download (no extension). Leave empty to use the video title:",
            text=str(job.options.get("custom_filename") or ""),
        )
        if not ok:
            return
        if self._queue.set_option(job_id, "custom_filename", text.strip() or None):
            self._queue_table.update_from_job(job)
            self._refresh_details()
        else:
            QMessageBox.information(
                self, "Set File Name", "This download is running or finished, so its file name can't change."
            )

    # ---- "When finished" power action ----
    def _after_action(self) -> str:
        return str(self._after_cb.currentData() or power.NONE)

    def _finished_job_ids(self) -> frozenset[int]:
        return frozenset(j.id for j in self._queue.jobs if j.status in (JobStatus.DONE, JobStatus.FAILED))

    def _on_after_changed(self) -> None:
        self._power_busy_seen = False
        self._power_baseline = self._finished_job_ids()
        self._check_queue_finished()

    def _check_queue_finished(self) -> None:
        """Offer the chosen power action once everything that was started has finished."""
        if self._after_action() == power.NONE or self._power_pending:
            return
        c = self._queue.counts()
        scheduled_pending = any(
            j.schedule is not None and not j.is_finished for j in self._queue.jobs
        )
        if c[JobStatus.RUNNING] or c[JobStatus.PENDING] or c[JobStatus.SCHEDULED] or scheduled_pending:
            # Never power off before a scheduled download has had its turn.
            self._power_busy_seen = True
            return
        # A quick job can finish before the UI ever sees it running, so a newly finished one counts too.
        if self._finished_job_ids() - self._power_baseline:
            self._power_busy_seen = True
        if self._power_busy_seen and not c[JobStatus.PAUSED]:
            self._power_pending = True
            QTimer.singleShot(0, self._run_power_action)

    def _confirm_power_action(self, action: str) -> bool:
        return PowerCountdownDialog(self, power.LABELS[action]).exec() == QDialog.DialogCode.Accepted

    def _run_power_action(self) -> None:
        action = self._after_action()
        try:
            if action == power.NONE or not self._confirm_power_action(action):
                return
            self._persist_settings()
            ok, msg = power.run(action)
            if not ok:
                QMessageBox.warning(self, "Queue finished", f"Could not {power.LABELS[action].lower()}:\n{msg}")
        finally:
            self._power_pending = False
            self._power_busy_seen = False
            self._after_cb.setCurrentIndex(0)  # one-shot: never repeat by accident next time

    def _refresh_details(self) -> None:
        """Show the details of the selected download, else of the first one that is running."""
        table = self._queue_table
        ids = table.selected_job_ids()
        job = table.job(ids[0]) if ids else None
        if job is None:
            job = next((j for j in self._queue.jobs if j.status is JobStatus.RUNNING), None)
        if job is None:
            self._details_lbl.setText("")
            return
        lines = [playlist_summary(job), job_details(job)]
        self._details_lbl.setText("\n".join(s for s in lines if s))

    def _update_counters(self) -> None:
        c = self._queue.counts()
        self._summary_lbl.setText(
            f"{'Downloading'}: {c[JobStatus.RUNNING]}   •   "
            f"{'Pending'}: {c[JobStatus.PENDING]}   •   "
            f"{'Paused'}: {c[JobStatus.PAUSED]}   •   "
            f"{'Done'}: {c[JobStatus.DONE]}   •   "
            f"{'Failed'}: {c[JobStatus.FAILED]}"
            + (f"   •   On hold: {c[JobStatus.HELD]}" if c[JobStatus.HELD] else "")
            + (f"   •   Scheduled: {c[JobStatus.SCHEDULED]}" if c[JobStatus.SCHEDULED] else "")
        )
        jobs = [j for j in self._queue.jobs if j.status is not JobStatus.HELD]  # held ones don't count
        if jobs:
            overall = sum(100.0 if j.status is JobStatus.DONE else j.progress for j in jobs) / len(jobs)
            self._overall_bar.setValue(int(overall))
            self._overall_bar.setFormat(f"Overall: %p%   ({c[JobStatus.DONE]} of {len(jobs)} finished)")
        else:
            self._overall_bar.setValue(0)
            self._overall_bar.setFormat("No downloads")
        self._check_queue_finished()

    def wait_for_workers(self, timeout: float = 3.0) -> bool:
        """Wait until no download thread is running. Returns False if still busy at `timeout`."""
        end = time.monotonic() + timeout
        while self._queue.counts()[JobStatus.RUNNING] > 0:
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    def closeEvent(self, event) -> None:  # type: ignore[override]
        if self._updating_ytdlp:
            ans = QMessageBox.question(
                self,
                "Update in Progress",
                "yt-dlp is still updating. Exiting now may leave it half-installed. Exit anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._persist_settings()
        c = self._queue.counts()
        if c[JobStatus.RUNNING] or c[JobStatus.PENDING]:
            ans = QMessageBox.question(
                self,
                "Active Downloads",
                "Downloads are still in progress. Exit now? They will be saved as paused "
                    "and you can resume them next time.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        save_jobs(self._queue.unfinished_snapshot())  # before cancel_all changes their state
        self._queue.cancel_all()
        self._queue.shutdown(wait=False, cancel_pending=True)
        ytcore.kill_child_processes()  # stop a running ffmpeg merge so workers can exit
        event.accept()
