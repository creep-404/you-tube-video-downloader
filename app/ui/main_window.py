"""Main application window: URL bar, preview panel, download queue, status bar."""

from __future__ import annotations

import os
import shutil
import webbrowser
from dataclasses import replace
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..downloader import (
    ST_DOWNLOADING,
    ST_PROCESSING,
    DownloadManager,
    DownloadRequest,
    DownloadSignals,
    DownloadTask,
    fetch_info,
)
from ..formats import (
    FormatChoice,
    build_quality_choices,
    default_choices,
    resolve_choice,
)
from ..utils import (
    classify_url,
    ensure_dir,
    human_bytes,
    human_duration,
)
from .download_card import DownloadCard, ThumbnailLabel
from .icons import icon_button, reload_theme_cache, theme_icon
from .settings import Config, SettingsDialog
from .theme import palette_for, resolve_theme

# Data role on combo items holding the matching FormatChoice (None => audio-only)
FORMAT_ROLE = Qt.UserRole + 7


class FetchThread(QThread):
    """Runs ``fetch_info`` off the UI thread."""

    fetched = Signal(dict)
    fetchFailed = Signal(str)

    def __init__(self, url: str, *, playlist: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._url = url
        self._playlist = playlist

    def run(self) -> None:  # noqa: D102
        try:
            info = fetch_info(self._url, playlist=self._playlist)
        except RuntimeError as exc:
            self.fetchFailed.emit(str(exc))
        else:
            self.fetched.emit(info)


class MainWindow(QWidget):
    """Main window of the application."""

    def __init__(self, config: Config, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("root")
        self.config = config
        self._preview_info: Optional[dict] = None
        self._cards: List[DownloadCard] = []
        self._task_of: Dict[DownloadCard, DownloadTask] = {}
        self._fetch_thread: Optional[FetchThread] = None
        self._current_palette = palette_for(self.config.theme)
        self._save_cancel_reason: Optional[str] = None

        self.manager = DownloadManager(max_concurrent=self.config.max_concurrent)

        self._build_ui()
        self._apply_theme(resolve_theme(self.config.theme))
        self.setAcceptDrops(True)
        self._install_status_timer()

    # ------------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        self.setWindowTitle("Video-Downloader")
        self.setWindowIcon(icon_button("app", "Video-Downloader").icon())
        self.setMinimumSize(760, 540)
        self.resize(980, 720)

        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(14, 14, 14, 8)
        root_layout.setSpacing(10)

        # ---- Top bar ------------------------------------------------------
        top = QHBoxLayout()
        top.setSpacing(10)

        self.url_input = QLineEdit()
        self.url_input.setPlaceholderText(
            "Paste a YouTube video or playlist URL…  (or drop it here)"
        )
        self.url_input.returnPressed.connect(self._on_fetch)
        top.addWidget(self.url_input, 1)

        self.paste_btn = icon_button("paste", "Paste from clipboard", size=18)
        self.paste_btn.clicked.connect(self._paste_url)
        top.addWidget(self.paste_btn)

        self.fetch_btn = QPushButton("Fetch")
        self.fetch_btn.setObjectName("primary")
        self.fetch_btn.clicked.connect(self._on_fetch)
        top.addWidget(self.fetch_btn)

        self.settings_btn = icon_button("settings", "Settings", size=18)
        self.settings_btn.clicked.connect(self.open_settings)
        top.addWidget(self.settings_btn)

        root_layout.addLayout(top)

        # ---- Preview panel (collapsible) -----------------------------------
        self.preview_frame = QFrame()
        self.preview_frame.setObjectName("card")
        self._preview_layout = QVBoxLayout(self.preview_frame)
        self._preview_layout.setContentsMargins(16, 12, 16, 12)
        self._preview_layout.setSpacing(10)
        self.preview_frame.hide()
        root_layout.addWidget(self.preview_frame)

        # ---- Queue ---------------------------------------------------------
        queue_header = QHBoxLayout()
        queue_title = QLabel("Queue")
        queue_title.setObjectName("sectionLabel")
        queue_header.addWidget(queue_title)
        self.queue_hint = QLabel("No downloads yet — paste a URL above.")
        self.queue_hint.setObjectName("metaLabel")
        queue_header.addWidget(self.queue_hint)
        queue_header.addStretch(1)

        body = QVBoxLayout()
        body.setSpacing(8)
        body.addLayout(queue_header)

        self.queue_scroll = QScrollArea()
        self.queue_scroll.setWidgetResizable(True)
        self.queue_scroll.setFrameShape(QFrame.NoFrame)
        self.queue_widget = QWidget()
        self.queue_layout = QVBoxLayout(self.queue_widget)
        self.queue_layout.setContentsMargins(0, 0, 8, 0)
        self.queue_layout.setSpacing(10)
        self.queue_layout.addStretch(1)
        self.queue_scroll.setWidget(self.queue_widget)
        body.addWidget(self.queue_scroll, 1)

        root_layout.addLayout(body, 1)

        # ---- Bottom toolbar ------------------------------------------------
        self._build_toolbar(root_layout)

        # ---- Status row ----------------------------------------------------
        self.status_row = QHBoxLayout()
        self.status_row.setSpacing(18)
        self.active_label = self._make_stat_label("0 active")
        self.speed_label = self._make_stat_label("0 B/s")
        self.disk_label = self._make_stat_label("")
        self.status_row.addStretch(1)
        root_layout.addLayout(self.status_row)

    def _make_stat_label(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("statLabel")
        self.status_row.addWidget(label)
        return label

    def _build_toolbar(self, root_layout: QVBoxLayout) -> None:
        bar = QFrame()
        bar.setObjectName("card")
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(8)

        self.pause_all_btn = self._tool_button("pause", "Pause All")
        self.resume_all_btn = self._tool_button("play", "Resume All")
        self.clear_btn = self._tool_button("trash", "Clear Completed")
        self.folder_btn = self._tool_button("folder", "Open Downloads")
        self.ffmpeg_btn = self._tool_button("warn", "ffmpeg status")

        for b in (self.pause_all_btn, self.resume_all_btn, self.clear_btn,
                  self.folder_btn, self.ffmpeg_btn):
            row.addWidget(b)
        row.addStretch(1)

        self.pause_all_btn.clicked.connect(self._pause_all)
        self.resume_all_btn.clicked.connect(self._resume_all)
        self.clear_btn.clicked.connect(self._clear_completed)
        self.folder_btn.clicked.connect(self._open_downloads_folder)
        self.ffmpeg_btn.clicked.connect(self.open_settings)

        # buttons whose icons need re-tinting on theme change: (widget, icon-name)
        self._theme_sensitive = [
            (self.paste_btn, "paste"),
            (self.settings_btn, "settings"),
            (self.pause_all_btn, "pause"),
            (self.resume_all_btn, "play"),
            (self.clear_btn, "trash"),
            (self.folder_btn, "folder"),
            (self.ffmpeg_btn, "warn"),
        ]
        root_layout.addWidget(bar)

    def _tool_button(self, icon_name: str, text: str) -> QPushButton:
        btn = QPushButton(text)
        btn.setIcon(icon_button(icon_name, text).icon())
        return btn

    # --------------------------------------------------------------- fetch

    def _on_fetch(self) -> None:
        url = self.url_input.text().strip()
        if not url:
            return
        kind = classify_url(url)
        if kind == "invalid":
            self._show_preview_error("That doesn't look like a valid YouTube URL.")
            return

        self._set_fetching(True)
        self._fetch_thread = FetchThread(url, playlist=(kind == "playlist"), parent=self)
        self._fetch_thread.fetched.connect(self._on_fetched)
        self._fetch_thread.fetchFailed.connect(self._on_fetch_failed)
        self._fetch_thread.finished.connect(lambda: self._set_fetching(False))
        self._fetch_thread.start()

    def _paste_url(self) -> None:
        text = QApplication.clipboard().text().strip()
        if text:
            self.url_input.setText(text)
            self._on_fetch()

    def _set_fetching(self, fetching: bool) -> None:
        self.fetch_btn.setEnabled(not fetching)
        self.fetch_btn.setText("Fetch…" if fetching else "Fetch")

    # --------------------------------------------------------------- slots

    def _on_fetched(self, info: dict) -> None:
        self._reset_preview()
        self._preview_info = info
        if info["type"] == "playlist":
            self._build_playlist_preview(info)
        else:
            self._build_video_preview(info)
        self.preview_frame.show()

    def _on_fetch_failed(self, message: str) -> None:
        self._show_preview_error(message)

    def _show_preview_error(self, message: str) -> None:
        self._reset_preview()
        label = QLabel(message)
        label.setObjectName("errorLabel")
        label.setWordWrap(True)
        self._preview_layout.addWidget(label)
        self.preview_frame.show()

    def _reset_preview(self) -> None:
        while self._preview_layout.count():
            item = self._preview_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        self._preview_info = None

    # ------------------------------------------------------- video preview

    def _build_video_preview(self, info: dict) -> None:
        top = QHBoxLayout()
        top.setSpacing(14)

        thumb = ThumbnailLabel(96)
        thumb.load(info.get("thumbnail"), info.get("title", ""))
        top.addWidget(thumb, 0, Qt.AlignTop)

        meta = QVBoxLayout()
        title = QLabel(info.get("title", "Untitled"))
        title.setObjectName("titleLabel")
        title.setWordWrap(True)
        title.setToolTip(info.get("title", ""))
        meta.addWidget(title)

        duration = human_duration(info.get("duration"))
        uploader = info.get("uploader") or "Unknown uploader"
        sub = QLabel(f"{duration}  ·  {uploader}")
        sub.setObjectName("metaLabel")
        meta.addWidget(sub)
        meta.addStretch(1)
        top.addLayout(meta, 1)

        hide_btn = icon_button("cancel", "Hide preview")
        hide_btn.clicked.connect(self.preview_frame.hide)
        top.addWidget(hide_btn, 0, Qt.AlignTop)

        self._preview_layout.addLayout(top)

        # ---- options row
        options = QHBoxLayout()
        options.setSpacing(10)

        choices = build_quality_choices(info.get("formats") or []) or default_choices()
        self._video_choices = choices
        self.format_combo = self._build_format_combo(choices)
        options.addWidget(self.format_combo, 1)

        self.subtitle_check = QCheckBox("Subtitles")
        self.subtitle_check.stateChanged.connect(self._sync_subtitle_lang)
        options.addWidget(self.subtitle_check)

        self.sub_lang_combo = QComboBox()
        langs = list(info.get("available_subtitles") or []) or ["en"]
        self.sub_lang_combo.addItems(langs)
        self.sub_lang_combo.setEnabled(False)
        options.addWidget(self.sub_lang_combo)

        self._preview_layout.addLayout(options)

        # ---- action row
        actions = QHBoxLayout()
        hint = QLabel("Pick a format, then add it to the queue.")
        hint.setObjectName("metaLabel")
        self._preview_hint = hint
        actions.addWidget(hint)
        actions.addStretch(1)
        add_btn = QPushButton("Add to Queue")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_single)
        actions.addWidget(add_btn)
        self._preview_layout.addLayout(actions)

    def _build_format_combo(self, choices: List[FormatChoice]) -> QComboBox:
        combo = QComboBox()
        for c in choices:
            text = c.label + (f"  ({c.size_label})" if c.size_label else "")
            combo.addItem(text)
            combo.setItemData(combo.count() - 1, c, FORMAT_ROLE)
        combo.setCurrentIndex(self._index_for_quality(combo, choices))
        return combo

    def _index_for_quality(self, combo: QComboBox, choices: List[FormatChoice]) -> int:
        """Map the configured default quality onto a combo index.

        Index 0 is 'Best' (maximum quality); the last entry is audio-only.
        """
        quality = self.config.default_quality
        if quality == "Audio Only":
            return combo.count() - 1
        target = None
        for q in ("2160", "1440", "1080", "720", "480", "360", "240"):
            if quality.startswith(q):
                target = int(q)
                break
        if quality == "Best" or target is None:
            return 0
        best = -1
        best_h = 10 ** 9
        for i, c in enumerate(choices):
            h = c.height or 0
            if h and h <= target and (target - h) < best_h:
                best_h, best = target - h, i
        if best < 0:  # nothing ≤ target: use the smallest video entry
            smallest = -1
            smallest_h = 10 ** 9
            for i, c in enumerate(choices):
                h = c.height or 0
                if h and h < smallest_h:
                    smallest_h, smallest = h, i
            best = smallest
        return best

    def _selected_choice(self) -> FormatChoice:
        """Choice currently selected in the video preview combo."""
        choice = self.format_combo.currentData(FORMAT_ROLE)
        if choice is None:  # defensive: never happens with quality choices
            return resolve_choice(self._video_choices)
        return choice

    def _sync_subtitle_lang(self, state: int) -> None:
        self.sub_lang_combo.setEnabled(bool(state))

    # --------------------------------------------------- playlist preview

    def _build_playlist_preview(self, info: dict) -> None:
        header = QHBoxLayout()
        title = QLabel(info.get("title", "Playlist"))
        title.setObjectName("titleLabel")
        title.setWordWrap(True)
        header.addWidget(title, 1)
        hide_btn = icon_button("cancel", "Hide preview")
        hide_btn.clicked.connect(self.preview_frame.hide)
        header.addWidget(hide_btn, 0, Qt.AlignTop)
        self._preview_layout.addLayout(header)

        count = info.get("playlist_count") or len(info["entries"])
        meta = QLabel(f"Playlist · {count} items")
        meta.setObjectName("metaLabel")
        self._preview_layout.addWidget(meta)

        # ---- select-all row
        sel_row = QHBoxLayout()
        self._pl_items: List[QListWidgetItem] = []
        select_all = QPushButton("Select All")
        select_none = QPushButton("Select None")
        select_all.clicked.connect(lambda: self._set_all_checked(True))
        select_none.clicked.connect(lambda: self._set_all_checked(False))
        sel_row.addWidget(select_all)
        sel_row.addWidget(select_none)
        sel_row.addStretch(1)
        self.pl_ask_each_cb = QCheckBox("Ask for each item individually")
        self.pl_ask_each_cb.setToolTip(
            "Pick a save location for every selected item instead of one folder "
            "for the whole batch."
        )
        sel_row.addWidget(self.pl_ask_each_cb)
        self._preview_layout.addLayout(sel_row)

        # ---- checklist
        self._pl_list = QListWidget()
        self._pl_list.setMaximumHeight(240)
        for entry in info["entries"]:
            t = entry.get("title", "Untitled")
            dur = entry.get("duration")
            label = f"{t}   —   {human_duration(dur)}" if dur else t
            item = QListWidgetItem(label)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked)
            item.setData(Qt.UserRole, entry.get("url"))
            item.setData(Qt.UserRole + 1, t)
            item.setToolTip(t)
            self._pl_list.addItem(item)
            self._pl_items.append(item)
        self._preview_layout.addWidget(self._pl_list)

        # ---- format row
        first = (info["entries"] or [{}])[0]
        self._playlist_choices = (
            build_quality_choices(first.get("formats") or [])
            if first.get("formats") else default_choices()
        ) or default_choices()

        fmt_row = QHBoxLayout()
        self.pl_format_combo = self._build_format_combo(self._playlist_choices)
        fmt_row.addWidget(self.pl_format_combo, 1)

        self.pl_sub_check = QCheckBox("Subtitles")
        self.pl_sub_lang = QComboBox()
        self.pl_sub_check.stateChanged.connect(
            lambda st: self.pl_sub_lang.setEnabled(bool(st))
        )
        self.pl_sub_lang.addItems(["en", "es", "fr", "de", "pt", "ru", "ja"])
        self.pl_sub_lang.setEnabled(False)
        fmt_row.addWidget(self.pl_sub_check)
        fmt_row.addWidget(self.pl_sub_lang)
        self._preview_layout.addLayout(fmt_row)

        # ---- action row
        action_row = QHBoxLayout()
        self._pl_count_label = QLabel("")
        self._pl_count_label.setObjectName("metaLabel")
        self._pl_action_hint = QLabel("")
        self._pl_action_hint.setObjectName("metaLabel")
        action_row.addWidget(self._pl_count_label)
        action_row.addWidget(self._pl_action_hint)
        action_row.addStretch(1)
        add_btn = QPushButton("Add Selected to Queue")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_playlist_selected)
        action_row.addWidget(add_btn)
        self._preview_layout.addLayout(action_row)
        self._update_pl_count()

    def _set_all_checked(self, checked: bool) -> None:
        state = Qt.Checked if checked else Qt.Unchecked
        for item in self._pl_items:
            item.setCheckState(state)
        self._update_pl_count()

    def _update_pl_count(self) -> None:
        n = sum(1 for it in self._pl_items if it.checkState() == Qt.Checked)
        if hasattr(self, "_pl_count_label") and self._pl_count_label:
            self._pl_count_label.setText(f"{n} selected")

    def _add_playlist_selected(self) -> None:
        info = self._preview_info
        if not info or not hasattr(self, "_pl_items"):
            return
        choice = self.pl_format_combo.currentData(FORMAT_ROLE) or resolve_choice(self._playlist_choices)
        audio_only = choice.kind == "audio"
        subtitle = self.pl_sub_check.isChecked()
        lang = self.pl_sub_lang.currentText()
        ask_each = self.pl_ask_each_cb.isChecked()
        total = len(self._pl_items)
        selected = [it for it in self._pl_items if it.checkState() == Qt.Checked]

        batch_dir: Optional[Path] = None
        if not ask_each and self.config.ask_save_location:
            if not selected:
                self._update_pl_count()
                return
            batch_dir = self._resolve_output_dir(choice)
            if batch_dir is None:
                self._flash_save_cancelled()
                return

        added = 0
        for i, item in enumerate(selected):
            item_dir: Optional[Path] = batch_dir
            if ask_each:
                item_dir = self._resolve_output_dir(choice)
                if item_dir is None:
                    self._flash_save_cancelled(one_of_many=True)
                    continue
            url = item.data(Qt.UserRole)
            title = item.data(Qt.UserRole + 1) or "Untitled"
            self._queue(url, title, choice,
                        audio_only=audio_only, subtitle=subtitle, lang=lang,
                        out_dir=item_dir,
                        playlist_index=added, playlist_count=total)
            added += 1
        self._update_pl_count()

    # -------------------------------------------------------------- queue

    def _add_single(self) -> None:
        info = self._preview_info
        if not info:
            return
        choice = self._selected_choice()
        audio_only = choice.kind == "audio"
        subtitle = self.subtitle_check.isChecked()
        lang = self.sub_lang_combo.currentText() or "en"
        out_dir = self._resolve_output_dir(choice)
        if out_dir is None:
            self._flash_save_cancelled()
            return
        self._queue(
            info.get("url"),
            info.get("title", "Untitled"),
            choice,
            audio_only=audio_only,
            subtitle=subtitle,
            lang=lang,
            out_dir=out_dir,
        )

    # -- save-location helpers -------------------------------------------

    def _resolve_output_dir(self, choice: FormatChoice) -> Optional[Path]:
        """Return the destination folder for a download.

        Returns ``None`` when the user cancels the folder dialog or the chosen
        folder is unusable / has too little free space. A precise reason is
        stored in ``self._save_cancel_reason`` for the caller to display.
        """
        if not self.config.ask_save_location:
            return ensure_dir(self.config.resolved_download_dir)
        path = self._pick_folder()
        if path is None:
            return None
        if not self._warn_low_disk(path, choice.filesize):
            self._save_cancel_reason = "Save cancelled — not enough free space on the chosen drive."
            return None
        return path

    def _pick_folder(self) -> Optional[Path]:
        """Show the native folder picker (starting from the last-used folder).

        Validates writability; returns the chosen path or ``None`` on cancel.
        """
        start = self.config.last_used_folder or str(self.config.resolved_download_dir)
        chosen = QFileDialog.getExistingDirectory(self, "Choose save location", start)
        if not chosen:
            return None
        path = Path(chosen)
        error = self._folder_usable(path)
        if error:
            self._save_cancel_reason = error
            return None
        self.config.last_used_folder = str(path)
        self.config.save()
        return path

    def _folder_usable(self, path: Path) -> Optional[str]:
        """Return an error string if ``path`` can't be written to, else None."""
        try:
            ensure_dir(path)
            probe = path / f".probe-{os.getpid()}"
            probe.touch(exist_ok=True)
            probe.unlink(missing_ok=True)
        except PermissionError:
            return f"The selected folder is not writable: {path}"
        except OSError as exc:
            return f"Cannot write to the selected folder ({exc})."
        return None

    def _warn_low_disk(self, path: Path, estimated_size: Optional[float]) -> bool:
        """Warn when the estimated download size exceeds free space on ``path``.

        Returns True to continue, False to cancel (user picked No).
        """
        if not estimated_size or estimated_size <= 0:
            return True
        try:
            usage = shutil.disk_usage(path)
        except OSError:
            return True
        if estimated_size < usage.free:
            return True
        needed = human_bytes(estimated_size)
        available = human_bytes(usage.free)
        answer = QMessageBox.warning(
            self,
            "Not enough free space",
            f"{available} free on {path}, but the selected format needs ~{needed}.\n"
            f"Continue anyway?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        return answer == QMessageBox.Yes

    def _flash_save_cancelled(self, one_of_many: bool = False) -> None:
        """Show why the save was cancelled (or a generic line) in the preview."""
        message = self._save_cancel_reason or (
            "Save cancelled for one item — it was not added." if one_of_many
            else "Save cancelled — nothing added to the queue."
        )
        self._save_cancel_reason = None
        self._flash_preview_message(message)

    def _flash_preview_message(self, text: str) -> None:
        """Show a brief inline message in the preview panel, then revert."""
        video_hint = getattr(self, "_preview_hint", None)
        if video_hint is not None:
            self._preview_hint.setText(text)
            QTimer.singleShot(
                4500,
                lambda: self._preview_hint.setText(
                    "Pick a format, then add it to the queue."
                ),
            )
        pl_hint = getattr(self, "_pl_action_hint", None)
        if pl_hint is not None:
            self._pl_action_hint.setText(text)
            QTimer.singleShot(4500, lambda: self._pl_action_hint.setText(""))

    def _queue(self, url: str, title: str, choice: FormatChoice, *,
               audio_only: bool, subtitle: bool, lang: str,
               out_dir: Optional[Path] = None,
               playlist_index: int = 0, playlist_count: int = 0) -> DownloadCard:
        out_dir = out_dir or ensure_dir(self.config.resolved_download_dir)
        request = DownloadRequest(
            url=url,
            title=title,
            choice=choice,
            audio_only=audio_only,
            audio_format=self.config.audio_format,
            audio_bitrate=self.config.audio_bitrate,
            out_dir=out_dir,
            subtitles=subtitle,
            subtitle_language=lang,
            embed_subtitles=self.config.embed_subtitles,
            playlist_index=playlist_index,
            playlist_count=playlist_count,
        )
        signals = DownloadSignals(parent=self.manager)
        task = DownloadTask(request, signals)
        self.manager.submit(task)

        size_hint = choice.size_label
        sub_line = choice.label + (f"  ·  ~{size_hint}" if size_hint else "")
        card = DownloadCard(url=url, title=title, subtitle=sub_line,
                            save_dir=out_dir, signals=signals)
        if self._preview_info and self._preview_info["type"] == "video":
            card.set_thumbnail(self._preview_info.get("thumbnail"))

        card.pauseRequested.connect(lambda _card, t=task: t.pause())
        card.resumeRequested.connect(lambda _card, t=task: t.resume())
        card.cancelRequested.connect(lambda c, t=task, card_=card: self._cancel_task(t, card_))
        card.retryRequested.connect(lambda c, t=task, r=request, card_=card: self._retry(card_, t, r))
        card.openRequested.connect(lambda c: self._open_file(c))

        self._cards.insert(0, card)
        self._task_of[card] = task
        self.queue_layout.insertWidget(0, card)
        self.queue_hint.hide()
        return card

    # ---------------------------------------------------------- task actions

    def _cancel_task(self, task: DownloadTask, card: DownloadCard) -> None:
        task.cancel()
        card._paused = False

    def _retry(self, card: DownloadCard, old_task: DownloadTask,
               request: DownloadRequest) -> None:
        out_dir = request.out_dir
        if not self.config.ask_save_location:
            # Keep the previous behavior: always default / survive a missing folder.
            try:
                ensure_dir(out_dir)
            except OSError:
                out_dir = ensure_dir(self.config.resolved_download_dir)
        elif self._folder_usable(out_dir) is not None:
            # Original folder is unusable/disconnected → re-prompt for a new one.
            chosen = self._pick_folder()
            if chosen is None:
                card.error_label.setText("Save cancelled — retry aborted.")
                card.error_label.show()
                card._set_status("failed")
                card.retry_btn.setEnabled(True)
                return
            out_dir = chosen

        request = replace(request, out_dir=out_dir)
        signals = DownloadSignals(parent=self.manager)
        new_task = DownloadTask(request, signals)
        card.signals = signals
        card._wire_signals()
        card.error_label.hide()
        card._set_controls_enabled(True)
        self._task_of[card] = new_task
        self.manager.submit(new_task)

    def _open_file(self, card: DownloadCard) -> None:
        if card.final_path and card.final_path.exists():
            webbrowser.open(card.final_path.as_uri())

    # ------------------------------------------------------------- toolbar

    def _pause_all(self) -> None:
        self.manager.pause_all()
        for card in self._cards:
            card.set_paused(True)

    def _resume_all(self) -> None:
        self.manager.resume_all()
        for card in self._cards:
            card.set_paused(False)

    def _clear_completed(self) -> None:
        keep: List[DownloadCard] = []
        for card in self._cards:
            task = self._task_of.get(card)
            active = bool(task and not task.stop_event.is_set() and not task._paused.is_set())
            if active:
                keep.append(card)
                continue
            self.queue_layout.removeWidget(card)
            card.deleteLater()
        self._cards = keep
        if not self._cards:
            self.queue_hint.show()

    def _open_downloads_folder(self) -> None:
        path = ensure_dir(self.config.resolved_download_dir)
        webbrowser.open(path.as_uri())

    def open_settings(self) -> None:
        dialog = SettingsDialog(self.config, parent=self)
        if dialog.exec():
            self.config = dialog.config
            self.manager.set_max_concurrent(self.config.max_concurrent)
            self._apply_theme(resolve_theme(self.config.theme))

    # ------------------------------------------------------------- theme

    def _apply_theme(self, theme: str) -> None:
        from .theme import apply_theme

        apply_theme(QApplication.instance(), theme)
        reload_theme_cache()
        for widget, name in self._theme_sensitive:
            widget.setIcon(theme_icon(name, widget.iconSize().width(), widget))
        for card in self._cards:
            card.refresh_icons()

    # -------------------------------------------------------------- status

    def _install_status_timer(self) -> None:
        from PySide6.QtCore import QTimer

        self._status_timer = QTimer(self)
        self._status_timer.setInterval(500)
        self._status_timer.timeout.connect(self._update_status)
        self._status_timer.start()

    def _update_status(self) -> None:
        active = 0
        total_speed = 0.0
        for card in self._cards:
            state = card.status_badge.property("state")
            if state in (ST_DOWNLOADING, ST_PROCESSING):
                active += 1
            speed = float(card._last_progress.get("speed", 0) or 0)
            total_speed += speed
        self.active_label.setText(f"{active} active")
        self.speed_label.setText(human_bytes(total_speed) + "/s")
        try:
            usage = shutil.disk_usage(self.config.resolved_download_dir)
            self.disk_label.setText(f"{human_bytes(usage.free)} free in downloads")
        except OSError:
            self.disk_label.setText("")

    # ------------------------------------------------------------ drag-drop

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        urls = event.mimeData().urls()
        if not urls:
            return
        url = urls[0].toString()
        if classify_url(url) == "invalid":
            self._show_preview_error("That doesn't look like a valid YouTube URL.")
            return
        self.url_input.setText(url)
        self._on_fetch()
        event.acceptProposedAction()