"""Tests for app/formats.py (pure parsing, no network)."""

from types import SimpleNamespace
from typing import Optional

from app import formats
from app.formats import FormatChoice


def _raw_fmts():
    return [
        {"format_id": "137", "ext": "mp4", "height": 1080, "vcodec": "avc1",
         "acodec": "none", "tbr": 4000, "fps": 30, "filesize": 52_000_000},
        {"format_id": "136", "ext": "mp4", "height": 720, "vcodec": "avc1",
         "acodec": "none", "tbr": 2500, "fps": 30, "filesize": 30_000_000},
        {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a",
         "abr": 128, "filesize": 3_000_000},
        {"format_id": "18", "ext": "mp4", "height": 360, "vcodec": "avc1",
         "acodec": "mp4a", "abr": 96, "tbr": 500, "fps": 30, "filesize": 12_000_000},
    ]


def _progressive_plus_dash():
    """A 480p progressive stream plus higher DASH video-only streams (webm/VP9,
    so any ``[ext=mp4]`` video filter would fail to find them)."""
    return [
        {"format_id": "v720", "ext": "webm", "height": 720, "vcodec": "vp9",
         "acodec": "none", "tbr": 2000, "protocol": "https"},
        {"format_id": "v1080", "ext": "webm", "height": 1080, "vcodec": "vp9",
         "acodec": "none", "tbr": 4000, "protocol": "https"},
        {"format_id": "a140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a",
         "abr": 128, "protocol": "https"},
        {"format_id": "p480", "ext": "mp4", "height": 480, "vcodec": "avc1",
         "acodec": "mp4a", "abr": 96, "tbr": 900, "protocol": "https"},
    ]


def _resolve_selector(selector: str, formats_) -> Optional[SimpleNamespace]:
    """Resolve a yt-dlp format selector against ``formats_`` using yt-dlp's own
    format-selection engine, so the test verifies real behavior, not string shape.
    """
    import yt_dlp

    ydl = yt_dlp.YoutubeDL({
        "format": selector,
        "quiet": True,
        "no_warnings": True,
        "merge_output_format": "mp4",
    })
    resolve = ydl.build_format_selector(selector)
    result = next(iter(resolve({"formats": formats_, "has_merged_format": False})), None)
    if result is None:
        return None
    reqs = result.get("requested_formats") or []
    ids = [r["format_id"] for r in reqs] or [result.get("format_id")]
    return SimpleNamespace(height=result.get("height"), format_ids=ids)


class TestParseFormats:
    def test_kinds(self):
        choices = formats.parse_formats(_raw_fmts())
        kinds = [c.kind for c in choices]
        assert "video" in kinds and "audio" in kinds and "combined" in kinds

    def test_video_default_first(self):
        choices = formats.parse_formats(_raw_fmts())
        # combined (18) should sort before video-only (137/136), audio last
        assert choices[0].kind == "combined"
        assert choices[-1].kind == "audio"

    def test_combined_label(self):
        for c in formats.parse_formats(_raw_fmts()):
            if c.kind == "combined":
                assert "360p" in c.label and "with audio" in c.label

    def test_video_label_has_resolution(self):
        choices = formats.parse_formats(_raw_fmts())
        video = [c for c in choices if c.kind == "video"]
        assert any("1080p" in c.label for c in video)

    def test_filesize_preserved(self):
        joined = [c.filesize for c in formats.parse_formats(_raw_fmts())]
        assert 52_000_000 in joined or 30_000_000 in joined or 12_000_000 in joined

    def test_script_duplicates_removed(self):
        dup = _raw_fmts() + [_raw_fmts()[0], _raw_fmts()[1]]
        choices = formats.parse_formats(dup)
        ids = [c.format_ids[0] for c in choices]
        assert len(ids) == len(set(ids))


