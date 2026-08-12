"""Settings dialog and JSON-backed app configuration."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ..downloader import ffmpeg_available, ffmpeg_install_hint
from ..utils import config_file, default_downloads_dir

# ---------------------------------------------------------------------------
# Configuration model
# ---------------------------------------------------------------------------

DEFAULT_SETTINGS: Dict = {
    "download_dir": "",
    "default_quality": "Best",
    "audio_format": "mp3",
    "audio_bitrate": "192",
    "max_concurrent": 3,
    "subtitle_language": "en",
    "embed_subtitles": False,
    "theme": "system",
    "ask_save_location": True,
    "last_used_folder": "",
}


@dataclass
class Config:
    download_dir: str = ""
    default_quality: str = "Best"
    audio_format: str = "mp3"
    audio_bitrate: str = "192"
    max_concurrent: int = 3
    subtitle_language: str = "en"
    embed_subtitles: bool = False
    theme: str = "system"
    ask_save_location: bool = True
    last_used_folder: str = ""

    # -- persistence -------------------------------------------------------

    @classmethod
    def load(cls, path: Optional[Path] = None) -> "Config":
        path = path or config_file()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    def save(self, path: Optional[Path] = None) -> None:
        path = path or config_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # -- derived helpers ---------------------------------------------------

    @property
    def resolved_download_dir(self) -> Path:
        if self.download_dir:
            return Path(self.download_dir).expanduser()
        return default_downloads_dir()

    def populate_from(self, data: Dict) -> None:
        for k, v in data.items():
            if hasattr(self, k):
                setattr(self, k, v)

    def to_mapping(self) -> Dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Settings dialog
# ---------------------------------------------------------------------------

class SettingsDialog(QDialog):
    """Dialog to edit persistent app settings."""

    def __init__(self, config: Config, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setModal(True)
        self.setMinimumWidth(520)
        self.config = Config(**asdict(config))
        self._ffmpeg_ok: Optional[bool] = None

        self._build_ui()
        self._populate()
        self._check_ffmpeg()

    # ------------------------------------------------------------- UI build

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(14)

        # ---- Downloads group ---------------------------------------------
        dl_group = QGroupBox("Downloads")
        dl_form = QFormLayout(dl_group)
        dl_form.setSpacing(10)

        self.dir_edit = QLineEdit()
        self.dir_edit.setPlaceholderText(str(default_downloads_dir()))
        browse_btn = QPushButton("Browse…")
        browse_btn.clicked.connect(self._pick_dir)
        open_btn = QPushButton("Open Folder")
        open_btn.clicked.connect(self._open_folder)

        dir_row = QHBoxLayout()
        dir_row.addWidget(self.dir_edit, 1)
        dir_row.addWidget(browse_btn)
        dir_row.addWidget(open_btn)
        dl_form.addRow("Download folder:", dir_row)

        self.quality_combo = QComboBox()
        self.quality_combo.addItems(
            ["Best", "1080p", "720p", "480p", "360p", "Audio Only"]
        )
        dl_form.addRow("Default video quality:", self.quality_combo)

        self.max_concurrent = QSpinBox()
        self.max_concurrent.setRange(1, 5)
        self.max_concurrent.setValue(3)
        dl_form.addRow("Max concurrent downloads:", self.max_concurrent)

        self.ask_save_cb = self._checkbox(
            "Ask where to save each download"
        )
        self.ask_save_cb.setToolTip(
            "When enabled, a folder picker appears each time you add an item "
            "to the queue. When disabled, downloads always go to the default folder."
        )
        dl_form.addRow("", self.ask_save_cb)
        root.addWidget(dl_group)

        # ---- Audio group ---------------------------------------------------
        audio_group = QGroupBox("Audio")
        audio_form = QFormLayout(audio_group)
        audio_form.setSpacing(10)

        self.audio_format_combo = QComboBox()
        self.audio_format_combo.addItems(["mp3", "m4a", "wav"])
        audio_form.addRow("Audio format:", self.audio_format_combo)

        self.audio_bitrate_combo = QComboBox()
        self.audio_bitrate_combo.addItems(
            ["Best", "320", "256", "192", "128", "96"]
        )
        audio_form.addRow("Bitrate (kbps):", self.audio_bitrate_combo)
        root.addWidget(audio_group)

        # ---- Subtitles group ----------------------------------------------
        sub_group = QGroupBox("Subtitles")
        sub_form = QFormLayout(sub_group)
        sub_form.setSpacing(10)

        self.sub_lang_combo = QComboBox()
        self.sub_lang_combo.addItems(
            ["en", "es", "fr", "de", "it", "pt", "ru", "ja", "ko", "hi", "auto"]
        )
        self.sub_lang_combo.setToolTip("Language code (ISO 639-1); 'auto' = YouTube auto-subs")
        sub_form.addRow("Default subtitle language:", self.sub_lang_combo)

        self.embed_audio_cb = self._checkbox("Auto-embed subtitles into the file")
        sub_form.addRow("", self.embed_audio_cb)
        root.addWidget(sub_group)

        # ---- Appearance ----------------------------------------------------
        app_group = QGroupBox("Appearance")
        app_form = QFormLayout(app_group)
        app_form.setSpacing(10)
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["Dark", "Light", "System"])
        app_form.addRow("Theme:", self.theme_combo)
        root.addWidget(app_group)

        # ---- ffmpeg status --------------------------------------------------
        ff_group = QGroupBox("ffmpeg")
        ff_row = QHBoxLayout(ff_group)
        self.ff_status_icon = QLabel()
        self.ff_status_icon.setFixedSize(20, 20)
        self.ff_status_label = QLabel("Checking…")
        self.ff_check_btn = QPushButton("Check again")
        self.ff_check_btn.clicked.connect(self._check_ffmpeg)
        self.ff_hint_btn = QLabel()
        self.ff_hint_btn.setOpenExternalLinks(True)
        self.ff_hint_btn.setTextInteractionFlags(Qt.TextBrowserInteraction)
        ff_row.addWidget(self.ff_status_icon)
        ff_row.addWidget(self.ff_status_label, 1)
        ff_row.addWidget(self.ff_hint_btn)
        ff_row.addWidget(self.ff_check_btn)
        root.addWidget(ff_group)

        # ---- Buttons -------------------------------------------------------
        buttons = QDialogButtonBox(
            QDialogButtonBox.Save | QDialogButtonBox.Cancel
        )
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons.accepted.connect(self._on_save)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)

    def _checkbox(self, text: str):
        from PySide6.QtWidgets import QCheckBox

        return QCheckBox(text)

    # ------------------------------------------------------------- helpers

    def _pick_dir(self) -> None:
        start = self.dir_edit.text() or str(default_downloads_dir())
        chosen = QFileDialog.getExistingDirectory(self, "Choose download folder", start)
        if chosen:
            self.dir_edit.setText(chosen)

    def _open_folder(self) -> None:
        path = Path(self.dir_edit.text() or "").expanduser()
        if not path.exists():
            path = self.config.resolved_download_dir
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(Path(str(path)).as_uri())

    def _check_ffmpeg(self) -> None:
        ok = ffmpeg_available()
        self._ffmpeg_ok = ok
        if ok:
            self.ff_status_icon.setText("✅")
            self.ff_status_label.setText("ffmpeg is installed")
            self.ff_hint_btn.setText("")
        else:
            self.ff_status_icon.setText("❌")
            self.ff_status_label.setText("ffmpeg is missing — some formats need it to merge audio/video.")
            self.ff_hint_btn.setText(f'<a href="https://ffmpeg.org/download.html">{ffmpeg_install_hint()}</a>')

    # ------------------------------------------------------------- populate

    def _populate(self) -> None:
        cfg = self.config
        self.dir_edit.setText(cfg.download_dir)
        idx = self.quality_combo.findText(cfg.default_quality)
        self.quality_combo.setCurrentIndex(max(0, idx))
        self.max_concurrent.setValue(int(cfg.max_concurrent))
        aidx = self.audio_format_combo.findText(cfg.audio_format)
        self.audio_format_combo.setCurrentIndex(max(0, aidx))
        bidx = self.audio_bitrate_combo.findText(cfg.audio_bitrate)
        if bidx >= 0:
            self.audio_bitrate_combo.setCurrentIndex(bidx)
        lidx = self.sub_lang_combo.findText(cfg.subtitle_language)
        self.sub_lang_combo.setCurrentIndex(max(0, lidx))
        self.embed_audio_cb.setChecked(cfg.embed_subtitles)
        self.ask_save_cb.setChecked(cfg.ask_save_location)
        tradition = {"Dark": "dark", "Light": "light", "System": "system"}
        tidx = self.theme_combo.findText(next(k for k, v in tradition.items() if v == cfg.theme))
        if tidx < 0:
            tidx = 2
        self.theme_combo.setCurrentIndex(tidx)

    def _on_save(self) -> None:
        tradition = {"dark": "Dark", "light": "Light", "system": "System"}
        self.config.download_dir = self.dir_edit.text().strip()
        self.config.default_quality = self.quality_combo.currentText()
        self.config.max_concurrent = self.max_concurrent.value()
        self.config.audio_format = self.audio_format_combo.currentText().lower()
        self.config.audio_bitrate = self.audio_bitrate_combo.currentText()
        self.config.subtitle_language = self.sub_lang_combo.currentText()
        self.config.embed_subtitles = self.embed_audio_cb.isChecked()
        self.config.ask_save_location = self.ask_save_cb.isChecked()
        self.config.theme = next(k for k, v in tradition.items() if v == self.theme_combo.currentText())
        self.config.save()
        self.accept()