"""KSeFDownloader entry point.

Launches the PySide6 UI for browsing, downloading, previewing and exporting
KSeF 2.0 invoices.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from config import app_data_dir


def _init_logging() -> None:
    logs_dir = app_data_dir() / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "ksef-downloader.log"
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(formatter)
    root.addHandler(fh)
    if not any(isinstance(h, logging.StreamHandler) for h in root.handlers):
        sh = logging.StreamHandler(sys.stderr)
        sh.setFormatter(formatter)
        root.addHandler(sh)


def main() -> int:
    _init_logging()
    log = logging.getLogger("app")
    log.info("Starting KSeFDownloader")

    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    QApplication.setApplicationName("KSeFDownloader")
    QApplication.setOrganizationName("KSeFDownloader")

    app = QApplication(sys.argv)

    assets = Path(__file__).resolve().parent / "assets"
    for candidate in ("icon.ico", "icon.png"):
        icon_path = assets / candidate
        if icon_path.is_file():
            app.setWindowIcon(QIcon(str(icon_path)))
            break

    # Import MainWindow lazily so logging is configured before Qt imports log anything.
    from ui.main_window import MainWindow

    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
