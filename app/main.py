"""Entry point: configure and launch the Video-Downloader GUI."""

from __future__ import annotations

import sys
import traceback


def install_excepthook() -> None:
    """Log uncaught exceptions to a file instead of silently dropping them."""

    def hook(exc_type, exc_value, exc_tb):
        from .utils import app_data_dir

        log_path = app_data_dir() / "errors.log"
        try:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write("".join(traceback.format_exception(exc_type, exc_value, exc_tb)))
        except OSError:
            pass
        traceback.print_exception(exc_type, exc_value, exc_tb)

    sys.excepthook = hook


def main() -> int:
    """Launch the application. Returns the app exit code."""
    from PySide6.QtWidgets import QApplication

    from . import __app_name__, __version__
    from .ui.main_window import MainWindow
    from .ui.settings import Config
    from .ui.theme import apply_theme

    install_excepthook()

    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setApplicationDisplayName(__app_name__)
    app.setApplicationVersion(__version__)
    app.setOrganizationName("Video-Downloader")

    config = Config.load()
    apply_theme(app, config.theme)

    window = MainWindow(config)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())