class TestParseAudioFormats:
    def test_only_audio(self):
        audios = formats.parse_audio_formats(_raw_fmts())
        assert len(audios) == 1
        assert audios[0].kind == "audio"
        assert "128" in audios[0].label

    def test_skips_video(self):
        audios = formats.parse_audio_formats(_raw_fmts())
        assert all("p" not in c.label.split()[0] for c in audios)


class TestBuildQualityChoices:
    def test_structure(self):
        choices = formats.build_quality_choices(_raw_fmts())
        assert choices[0].kind == "combined"  # "Best available"
        assert choices[0].height is None
        heights = {c.height for c in choices if c.height}
        assert heights == {360, 720, 1080}
        assert choices[-1].kind == "audio"

    def test_selector_merges(self):
        choices = formats.build_quality_choices(_raw_fmts())
        for c in choices:
            if c.height:
                assert "bestvideo[height<=" in c.selector
                assert "+bestaudio" in c.selector

    def test_audio_estimate_added_for_video_only(self):
        choices = formats.build_quality_choices(_raw_fmts())
        by_h = {c.height: c for c in choices}
        assert by_h[1080].filesize > 52_000_000  # had audio estimate added


class TestResolveChoice:
    def test_prefers_combined(self):
        choices = [
            FormatChoice("audio", "bestaudio/best", "audio"),
            FormatChoice("video", "137", "video", height=1080),
            FormatChoice("combined", "best", "combined", height=360),
        ]
        assert formats.resolve_choice(choices).kind == "combined"

    def test_fallback_when_empty(self):
        assert formats.resolve_choice([]) is not None


class TestHelpers:
    def test_default_choices(self):
        assert len(formats.default_choices()) >= 4

    def test_highest_video_selector(self):
        s = formats.highest_video_selector(1080, "mp4")
        assert "1080" in s

    def test_to_json(self):
        data = formats.to_json(formats.parse_formats(_raw_fmts()))
        assert '"kind"' in data


class TestSelectorResolutionBug:
    """Regression: a selected quality tier must never silently resolve to a
    lower progressive format when a DASH video-only stream exists at that height.
    """

    def test_bare_best_caps_at_progressive(self):
        # Documents the failure mode: bare ``best`` only matches combined
        # (progressive) streams, capping at 480p even though 1080p DASH exists.
        resolved = _resolve_selector("best[height<=720]", _progressive_plus_dash())
        assert resolved is not None
        assert resolved.height == 480

    def test_720p_resolves_to_video_only_merge_not_progressive(self):
        choices = formats.build_quality_choices(_progressive_plus_dash())
        by_h = {c.height: c for c in choices}
        selector = by_h[720].selector
        # Primary target is the merged video-only + audio streams...
        assert "bestvideo[height<=720]" in selector
        assert "+bestaudio" in selector
        # ...and resolving it really yields the 720p video + its audio stream.
        resolved = _resolve_selector(selector, _progressive_plus_dash())
        assert resolved is not None
        assert resolved.height == 720
        assert set(resolved.format_ids) == {"v720", "a140"}

    def test_best_quality_resolves_to_max_dash_not_progressive(self):
        selector = formats.build_quality_choices(_progressive_plus_dash())[0].selector
        assert selector.startswith("bestvideo+bestaudio")
        resolved = _resolve_selector(selector, _progressive_plus_dash())
        assert resolved is not None
        assert resolved.height == 1080

    def test_no_video_tier_uses_bare_best_selector(self):
        for c in formats.build_quality_choices(_progressive_plus_dash()):
            if c.kind == "combined":
                assert c.selector.startswith("bestvideo")

    def test_default_choices_use_merged_selector(self):
        for c in formats.default_choices():
            if c.kind == "combined":
                assert c.selector.startswith("bestvideo")
                assert "+bestaudio" in c.selector

    def test_resolution_only_offered_when_stream_exists(self):
        # Remove the 1080p stream: the dropdown must not offer 1080p anymore.
        fmts = [f for f in _progressive_plus_dash() if f["format_id"] != "v1080"]
        heights = {c.height for c in formats.build_quality_choices(fmts) if c.height}
        assert heights == {480, 720}