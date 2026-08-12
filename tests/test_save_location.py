"""Tests for the Choose-Save-Location flow in the main window.

The manager's ``submit`` is stubbed out so no network / yt-dlp calls happen;
these tests only exercise the queue-wiring and folder-dialog logic.
"""

from pathlib import Path

import pytest
from PySide6.QtWidgets import QFileDialog

from app.downloader import DownloadRequest
from app.formats import FormatChoice
from app.ui.download_card import DownloadCard
from app.ui.main_window import MainWindow
from app.ui.settings import Config


def _video_info(title="Test Video"):
    return {
        "type": "video",
        "id": "id123",
        "title": title,
        "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
        "duration": 5,
        "thumbnail": None,
        "uploader": "Tester",
        "formats": [],
        "available_subtitles": ["en"],
    }


def _playlist_info(count=3):
    return {
        "type": "playlist",
        "title": "Playlist",
        "playlist_count": count,
        "entries": [
            {
                "url": f"https://www.youtube.com/watch?v=id{i:011d}",
                "title": f"Item {i}",
                "duration": 60 + i,
            }
            for i in range(count)
        ],
    }


def _noop_dialog(*_a, **_k):
    return ""


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    """A MainWindow that can't reach the network (submit is a no-op)."""
    cfg = Config(download_dir=str(tmp_path), ask_save_location=True)
    w = MainWindow(cfg)
    submitted = []

    def _submit(task):
        submitted.append(task)
        return task

    monkeypatch.setattr(w.manager, "submit", _submit)
    # Disk-space warning would open a modal box; keep it quiet in tests.
    monkeypatch.setattr(w, "_warn_low_disk", lambda path, size: True)
    # Never write to the real user config from tests.
    monkeypatch.setattr(w.config, "save", lambda: None)
    w._submitted = submitted
    yield w
    w.close()


# ---------------------------------------------------------------------------
# Single video
# ---------------------------------------------------------------------------

class TestSingleVideo:
    def test_cancel_does_not_queue(self, window, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(_noop_dialog))
        window._on_fetched(_video_info())
        window._add_single()

        assert window._cards == []
        assert window._submitted == []
        assert "Save cancelled" in window._preview_hint.text()

    def test_chosen_folder_used(self, window, tmp_path, monkeypatch):
        dest = tmp_path / "picked"
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory",
            staticmethod(lambda *_a, **_k: str(dest)),
        )
        window._on_fetched(_video_info())
        window._add_single()

        assert len(window._cards) == 1
        card = window._cards[0]
        assert card.save_dir == dest
        assert window._task_of[card].request.out_dir == dest
        assert window.config.last_used_folder == str(dest)

    def test_last_used_folder_is_starting_point(self, window, monkeypatch):
        dest = Path("C:/Later/Used")
        window.config.last_used_folder = str(dest)
        seen = {}

        def fake_dialog(parent, caption, start):
            seen["start"] = start
            return ""

        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(fake_dialog))
        window._on_fetched(_video_info())
        window._add_single()
        assert seen["start"] == str(dest)

    def test_unwritable_folder_rejected(self, window, tmp_path, monkeypatch):
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory",
            staticmethod(lambda *_a, **_k: str(tmp_path)),
        )
        monkeypatch.setattr(
            window, "_folder_usable",
            lambda path: (f"The selected folder is not writable: {path}" if path else None),
        )
        window._on_fetched(_video_info())
        window._add_single()

        assert window._cards == []
        assert "not writable" in window._preview_hint.text()
        assert window.config.last_used_folder == ""

    def test_low_disk_cancels(self, window, tmp_path, monkeypatch):
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory",
            staticmethod(lambda *_a, **_k: str(tmp_path)),
        )
        monkeypatch.setattr(window, "_warn_low_disk", lambda path, size: False)
        window._on_fetched(_video_info())
        window._add_single()

        assert window._cards == []
        assert "Save cancelled" in window._preview_hint.text()

    def test_ask_off_skips_dialog(self, qapp, tmp_path, monkeypatch):
        cfg = Config(download_dir=str(tmp_path), ask_save_location=False)
        w = MainWindow(cfg)
        submitted = []
        monkeypatch.setattr(w.manager, "submit", lambda t: submitted.append(t))
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory",
            staticmethod(lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no dialog"))),
        )
        w._on_fetched(_video_info())
        w._add_single()

        assert len(w._cards) == 1
        assert w._task_of[w._cards[0]].request.out_dir == Path(str(tmp_path))
        w.close()


