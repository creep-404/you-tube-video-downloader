"""Tests for app/downloader.py — yt-dlp and network calls are mocked."""

import threading
from dataclasses import replace
from pathlib import Path
from typing import Callable, List
from unittest.mock import patch

import pytest

from app import downloader as dl
from app.formats import FormatChoice


def _make_request(tmp_path: Path, *, selector: str = "bestvideo+bestaudio/best") -> dl.DownloadRequest:
    """A merge-requiring download request rooted in ``tmp_path``."""
    return dl.DownloadRequest(
        url="https://www.youtube.com/watch?v=abc123defgh",
        title="My Test Video",
        choice=FormatChoice(
            label="144p MP4 (with audio)",
            selector=selector,
            kind="combined",
            height=144,
        ),
        audio_only=False,
        out_dir=tmp_path,
    )


def _fake_ydl(download_impl: Callable) -> type:
    """Build a `yt_dlp.YoutubeDL` stand-in whose ``download`` runs ``impl``."""

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def download(self, urls):
            return download_impl(self, urls)

    return FakeYDL


class CapturedSignals:
    """Collects every signal a DownloadSignals instance emits."""

    def __init__(self) -> None:
        self.started: List[tuple] = []
        self.progress: List[dict] = []
        self.completed: List[str] = []
        self.failed: List[tuple] = []
        self.stopped: List[str] = []

    def bind(self, signals: dl.DownloadSignals) -> None:
        signals.started.connect(lambda title, status: self.started.append((title, status)))
        signals.progress.connect(lambda d: self.progress.append(d))
        signals.completed.connect(lambda path: self.completed.append(path))
        signals.failed.connect(lambda msg, detail: self.failed.append((msg, detail)))
        signals.stopped.connect(lambda reason: self.stopped.append(reason))


def _run_task(request: dl.DownloadRequest, download_impl: Callable,
              *, ffmpeg: bool = True) -> CapturedSignals:
    """Run DownloadTask.run() synchronously against a mocked yt-dlp."""
    signals = dl.DownloadSignals()
    captured = CapturedSignals()
    captured.bind(signals)
    task = dl.DownloadTask(request, signals)
    with patch("app.downloader.ffmpeg_available", return_value=ffmpeg), \
            patch("app.downloader.yt_dlp.YoutubeDL", _fake_ydl(download_impl)):
        task.run()
    return captured


