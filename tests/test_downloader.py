"""Tests for app/downloader.py — yt-dlp and network calls are mocked."""

import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from app import downloader as dl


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