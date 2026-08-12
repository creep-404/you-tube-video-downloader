"""Reusable widget showing the progress and controls for one download."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
)

from ..downloader import (
    EMPTY_PROGRESS,
    ST_CANCELLED,
    ST_COMPLETED,
    ST_DOWNLOADING,
    ST_FAILED,
    ST_PAUSED,
    ST_PROCESSING,
    ST_QUEUED,
    DownloadSignals,
    status_label,
)
from ..utils import human_duration, human_speed


class ThumbnailLabel(QLabel):
    """Rounded thumbnail with graceful fallback."""

    def __init__(self, size: int = 80) -> None:
        super().__init__()
        self._size = size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setText("")
        self.setStyleSheet("background: #000; border-radius: 10px; font-size: 10px; color: #666;")
        self._requested_url: Optional[str] = None

    def load(self, url: Optional[str], title: str = "") -> None:
        self._requested_url = url
        if not url:
            self.setText(title[:1].upper() or "?")
            return
        try:
            import requests

            resp = requests.get(url, timeout=8, headers={"User-Agent": "Video-Downloader/1.0"})
            resp.raise_for_status()
        except Exception:
            self.setText(title[:1].upper() or "?")
            return
        pix = QPixmap()
        if pix.loadFromData(resp.content):
            self.setPixmap(
                pix.scaled(
                    self._size, self._size,
                    Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation,
                )
            )


class DownloadCard(QFrame):
    """One queue item: metadata, progress, status and per-item controls."""

    cancelRequested = Signal(object)
    pauseRequested = Signal(object)
    resumeRequested = Signal(object)
    retryRequested = Signal(object)
    openRequested = Signal(object)

    def __init__(
        self,
        url: str,
        title: str,
        subtitle: str = "",
        save_dir: Optional[Path] = None,
        signals: Optional[DownloadSignals] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("queueCard")
        self.url = url
        self.title = title
        self.signals = signals or DownloadSignals()
        self.save_dir: Optional[Path] = Path(save_dir) if save_dir else None
        self._paused = False
        self._failed_detail = ""
        self.final_path: Optional[Path] = None
        self._last_progress = dict(EMPTY_PROGRESS)

        self._build_ui(subtitle)
        self._wire_signals()

    # ------------------------------------------------------------------ UI

    def _build_ui(self, subtitle: str) -> None:
        outer = QHBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(14)

        self.thumb = ThumbnailLabel(80)
        outer.addWidget(self.thumb, 0, Qt.AlignTop)

        info = QVBoxLayout()
        info.setSpacing(4)

        top = QHBoxLayout()
        self.title_label = QLabel(self.title)
        self.title_label.setObjectName("titleLabel")
        self.title_label.setWordWrap(False)
        self.title_label.setToolTip(self.title)
        self.title_label.setStyleSheet("font-weight:600; font-size:14px;")
        self.title_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.title_label, 1)

        self.status_badge = QLabel("Queued")
        self.status_badge.setObjectName("statusBadge")
        self.status_badge.setProperty("state", ST_QUEUED)
        top.addWidget(self.status_badge, 0, Qt.AlignTop)
        info.addLayout(top)

        self.meta_label = QLabel(subtitle or "Preparing…")
        self.meta_label.setObjectName("metaLabel")
        if self.save_dir:
            self.meta_label.setToolTip(
                f"{self.meta_label.text()}\nSave location: {self.save_dir}"
            )
        info.addWidget(self.meta_label)

        self.note_label = QLabel("")
        self.note_label.setObjectName("noteLabel")
        self.note_label.setWordWrap(True)
        self.note_label.hide()
        info.addWidget(self.note_label)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        info.addWidget(self.progress_bar)

        stats = QHBoxLayout()
        self.percent_label = QLabel("0%")
        self.percent_label.setObjectName("metaLabel")
        self.speed_label = QLabel("—")
        self.speed_label.setObjectName("metaLabel")
        self.eta_label = QLabel("")
        self.eta_label.setObjectName("metaLabel")
        stats.addWidget(self.percent_label)
        stats.addWidget(self.speed_label)
        stats.addStretch(1)
        stats.addWidget(self.eta_label)
        info.addLayout(stats)

        self.error_label = QLabel("")
        self.error_label.setObjectName("errorLabel")
        self.error_label.setWordWrap(True)
        self.error_label.hide()
        info.addWidget(self.error_label)

        outer.addLayout(info, 1)

        # Right-side controls
        self.controls = QVBoxLayout()
        self.controls.setSpacing(6)

        self.pause_btn = self._icon_button("pause", "Pause")
        self.pause_btn.setToolTip("Pause")
        self.cancel_btn = self._icon_button("cancel", "Cancel")
        self.cancel_btn.setToolTip("Cancel download")

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(self.pause_btn)
        row.addWidget(self.cancel_btn)
        self.controls.addLayout(row)

        self.open_btn = self._icon_button("open", "Open file")
        self.open_btn.setToolTip("Open file")
        self.folder_btn = self._icon_button("folder", "Show in folder")
        self.folder_btn.setToolTip("Show in folder")
        self.retry_btn = self._icon_button("retry", "Retry")
        self.retry_btn.setToolTip("Retry download")

        row2 = QHBoxLayout()
        row2.setSpacing(6)
        row2.addWidget(self.open_btn)
        row2.addWidget(self.folder_btn)
        row2.addWidget(self.retry_btn)
        self.controls.addLayout(row2)
        self.controls.addStretch(1)

        outer.addLayout(self.controls)
        self._set_controls_enabled(False)
        self._btn_icons: dict = {}
        for btn, name in (
            (self.pause_btn, "pause"), (self.cancel_btn, "cancel"),
            (self.open_btn, "open"), (self.folder_btn, "folder"),
            (self.retry_btn, "retry"),
        ):
            self._btn_icons[btn] = [name, btn.iconSize().width()]

    def _icon_button(self, name: str, tip: str) -> QToolButton:
        from .icons import icon_button

        return icon_button(name, tip)

    def refresh_icons(self) -> None:
        """Re-tint icons after a theme change."""
        from .icons import theme_icon

        for btn, (name, size) in self._btn_icons.items():
            btn.setIcon(theme_icon(name, size, btn))

    # ------------------------------------------------------------- wiring

    def _wire_signals(self) -> None:
        self.pause_btn.clicked.connect(self._toggle_pause)
        self.cancel_btn.clicked.connect(lambda: self.cancelRequested.emit(self))
        self.retry_btn.clicked.connect(lambda: self.retryRequested.emit(self))
        self.open_btn.clicked.connect(lambda: self.openRequested.emit(self))
        self.folder_btn.clicked.connect(self._show_in_folder)

        self.signals.started.connect(self._on_started)
        self.signals.progress.connect(self._on_progress)
        self.signals.completed.connect(self._on_completed)
        self.signals.failed.connect(self._on_failed)
        self.signals.stopped.connect(self._on_stopped)

    # ------------------------------------------------------- slot handlers

    def set_thumbnail(self, url: Optional[str]) -> None:
        self.thumb.load(url, self.title)

    def _on_started(self, title: str, status: str) -> None:
        self._set_status(status)
        self._set_controls_enabled(True)

    def _on_progress(self, d: dict) -> None:
        self._last_progress = d
        notice = d.get("notice")
        if notice:
            self.note_label.setText(str(notice))
            self.note_label.show()
        percent = float(d.get("percent", 0) or 0)
        self.progress_bar.setValue(min(100, int(percent)))
        self.percent_label.setText(f"{percent:.1f}%")
        if d.get("status") == ST_PROCESSING:
            self.speed_label.setText("Processing…")
            self.eta_label.setText("")
            return
        speed = float(d.get("speed", 0) or 0)
        eta = float(d.get("eta", 0) or 0)
        self.speed_label.setText(human_speed(speed))
        self.eta_label.setText(human_duration(eta) if eta and eta > 0 else "")

    def _on_completed(self, path: str) -> None:
        self.final_path = Path(path)
        self._set_status(ST_COMPLETED)
        self.progress_bar.setValue(100)
        self.percent_label.setText("100%")
        self.speed_label.setText("Done")
        self.eta_label.setText("")
        self.open_btn.setEnabled(True)
        self.folder_btn.setEnabled(True)
        self.pause_btn.hide()
        self.cancel_btn.hide()

    def _on_failed(self, message: str, detail: str) -> None:
        self._failed_detail = detail or message
        self._set_status(ST_FAILED)
        self.error_label.setText(message)
        self.error_label.show()
        self._set_controls_enabled(False)
        self.retry_btn.setEnabled(True)
        self.cancel_btn.setEnabled(True)

    def _on_stopped(self, reason: str) -> None:
        if reason == "cancel":
            self._set_status(ST_CANCELLED)
            self.error_label.setText("Download cancelled.")
            self.error_label.show()
            self._set_controls_enabled(False)

    def _toggle_pause(self) -> None:
        if self._paused:
            self.resumeRequested.emit(self)
        else:
            self.pauseRequested.emit(self)

    def set_paused(self, paused: bool) -> None:
        self._paused = paused
        if paused:
            self.pause_btn.setToolTip("Resume")
            self._set_status(ST_PAUSED)
        else:
            self.pause_btn.setToolTip("Pause")
            self._set_status(ST_DOWNLOADING)

    # ------------------------------------------------------------ helpers

    def _set_status(self, status: str) -> None:
        self.status_badge.setText(status_label(status))
        self.status_badge.setProperty("state", status)
        # QSS property changes need dynamic restyle
        self.status_badge.style().unpolish(self.status_badge)
        self.status_badge.style().polish(self.status_badge)

    def _set_controls_enabled(self, enabled: bool) -> None:
        self.pause_btn.setEnabled(enabled)
        self.cancel_btn.setEnabled(enabled)
        self.retry_btn.setEnabled(False)
        self.open_btn.setEnabled(False)
        self.folder_btn.setEnabled(False)

    def _show_in_folder(self) -> None:
        if not self.final_path or not self.final_path.exists():
            return
        path = self.final_path
        if sys.platform == "win32":
            os.startfile(path.parent)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path.parent)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])