class TestDownloadTaskStatus:
    """Regression tests for the false-``Completed`` bug.

    ``Completed`` may only ever be claimed after the output file verifiably
    exists on disk with nonzero size; otherwise the task must be ``Failed``.
    """

    def test_download_returns_ok_but_no_file_emits_failed_not_completed(self, tmp_path):
        # yt-dlp reports success, but postprocessing (ffmpeg merge) silently
        # produced nothing on disk. The task must NOT claim "Completed".
        captured = _run_task(
            _make_request(tmp_path),
            download_impl=lambda self, urls: None,
        )
        assert not captured.completed
        assert captured.failed, "a missing output file must surface as a failure"
        message, detail = captured.failed[-1]
        assert message
        assert "no output file" in message.lower()

    def test_download_raises_mid_merge_emits_failed_not_completed(self, tmp_path):
        # The merge step raises (simulating an ffmpeg failure): status must be
        # a real failure with a non-empty message, never "Completed".
        def fail_mid_merge(self, urls):
            raise dl.yt_dlp.utils.DownloadError(
                "ERROR: Postprocessing: ffmpeg exited with code 1"
            )

        captured = _run_task(_make_request(tmp_path), fail_mid_merge)
        assert not captured.completed
        assert captured.failed, "a merge exception must surface as a failure"
        message, detail = captured.failed[-1]
        assert message and detail
        assert "ffmpeg" in message.lower()

    def test_unrelated_file_in_folder_does_not_fake_completion(self, tmp_path):
        # A stale media file from some OTHER download sitting in the folder must
        # never be claimed as this download's output.
        stale = tmp_path / "totally-different-video.mp4"
        stale.write_bytes(b"x" * 1024)

        captured = _run_task(
            _make_request(tmp_path),
            download_impl=lambda self, urls: None,
        )
        assert not captured.completed
        assert captured.failed
        assert "no output file" in captured.failed[-1][0].lower()

    def test_ffmpeg_preflight_refuses_merge_without_ffmpeg(self, tmp_path):
        # Format requires merging, but ffmpeg is missing: refuse up front and
        # never even attempt the download.
        invoked = []

        def download_impl(self, urls):
            invoked.append(urls)
            return None

        captured = _run_task(_make_request(tmp_path), download_impl, ffmpeg=False)
        assert invoked == [], "download() must not be called when ffmpeg is missing"
        assert not captured.completed
        assert captured.failed
        assert "ffmpeg" in captured.failed[-1][0].lower()

    def test_verified_output_file_emits_completed(self, tmp_path):
        # Positive control: when the output file truly exists on disk, the task
        # may claim "Completed" with that exact path.
        expected = tmp_path / "My Test Video.mp4"

        def download_impl(self, urls):
            expected.write_bytes(b"x" * 10)
            return None

        captured = _run_task(_make_request(tmp_path), download_impl)
        assert not captured.failed
        assert captured.completed == [str(expected)]

    def test_resolution_downgrade_surfaces_note_on_card(self, tmp_path):
        # User asked for 720p but only a 480p stream is resolveable: the card
        # must be told (progress "notice"), and the task still completes with the
        # honest lower-resolution file.
        expected = tmp_path / "My Test Video.mp4"
        request = replace(
            _make_request(tmp_path),
            choice=FormatChoice(
                label="720p MP4 (with audio)",
                selector="bestvideo[height<=720]+bestaudio/best[height<=720]",
                kind="combined",
                height=720,
            ),
        )

        def download_impl(self, urls):
            expected.write_bytes(b"x" * 10)
            for hook in self.opts["progress_hooks"]:
                hook({
                    "status": "finished",
                    "filename": str(expected),
                    "info_dict": {
                        "format_id": "p480",
                        "height": 480,
                        "filepath": str(expected),
                    },
                })
            return None

        captured = _run_task(request, download_impl)
        assert not captured.failed
        assert captured.completed == [str(expected)]
        notes = [p for p in captured.progress if p.get("notice")]
        assert notes, "a resolution downgrade must emit a notice on the card"
        assert "480p" in notes[-1]["notice"]
        assert "720p" in notes[-1]["notice"]

    def test_completed_requires_nonzero_size(self, tmp_path):
        # A zero-byte file is not a real output: must stay Failed.
        expected = tmp_path / "My Test Video.mp4"
        expected.write_bytes(b"")

        captured = _run_task(
            _make_request(tmp_path),
            download_impl=lambda self, urls: None,
        )
        assert not captured.completed
        assert captured.failed
        assert "no output file" in captured.failed[-1][0].lower()


class TestVerifyOutput:
    def test_accepts_candidate_from_hooks(self, tmp_path):
        task = dl.DownloadTask(_make_request(tmp_path), dl.DownloadSignals())
        target = tmp_path / "real.mp4"
        target.write_bytes(b"x" * 5)
        found = task._verify_output([target], _make_request(tmp_path))
        assert found == target

    def test_rejects_zero_byte_candidate(self, tmp_path):
        task = dl.DownloadTask(_make_request(tmp_path), dl.DownloadSignals())
        target = tmp_path / "empty.mp4"
        target.write_bytes(b"")
        assert task._verify_output([target], _make_request(tmp_path)) is None

    def test_flattens_list_filepaths(self, tmp_path):
        task = dl.DownloadTask(_make_request(tmp_path), dl.DownloadSignals())
        target = tmp_path / "merged.mp4"
        target.write_bytes(b"x" * 5)
        found = task._verify_output([["not-there.mp4", str(target)]], _make_request(tmp_path))
        assert found


class TestFriendlyErrors:
    def test_ffmpeg_missing(self):
        msg = "ERROR: yt_dlp.utils.PostProcessingError: ffmpeg is not installed"
        out = dl.friendly_ytdlp_error(msg)
        assert "ffmpeg" in out.lower()

    def test_age_restricted(self):
        out = dl.friendly_ytdlp_error(
            "Sign in to confirm your age: This video may be inappropriate for some"
        )
        assert "age" in out

    def test_unavailable(self):
        out = dl.friendly_ytdlp_error("This video is unavailable")
        assert "unavailable" in out

    def test_unknown_passthrough(self):
        out = dl.friendly_ytdlp_error("some random yt error")
        assert "random" in out


