"""Logic to list/parse available video/audio formats produced by yt-dlp.

yt-dlp's raw ``info['formats']`` entries are dicts with keys like ``format_id``,
``ext``, ``height``, ``width``, ``tbr``/``abr``, ``vcodec``, ``acodec``,
``filesize``/``filesize_approx``, ``format_note``, etc.

The functions here turn that raw list into clean, human-readable dropdown
entries the UI can display, plus the ``yt-dlp`` format selector strings needed
to request one of those entries.

Format selector strings use yt-dlp syntax, e.g.:

    bestvideo[height<=1080]+bestaudio/best[height<=1080]
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from .utils import human_bytes


@dataclass(frozen=True)
class FormatChoice:
    """A single user-facing format option."""

    #: Label shown in the dropdown.
    label: str
    #: yt-dlp format selector string.
    selector: str
    #: Category: "video", "audio", "combined".
    kind: str
    #: Height for video (e.g. 1080), or None for audio.
    height: Optional[int] = None
    #: Estimated file size in bytes, if known.
    filesize: Optional[float] = None
    #: Raw format_id(s) involved, useful for resume/orders.
    format_ids: tuple = field(default_factory=tuple)

    @property
    def size_label(self) -> str:
        if not self.filesize or self.filesize < 0:
            return ""
        return human_bytes(self.filesize)


# Common container extensions, most-liked first, used as sort hints.
_EXT_ORDER = {"mp4": 0, "m4a": 1, "webm": 2, "mkv": 3, "mp3": 8, "wav": 9}


def _ext_rank(ext: str) -> int:
    return _EXT_ORDER.get((ext or "").lower(), 5)


# ---------------------------------------------------------------------------
# Parsing of the raw format list
# ---------------------------------------------------------------------------

def parse_formats(raw_formats: Sequence[dict]) -> List[FormatChoice]:
    """Convert yt-dlp's raw ``info['formats']`` into clean dropdown entries."""
    entries: List[FormatChoice] = []
    known_ids: set = set()

    by_id: Dict[str, dict] = {str(f.get("format_id")): f for f in raw_formats}

    for f in raw_formats:
        fid = str(f.get("format_id", ""))
        if not fid or fid in known_ids:
            continue
        if f.get("protocol") == "mhtml":
            continue

        acodec = f.get("acodec") or "none"
        vcodec = f.get("vcodec") or "none"
        has_audio = acodec != "none"
        has_video = vcodec != "none"
        if not has_video and not has_audio:
            continue

        height = f.get("height") or 0
        ext = f.get("ext") or "mp4"
        filesize = _effective_size(f)

        # -- Pure audio entry ----------------------------------------------
        if not has_video and has_audio:
            label = describe_audio(f, acodec)
            entries.append(
                FormatChoice(
                    label, selector=fid, kind="audio",
                    filesize=filesize, format_ids=(fid,),
                )
            )
            known_ids.add(fid)
            continue

        # -- Video-only entry (needs separate audio to be useful) ----------
        if has_video and not has_audio:
            known_ids.add(fid)
            # skip container-only / storyboard / thumbnail-ish entries
            if height <= 0:
                continue
            label = describe_video(f, height, ext, has_audio=False)
            entries.append(
                FormatChoice(
                    label, selector=fid, kind="video", height=height,
                    filesize=filesize, format_ids=(fid,),
                )
            )
            continue

        # -- Already-muxed entry (video + audio) ----------------------------
        label = describe_video(f, height, ext, has_audio=True)
        entries.append(
            FormatChoice(
                label, selector=fid, kind="combined", height=height,
                filesize=filesize, format_ids=(fid,),
            )
        )
        known_ids.add(fid)

    _dedup_and_sort(entries)
    return entries