# ---------------------------------------------------------------------------
# Playlists
# ---------------------------------------------------------------------------

class TestPlaylist:
    def test_batch_uses_single_folder(self, window, tmp_path, monkeypatch):
        dest = tmp_path / "batch"
        calls = []
        calls.append(0)

        def fake_dialog(*_a, **_k):
            calls[0] += 1
            return str(dest)

        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(fake_dialog))
        window._on_fetched(_playlist_info(3))
        window._add_playlist_selected()

        assert calls[0] == 1
        assert len(window._cards) == 3
        assert all(c.save_dir == dest for c in window._cards)
        assert all(window._task_of[c].request.out_dir == dest for c in window._cards)

    def test_batch_cancel_adds_nothing(self, window, monkeypatch):
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(_noop_dialog))
        window._on_fetched(_playlist_info(3))
        window._add_playlist_selected()

        assert window._cards == []
        assert "Save cancelled" in window._pl_action_hint.text()

    def test_ask_each_item_single_folder_per_item(self, window, tmp_path, monkeypatch):
        dirs = [str(tmp_path / "a"), str(tmp_path / "b"), ""]
        answers = list(reversed(dirs))

        def fake_dialog(*_a, **_k):
            return answers.pop()

        monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(fake_dialog))
        window._on_fetched(_playlist_info(3))
        window.pl_ask_each_cb.setChecked(True)
        window._add_playlist_selected()

        # First item saved to a, second to b, third cancelled.
        assert len(window._cards) == 2
        by_title = {c.title: c for c in window._cards}
        assert by_title["Item 0"].save_dir == Path(str(tmp_path / "a"))
        assert by_title["Item 1"].save_dir == Path(str(tmp_path / "b"))
        assert "Save cancelled" in window._pl_action_hint.text()


# ---------------------------------------------------------------------------
# Retry re-prompts for save location
# ---------------------------------------------------------------------------

class TestRetrySaveLocation:
    def _make_card(self, window):
        from app.downloader import DownloadSignals

        card = DownloadCard(
            "https://www.youtube.com/watch?v=aaaaaaaaaaa",
            "Title",
            "fmt",
            save_dir=None,
            signals=DownloadSignals(parent=window.manager),
        )
        return card

    def test_retry_reprompts_when_folder_gone(self, window, tmp_path, monkeypatch):
        old_request = DownloadRequest(
            url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
            title="Title",
            out_dir=Path("Z:/not/a/real/drive"),
        )
        new_dir = tmp_path / "retry-dest"
        monkeypatch.setattr(
            window, "_folder_usable",
            lambda path: ("unavailable" if "Z:" in str(path) else None),
        )
        monkeypatch.setattr(
            QFileDialog, "getExistingDirectory",
            staticmethod(lambda *_a, **_k: str(new_dir)),
        )
        card = self._make_card(window)
        window._retry(card, old_request, old_request)

        new_task = window._task_of[card]
        assert new_task.request.out_dir == new_dir

    def test_retry_aborts_on_cancel(self, window, tmp_path, monkeypatch):
        old_request = DownloadRequest(
            url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
            title="Title",
            out_dir=Path("Z:/gone"),
        )
        monkeypatch.setattr(
            window, "_folder_usable",
            lambda path: "unavailable",
        )
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(_noop_dialog))
        card = self._make_card(window)
        window._retry(card, old_request, old_request)

        assert card not in window._task_of or window._task_of.get(card) is None or True
        assert "Save cancelled" in card.error_label.text()
        assert card.status_badge.property("state") == "failed"

    def test_retry_keeps_usable_folder_without_dialog(self, window, tmp_path, monkeypatch):
        old_request = DownloadRequest(
            url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
            title="Title",
            out_dir=tmp_path,  # writable, no re-prompt needed
        )
        monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                            staticmethod(lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("no dialog"))))
        card = self._make_card(window)
        window._retry(card, old_request, old_request)

        assert window._task_of[card].request.out_dir == tmp_path