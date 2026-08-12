"""Tests for app/utils.py (pure functions, no network)."""

from pathlib import Path

import pytest

from app import utils


class TestURLValidation:
    def test_video_watch_url(self):
        assert utils.is_valid_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        assert utils.classify_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "video"

    def test_youtu_be_short(self):
        url = "https://youtu.be/dQw4w9WgXcQ"
        assert utils.is_valid_youtube_url(url)
        assert utils.extract_video_id(url) == "dQw4w9WgXcQ"

    def test_shorts_and_live(self):
        assert utils.is_video_url("https://www.youtube.com/shorts/dQw4w9WgXcQ")
        assert utils.is_video_url("https://www.youtube.com/live/dQw4w9WgXcQ")

    def test_playlist_url(self):
        url = "https://www.youtube.com/playlist?list=PL1234567890"
        assert utils.classify_url(url) == "playlist"
        assert utils.is_playlist_url(url)

    def test_watch_with_list_param_is_playlist(self):
        url = "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PL123&index=1"
        assert utils.classify_url(url) == "playlist"

    @pytest.mark.parametrize(
        "bad",
        ["", "   ", "not a url", "https://example.com/video",
         "youtube.com", "https://google.com", 123, None],
    )
    def test_invalid_urls(self, bad):
        assert not utils.is_valid_youtube_url(bad)
        assert utils.classify_url(bad) == "invalid"

    def test_extract_video_id_extra(self):
        assert utils.extract_video_id("https://youtu.be/abcdefghijk?t=30") == "abcdefghijk"
        assert utils.extract_video_id("https://example.com/nope") is None


class TestSanitizeFilename:
    def test_illegal_characters(self):
        assert ":" not in utils.sanitize_filename("a:b:c")
        assert "/" not in utils.sanitize_filename("a/b")
        assert "*" not in utils.sanitize_filename("a*b?c")

    def test_keeps_dots_dashes_spaces(self):
        out = utils.sanitize_filename("My Video - Part ü 1080p.mp4")
        assert out == "My Video - Part ü 1080p.mp4"

    def test_reserved_windows_name(self):
        assert not utils.sanitize_filename("CON").lower().startswith("con")
        assert utils.sanitize_filename("CON").startswith("_")

    def test_empty_becomes_untitled(self):
        assert utils.sanitize_filename("   ") == "untitled"

    def test_length_limit(self):
        long_name = "x" * 500
        out = utils.sanitize_filename(long_name)
        assert len(out.encode("utf-8")) <= 255

    def test_multibyte_not_split(self):
        out = utils.sanitize_filename("é" * 300)
        assert len(out.encode("utf-8", errors="ignore")) <= 255


class TestHumanFormatting:
    def test_human_bytes(self):
        assert utils.human_bytes(1234567) == "1.18 MB"
        assert utils.human_bytes(0) == "0 B"
        assert utils.human_bytes(1024) == "1.00 KB"
        assert "GB" in utils.human_bytes(3_000_000_000)

    def test_human_speed(self):
        assert utils.human_speed(4194304) == "4.00 MB/s"

    def test_human_duration(self):
        assert utils.human_duration(0) == "--:--"  # 0 == unknown
        assert utils.human_duration(59) == "0:59"
        assert utils.human_duration(65) == "1:05"
        assert utils.human_duration(3661) == "1:01:01"
        assert utils.human_duration(None) == "--:--"

    def test_human_duration_rounds_down(self):
        assert utils.human_duration(59.9) == "0:59"


class TestPaths:
    def test_ensure_dir(self, tmp_path):
        p = tmp_path / "nested" / "dir"
        created = utils.ensure_dir(p)
        assert created.is_dir()

    def test_default_downloads_dir(self):
        d = utils.default_downloads_dir()
        assert isinstance(d, Path)
        assert "Video-Downloader" in str(d)