def parse_audio_formats(raw_formats: Sequence[dict]) -> List[FormatChoice]:
    """Return only audio-only entries (or adaptivestream audio tracks)."""
    result: List[FormatChoice] = []
    for f in raw_formats:
        acodec = f.get("acodec") or "none"
        vcodec = f.get("vcodec") or "none"
        if vcodec != "none" or acodec == "none":
            continue
        fid = str(f.get("format_id", ""))
        if not fid:
            continue
        label = describe_audio(f, acodec)
        result.append(
            FormatChoice(
                label, selector=fid, kind="audio",
                filesize=_effective_size(f), format_ids=(fid,),
            )
        )
    _dedup_and_sort(result)
    return result


def _effective_size(f: dict) -> Optional[float]:
    fs = f.get("filesize")
    if fs:
        return float(fs)
    fa = f.get("filesize_approx")
    if fa:
        return float(fa)
    return None


def _dedup_and_sort(entries: List[FormatChoice]) -> None:
    """Remove duplicates and order: combined, then video-only, then audio,
    best resolution / bitrate first."""
    seen: set = set()
    deduped: List[FormatChoice] = []
    for e in entries:
        key = (e.selector, e.kind, e.height)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(e)

    def sort_key(e: FormatChoice) -> tuple:
        rank = {
            "combined": 0, "video": 1, "audio": 2,
        }[e.kind]
        height = - (e.height or 0)
        size = -(e.filesize or 0)
        return (rank, height, size, _ext_rank(e.label.rsplit(".", 1)[-1]))

    deduped.sort(key=sort_key)
    entries[:] = deduped


def describe_video(f: dict, height: int, ext: str, has_audio: bool) -> str:
    """Human label for a video format, e.g. ``'1080p MP4 (with audio)'``."""
    quality = f"{height}p"
    fps = f.get("fps")
    fps_part = f" {int(fps)}fps" if fps and int(fps) >= 50 else ""
    base = f"{quality}{fps_part} {ext.upper()}"
    source = f.get("format_note") or f.get("added_as") or ""
    if source and source not in ("Default", ""):
        base += f" ({source})"
    if has_audio:
        base += " with audio"
    return base


def describe_audio(f: dict, acodec: str) -> str:
    """Human label for an audio format, e.g. ``'M4A 128kbps'``."""
    ext = (f.get("ext") or "mp3").upper()
    abr = f.get("abr")
    if abr:
        return f"{ext} {int(float(abr))}kbps"
    tbr = f.get("tbr")
    if tbr:
        return f"{ext} ~{int(float(tbr))}kbps"
    return f"{ext} audio"


# ---------------------------------------------------------------------------
# Composite / convenience selectors
# ---------------------------------------------------------------------------

def merged_video_selector(max_height: Optional[int] = None) -> str:
    """Best merged DASH selector with a progressive fallback.

    ``bestvideo[height<=H]+bestaudio/best[height<=H]`` prefers the best separate
    (video-only) stream at/under ``H`` merged with the best audio, and only falls
    back to a combined/progressive ``best`` stream when no video-only stream meets
    the cap. A bare ``best`` alone would silently cap at whatever low resolution
    YouTube publishes progressive formats at (often 480p), ignoring the higher
    DASH streams.
    """
    height_part = f"[height<={max_height}]" if max_height else ""
    return f"bestvideo{height_part}+bestaudio/best{height_part}"


def highest_video_selector(max_height: Optional[int] = None, ext: str = "mp4") -> str:
    """Best-quality merged selector, optionally capped at ``max_height``.

    ``ext`` is kept for backwards compatibility but no longer hard-constrains the
    video side: a fixed ``[ext=mp4]`` filter can silently drop the true
    resolution when only a webm/VP9 DASH stream exists at that height, forcing
    yt-dlp down to a low-res progressive fallback.
    """
    return merged_video_selector(max_height)


def best_audio_selector(preferred_ext: str = "mp3") -> str:
    """Select best audio and convert to ``preferred_ext``."""
    return f"bestaudio[ext={preferred_ext}]/bestaudio/best"


