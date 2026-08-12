"""Tests for app/formats.py (pure parsing, no network)."""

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