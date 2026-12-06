#!/usr/bin/env python3
"""
YT Downloader - Entry point for the PySide6 (Qt 6) Desktop GUI.
"""
from __future__ import annotations

import logging
import os
import sys

from PySide6.QtWidgets import QApplication

import ytcore
from main_window import YTDownloaderWindow
from settings import SETTINGS_FILE, load_settings, setup_logging
from theme import build_stylesheet

log = logging.getLogger("ytdl.gui")


def main() -> int:
    setup_logging()
    app = QApplication(sys.argv)
    settings = load_settings()
    log.info("Starting YT Downloader (settings: %s)", SETTINGS_FILE)
    app.setStyleSheet(
        build_stylesheet(int(settings.get("font_scale", 0)), str(settings.get("theme", "dark")))
    )
    win = YTDownloaderWindow()
    win.show()
    rc = app.exec()
    # Worker threads are joined at interpreter exit; one stuck in ffmpeg or a stalled
    # socket would keep the process alive after the window closed. Give them a moment,
    # then exit hard (partial files resume later thanks to continuedl).
    if not win.wait_for_workers(3.0):
        log.warning("Downloads did not stop in time; forcing exit")
        ytcore.kill_child_processes()  # don't leave an orphaned ffmpeg behind
        logging.shutdown()
        os._exit(rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