def default_choices() -> List[FormatChoice]:
    """Fallback dropdown entries if yt-dlp returns nothing useful."""
    return [
        FormatChoice("Best video (MP4)", merged_video_selector(), "combined"),
        FormatChoice("1080p MP4 (with audio)", merged_video_selector(1080), "combined", height=1080),
        FormatChoice("720p MP4 (with audio)", merged_video_selector(720), "combined", height=720),
        FormatChoice("480p MP4 (with audio)", merged_video_selector(480), "combined", height=480),
        FormatChoice("Audio only (MP4/M4A output)", "bestaudio/best", "audio"),
    ]


def resolve_choice(choices: Sequence[FormatChoice]) -> FormatChoice:
    """Pick the best usable entry: prefer combined, else best video-only.

    Used when the user's requested resolution has no exact match.
    """
    if not choices:
        return default_choices()[0]
    for kind in ("combined", "video", "audio"):
        for c in choices:
            if c.kind == kind:
                return c
    return choices[0]


def to_json(choices: Sequence[FormatChoice]) -> str:
    """Serialize choices (useful for debugging / tests)."""
    return json.dumps(
        [
            {
                "label": c.label,
                "selector": c.selector,
                "kind": c.kind,
                "height": c.height,
                "filesize": c.filesize,
                "format_ids": list(c.format_ids),
            }
            for c in choices
        ]
    )


# ---------------------------------------------------------------------------
# Clean per-quality dropdown entries
# ---------------------------------------------------------------------------

# Rough audio-track estimate used when labelling a merged video's file size.
_ESTIMATED_AUDIO_SIZE = 4_000_000  # ~2 minutes of high-quality audio


def build_quality_choices(raw_formats: Sequence[dict]) -> List[FormatChoice]:
    """Produce a tidy dropdown: 'Best' first, then one entry per resolution,
    then the audio-only entry.

    Resolutions come from the actual formats available for *this* video, so a
    quality tier is only offered when a real stream (progressive OR video-only)
    exists at that height. Each entry uses a merged DASH selector with a
    progressive fallback (see ``merged_video_selector``) so the selected tier
    resolves to its true resolution whenever a video-only stream exists, never
    silently dropping to a lower-progressive format.
    """
    choices: List[FormatChoice] = [
        FormatChoice(
            label="Best available — maximum quality",
            selector=merged_video_selector(),
            kind="combined",
            filesize=None,
        )
    ]

    # group raw formats by height, keep only video-capable ones
    by_height: Dict[int, list] = {}
    for f in raw_formats:
        height = f.get("height") or 0
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        if height <= 0 or vcodec == "none":
            continue
        by_height.setdefault(height, []).append(f)

    seen: set = set()
    for height in sorted(by_height, reverse=True):
        if height in seen:
            continue
        seen.add(height)
        fmt = by_height[height]
        # pick the representative of this height: prefer mp4/combined
        rep = sorted(
            fmt,
            key=lambda f: (
                0 if (f.get("acodec") or "none") != "none" else 1,
                _ext_rank(f.get("ext") or ""),
            ),
        )[0]
        ext = (rep.get("ext") or "mp4").lower()
        is_combined = (rep.get("acodec") or "none") != "none"
        fps = rep.get("fps")
        fps_text = f" {int(fps)}fps" if fps and int(fps) >= 50 else ""
        label = f"{height}p {ext.upper()}{fps_text} (with audio)"
        filesize = _effective_size(rep)
        if filesize and not is_combined:
            filesize += _ESTIMATED_AUDIO_SIZE
        selector = merged_video_selector(height)
        choices.append(
            FormatChoice(
                label=label,
                selector=selector,
                kind="combined",
                height=height,
                filesize=filesize,
                format_ids=(str(rep.get("format_id", "")),),
            )
        )

    # audio-only entry (conversion handled by post-processor in settings)
    best_audio = parse_audio_formats(raw_formats)
    audio_label = "Audio only — best available"
    if best_audio:
        audio_label = f"Audio only — {best_audio[0].label}"
    choices.append(
        FormatChoice(
            label=audio_label,
            selector="bestaudio/best",
            kind="audio",
            filesize=best_audio[0].filesize if best_audio else None,
        )
    )
    return choices