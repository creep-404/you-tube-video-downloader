"""Helpers: URL validation, filename sanitization, byte formatting, config paths."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# URL handling
# ---------------------------------------------------------------------------

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_PLAYLIST_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "music.youtube.com",
}

# Matches /watch?v=<id>, youtu.be/<id>, shorts/<id>, live/<id>
_VIDEO_URL_RE = re.compile(
    r"(?:youtube\.com|youtu\.be)/(?:watch\?.*?v=|shorts/|live/|embed/)?"
    r"(?P<id>[A-Za-z0-9_-]{11})"
)


def is_valid_youtube_url(url: str) -> bool:
    """Return True if ``url`` looks like a YouTube URL (video, playlist, channel, ...)."""
    if not url or not isinstance(url, str):
        return False
    url = url.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    if "youtube.com" not in url and "youtu.be" not in url:
        return False
    return True


def is_playlist_url(url: str) -> bool:
    """Return True if the URL contains a playlist indicator (list= param)."""
    if not is_valid_youtube_url(url):
        return False
    parsed = _extract_query(url)
    return "list" in parsed


def is_video_url(url: str) -> bool:
    """Return True if URL points to a single watchable video."""
    if not is_valid_youtube_url(url):
        return False
    # A playlist URL can still be a single video; rely on yt-dlp to decide.
    if "playlist" in url:
        return False
    return _VIDEO_URL_RE.search(url) is not None


def extract_video_id(url: str) -> Optional[str]:
    """Best-effort extraction of a YouTube video id, or None."""
    m = _VIDEO_URL_RE.search(url)
    return m.group("id") if m else None


def _extract_query(url: str) -> dict:
    """Minimal query-string extractor (no dependency on urllib for callers)."""
    from urllib.parse import parse_qs, urlsplit

    return parse_qs(urlsplit(url).query)


def classify_url(url: str) -> str:
    """Return one of: ``'video'``, ``'playlist'``, ``'invalid'``."""
    if not is_valid_youtube_url(url):
        return "invalid"
    if is_playlist_url(url) or "playlist" in url:
        return "playlist"
    return "video"


# ---------------------------------------------------------------------------
# Filename sanitization
# ---------------------------------------------------------------------------

_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}

_MAX_FILENAME_LENGTH = 255  # conservative, works for NTFS/ext4/apfs


def sanitize_filename(name: str, max_length: int = _MAX_FILENAME_LENGTH) -> str:
    """Strip characters illegal in filenames and enforce a sane length.

    Keeps ``.`` and ``-`` so youtube titles remain readable.
    """
    name = (name or "").strip()
    name = _INVALID_FILENAME_CHARS.sub(" ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")

    # Reserved Windows device names (case-insensitive).
    stem = _RESERVED_NAMES
    bare = Path(name).stem.upper()
    if bare in stem and re.match(rf"^{bare}(\.|$)", name.upper()):
        name = "_" + name

    if not name:
        name = "untitled"

    # Truncate to byte length without cutting a multi-byte char in half.
    encoded = name.encode("utf-8", errors="ignore")
    if len(encoded) > max_length:
        trimmed = encoded[: max_length - 1] + b"_"
        name = trimmed.decode("utf-8", errors="ignore")

    return name


# ---------------------------------------------------------------------------
# Human-readable formatting
# ---------------------------------------------------------------------------

def human_bytes(num: float, *, precision: int = 2) -> str:
    """Format a byte count, e.g. ``human_bytes(1234567) == '1.18 MB'``."""
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(num) < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(num)} {unit}"
            return f"{num:.{precision}f} {unit}"
        num /= 1024.0
    return f"{num:.{precision}f} TB"


def human_speed(bytes_per_sec: float) -> str:
    """Format a download speed, e.g. ``human_speed(4194304) == '4.00 MB/s'``."""
    return f"{human_bytes(bytes_per_sec)}/s"


def human_duration(seconds: Optional[float]) -> str:
    """Format seconds into ``H:MM:SS`` / ``M:SS``."""
    if not seconds:
        return "--:--"
    seconds = int(seconds)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


# ---------------------------------------------------------------------------
# Config / path helpers
# ---------------------------------------------------------------------------

def app_data_dir() -> Path:
    """Return the per-user config directory for the app (cross-platform)."""
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    path = Path(base) / "Video-Downloader"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_file() -> Path:
    return app_data_dir() / "config.json"


def default_downloads_dir() -> Path:
    """Default download folder if none configured."""
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Downloads" / "Video-Downloader"


def ensure_dir(path: Path) -> Path:
    """Create ``path`` if missing and return it."""
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    return path