class TestBuildOpts:
    def test_fetch_only(self):
        opts = dl.build_ydl_opts(Path("."), fetch_only=True)
        assert opts["skip_download"] is True
        assert "format" in opts

    def test_audio_postprocessors(self):
        opts = dl.build_ydl_opts(
            Path("."), audio_only=True, audio_format="mp3", audio_bitrate="192",
        )
        pp = opts["postprocessors"][0]
        assert pp["key"] == "FFmpegExtractAudio"
        assert pp["preferredcodec"] == "mp3"
        assert pp["preferredquality"] == "192"

    def test_wav_ignores_bitrate(self):
        opts = dl.build_ydl_opts(
            Path("."), audio_only=True, audio_format="wav", audio_bitrate="320",
        )
        assert opts["postprocessors"][0]["preferredquality"] == "0"

    def test_subtitles_options(self):
        opts = dl.build_ydl_opts(
            Path("."), subtitles=True, subtitle_language="es", embed_subtitles=True,
        )
        assert opts["writesubtitles"] is True
        assert opts["subtitleslangs"] == ["es"]
        assert any(p["key"] == "FFmpegEmbedSubtitle" for p in opts["postprocessors"])

    def test_outtmpl_uses_dir(self):
        opts = dl.build_ydl_opts(Path("/tmp/out"))
        assert str(Path("/tmp/out")) in opts["outtmpl"]

    def test_outdir_created(self, tmp_path):
        target = tmp_path / "sub"
        dl.build_ydl_opts(target)
        assert target.is_dir()


class TestProbeStop:
    def test_abort_when_stopped(self):
        ev = threading.Event()
        ev.set()
        assert dl.probe_stop({}, ev)["abort"] is True

    def test_no_abort_when_running(self):
        ev = threading.Event()
        assert dl.probe_stop({}, ev).get("abort") is None


class TestNormalizeFetch:
    def test_video(self):
        info = dl._normalize_fetch(
            {"_type": "video", "id": "x", "title": "T", "duration": 5,
             "thumbnail": "http://t", "uploader": "U", "formats": [{"format_id": "1"}]}
        )
        assert info["type"] == "video"
        assert info["title"] == "T"
        assert "youtube.com/watch" in info["url"]

    def test_playlist(self):
        entries = [
            {"id": "a", "url": "watch?v=a", "title": "One", "duration": 10},
            {"id": "b", "url": "watch?v=b", "title": "Two", "duration": 20},
        ]
        info = dl._normalize_fetch(
            {"_type": "playlist", "title": "PL", "entries": entries, "playlist_count": 2}
        )
        assert info["type"] == "playlist"
        assert len(info["entries"]) == 2


class TestFetchInfo:
    def test_invalid_throws_friendly_runtime_error(self):
        with patch("yt_dlp.YoutubeDL") as Fake:
            ydl_instance = Fake.return_value.__enter__.return_value
            ydl_instance.extract_info.side_effect = dl.yt_dlp.utils.DownloadError("video unavailable")
            with pytest.raises(RuntimeError) as ei:
                dl.fetch_info("https://www.youtube.com/watch?v=abc")
            assert "unavailable" in str(ei.value)

    def test_returns_normalized(self):
        class FakeYDL:
            def __init__(self, opts): self.opts = opts
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def extract_info(self, url, download=False):
                return {"_type": "video", "id": "x", "title": "Hi", "formats": []}

        with patch("yt_dlp.YoutubeDL", FakeYDL):
            info = dl.fetch_info("https://www.youtube.com/watch?v=abc")
        assert info["type"] == "video"
        assert info["title"] == "Hi"


class TestOErrorMessage:
    def test_enospc(self):
        exc = OSError(28, "No space left on device")
        assert "Not enough disk space" in dl._os_error_message(exc, Path("X:/"))
        assert "Not enough disk space" in dl._os_error_message(exc, Path("C:/data"))

    def test_read_only(self):
        exc = OSError(30, "Read-only file system")
        assert "read-only" in dl._os_error_message(exc, Path("/mnt/drive"))

    def test_permission_denied(self):
        exc = PermissionError(13, "Permission denied")
        assert "not writable" in dl._os_error_message(exc, Path("C:/locked"))

    def test_file_not_found_drive_gone(self):
        exc = FileNotFoundError(2, "No such file or directory")
        assert "removed" in dl._os_error_message(exc, Path("Z:/media"))

    def test_generic_oserror(self):
        exc = OSError(5, "Input/output error")
        assert "Cannot write files" in dl._os_error_message(exc, Path("/tmp"))


class TestFfmpegDetection:
    def test_available_on_windows_os_run(self):
        # On this machine ffmpeg may or may not exist; only check it doesn't blow up.
        assert isinstance(dl.ffmpeg_available(), bool)
        assert isinstance(dl.ffmpeg_install_hint(), str) and dl.ffmpeg_install_hint()

    def test_ffmpeg_missing(self):
        with patch("subprocess.run", side_effect=FileNotFoundError):
            assert dl.ffmpeg_available() is False