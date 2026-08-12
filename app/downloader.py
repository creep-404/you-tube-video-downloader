"""Wraps yt-dlp: fetch metadata, configure downloads, run them with progress hooks.

Threading model
---------------
Each download runs on a ``QRunnable`` inside a shared ``QThreadPool``. The pool
limits concurrency to ``max_concurrent`` workers. Cancellation of a yt-dlp
download is cooperative: we pass a mutable ``stop_event`` flag into the progress
hook, and after the current file chunk completes, the download is aborted.

Signals are emitted through ``DownloadSignals``, a ``QObject`` created on the
main thread, so queued (auto) connections safely deliver events to the UI.

Missing ffmpeg
--------------
If a download requires merging and ffmpeg is unavailable, yt-dlp raises
``PostProcessingError`` / ``DownloadError``. We detect ``ffmpeg``-related
messages and surface a friendly, actionable error instead of a stack trace.
"""

from __future__ import annotations

import errno
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

import yt_dlp

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal

from .formats import FormatChoice, best_audio_selector, highest_video_selector
from .utils import sanitize_filename

# ---------------------------------------------------------------------------
# Status constants
# ---------------------------------------------------------------------------

ST_QUEUED = "queued"
ST_DOWNLOADING = "downloading"
ST_PROCESSING = "processing"     # merging / extracting audio
ST_PAUSED = "paused"
ST_COMPLETED = "completed"
ST_FAILED = "failed"
ST_CANCELLED = "cancelled"
ST_FETCHING = "fetching"

_STATUS_LABELS = {
    ST_QUEUED: "Queued",
    ST_DOWNLOADING: "Downloading",
    ST_PROCESSING: "Processing",
    ST_PAUSED: "Paused",
    ST_COMPLETED: "Completed",
    ST_FAILED: "Failed",
    ST_CANCELLED: "Cancelled",
    ST_FETCHING: "Fetching",
}

EMPTY_PROGRESS = {"percent": 0.0, "speed": 0.0, "eta": 0.0, "downloaded": 0.0, "total": 0.0}


def status_label(status: str) -> str:
    return _STATUS_LABELS.get(status, status.title())


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

class DownloadSignals(QObject):
    """Qt signals emitted from download worker threads.

    ``parent`` should be a long-lived QObject (e.g. the DownloadManager) so the
    C++ instance is owned by Qt and can never be collected mid-download.
    """

    # (title, status) -- generated locally so the UI has an anchor
    started = Signal(str, str)
    # dict with keys: percent, speed, eta, downloaded, total, status, stage
    progress = Signal(dict)
    completed = Signal(str)          # full output file path
    failed = Signal(str, str)        # (error message, detail)
    stopped = Signal(str)            # cancelled/paused gracefully

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)


# ---------------------------------------------------------------------------
# Task config
# ---------------------------------------------------------------------------

@dataclass
class DownloadRequest:
    """Everything needed to perform a single download."""

    url: str
    title: str = ""
    choice: Optional[FormatChoice] = None
    audio_only: bool = False
    audio_format: str = "mp3"          # mp3 / m4a / wav
    audio_bitrate: str = "192"         # "0" = best, else kbps
    out_dir: Path = Path("downloads")
    subtitles: bool = False
    subtitle_language: str = "en"
    embed_subtitles: bool = False
    playlist_index: int = 0
    playlist_count: int = 0


# ---------------------------------------------------------------------------
# Fetch metadata
# ---------------------------------------------------------------------------

def build_ydl_opts(
    out_dir: Path,
    *,
    fetch_only: bool = False,
    progress_hook: Optional[Callable[[dict], None]] = None,
    stop_event: Optional[threading.Event] = None,
    audio_only: bool = False,
    audio_format: str = "mp3",
    audio_bitrate: str = "192",
    selector: str = "best",
    subtitles: bool = False,
    subtitle_language: str = "en",
    embed_subtitles: bool = False,
    writethumbnail: bool = False,
) -> dict:
    """Build a yt-dlp option dictionary for a single operation."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    opts: dict = {
        "outtmpl": str(out_dir / "%(title)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "ignoreerrors": True,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 4,
        "socket_timeout": 30,
        "continuedl": True,
    }

    if fetch_only:
        opts.update(
            {
                "skip_download": True,
                "writesubtitles": False,
                "writeinfojson": False,
                "format": "best/bestvideo+bestaudio",
                "extract_flat": False,
            }
        )
        return opts

    # General download options
    if stop_event is not None:
        opts["progress_hooks"] = [lambda d: progress_hook(probe_stop(d, stop_event))]
    elif progress_hook is not None:
        opts["progress_hooks"] = [progress_hook]

    if audio_only:
        final_format = best_audio_selector(audio_format)
        opts.update(
            {
                "format": selector if selector.startswith("bestaudio") else "bestaudio/best",
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": audio_format,
                        "preferredquality": "0" if audio_bitrate == "0" else audio_bitrate,
                    }
                ],
            }
        )
        # WAV has no quality concept; pass 0 to avoid weird errors.
        if audio_format.lower() == "wav":
            opts["postprocessors"][0]["preferredquality"] = "0"
    else:
        opts["format"] = selector

    if subtitles:
        opts.update(
            {
                "writesubtitles": True,
                "writeautomaticsub": embed_subtitles,
                "subtitleslangs": [subtitle_language] if subtitle_language else ["en"],
                "subtitlesformat": "best/srt",
            }
        )
        if embed_subtitles:
            opts["postprocessors"] = opts.get("postprocessors", []) + [
                {"key": "FFmpegEmbedSubtitle"}
            ]
    if writethumbnail:
        opts["writethumbnail"] = True

    return opts


def probe_stop(data: dict, stop_event: threading.Event) -> dict:
    """If the stop event is set, ask yt-dlp to abort a download."""
    if stop_event.is_set():
        data["abort"] = True  # type: ignore
    return data


def fetch_info(url: str, *, playlist: bool = False) -> dict:
    """Fetch metadata for a URL WITHOUT downloading.

    Returns a dict shaped like yt-dlp's info dict (see ``_normalize_fetch``).
    Raises ``RuntimeError`` on unrecoverable failures with a friendly message.
    """
    opts = build_ydl_opts(Path("."), fetch_only=True)
    opts["noplaylist"] = not playlist
    if playlist:
        opts["extract_flat"] = "in_playlist"

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except yt_dlp.utils.DownloadError as exc:
        raise RuntimeError(friendly_ytdlp_error(str(exc), url)) from exc
    except Exception as exc:  # noqa: BLE001 - surface anything as a message
        raise RuntimeError(f"Could not read video info: {exc}") from exc

    if info is None or (isinstance(info, dict) and info.get("_type") == "error"):
        raise RuntimeError("Could not fetch metadata. The video may be private, "
                           "removed, or region-locked.")

    return _normalize_fetch(info)


def _normalize_fetch(info: dict) -> dict:
    """Shape yt-dlp output into a stable structure the UI can consume."""
    if info.get("_type") == "playlist":
        entries = []
        for e in info.get("entries") or []:
            if not e:
                continue
            entries.append(
                {
                    "id": e.get("id"),
                    "url": e.get("url") or f"https://www.youtube.com/watch?v={e.get('id')}",
                    "title": e.get("title") or "Untitled",
                    "duration": e.get("duration"),
                    "thumbnail": e.get("thumbnail") or e.get("thumbnails", [{}])[-1].get("url") if e.get("thumbnails") else None,
                    "uploader": e.get("uploader") or "",
                }
            )
        return {
            "type": "playlist",
            "title": info.get("title") or info.get("id") or "Playlist",
            "uploader": info.get("uploader") or "",
            "playlist_count": info.get("playlist_count") or len(entries),
            "entries": entries,
            "url": info.get("webpage_url") or info.get("url") or "",
        }

    return {
        "type": "video",
        "id": info.get("id"),
        "url": (info.get("webpage_url") or f"https://www.youtube.com/watch?v={info.get('id')}"),
        "title": info.get("title") or "Untitled",
        "duration": info.get("duration"),
        "thumbnail": info.get("thumbnail"),
        "uploader": info.get("uploader") or "",
        "formats": info.get("formats") or [],
        "available_subtitles": sorted((info.get("subtitles") or {}).keys())
        or ["en"],
    }


# ---------------------------------------------------------------------------
# Friendly error messages
# ---------------------------------------------------------------------------

def friendly_ytdlp_error(message: str, url: str = "") -> str:
    """Turn messy yt-dlp messages into user-readable ones (no stack traces)."""
    m = (message or "").lower()
    if "ffmpeg" in m and "not installed" in m:
        return ("ffmpeg is not installed. Install it (see README), or choose a "
                "format that doesn't require merging.")
    if "age" in m and ("restrict" in m or "sign in" in m):
        return "This video is age-restricted and can't be downloaded without authentication."
    if "private" in m:
        return "This video is private and can't be downloaded."
    if "video unavailable" in m:
        return "This video is unavailable (may be removed or country-blocked)."
    if "sign in" in m and "confirm your age" in m:
        return "YouTube requires a sign-in for this video."
    if "requested format is not available" in m or "no video formats found" in m:
        return "No downloadable formats found for this video."
    if "playlist" in m and "does not exist" in m:
        return "The playlist doesn't exist or is private."
    if "couldn't extract" in m and "url" in m:
        return "Sorry, YouTube's layout changed and this URL couldn't be parsed."
    clean = " ".join((message or "").split())
    return clean[:400] or "Unknown error."


def _os_error_message(exc: OSError, out_dir: Path) -> str:
    """Friendly message for local write failures (permissions, disk, drives)."""
    err = getattr(exc, "errno", None)
    if err == errno.ENOSPC:
        return "Not enough disk space on the destination drive."
    if err == errno.EROFS:
        return "The destination is read-only — pick a different folder."
    if err == errno.EACCES or err == errno.EPERM:
        return f"The destination folder is not writable: {out_dir}"
    if isinstance(exc, FileNotFoundError):
        return (f"Cannot write to {out_dir} — the folder may have been removed "
                "or the drive is no longer connected.")
    return f"Cannot write files to {out_dir} ({exc})."


# ---------------------------------------------------------------------------
# Missing ffmpeg detection
# ---------------------------------------------------------------------------

def ffmpeg_available() -> bool:
    """Return True if ``ffmpeg`` is resolvable on PATH (also probes -version)."""
    try:
        result = subprocess.run(
            ["ffmpeg", "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ffmpeg_install_hint() -> str:
    """Short, where-to-install hint per OS."""
    import sys

    if sys.platform == "win32":
        return 'Windows: winget install ffmpeg, or download from ffmpeg.org'
    if sys.platform == "darwin":
        return 'macOS: brew install ffmpeg'
    return 'Linux: sudo apt install ffmpeg (or your distro package)'


# ---------------------------------------------------------------------------
# The download worker
# ---------------------------------------------------------------------------

class DownloadTask(QRunnable):
    """Runs a single yt-dlp download on the thread pool."""

    def __init__(
        self,
        request: DownloadRequest,
        signals: DownloadSignals,
        *,
        callbacks: Optional[Dict[str, Callable]] = None,
    ) -> None:
        super().__init__()
        self.request = request
        self.signals = signals
        self.callbacks = callbacks or {}
        self.stop_event = threading.Event()
        self._paused = threading.Event()
        self.setAutoDelete(True)

    # -- control API --------------------------------------------------------

    def pause(self) -> None:
        self._paused.set()

    def resume(self) -> None:
        self._paused.clear()

    def cancel(self) -> None:
        self.stop_event.set()

    # -- QRunnable -----------------------------------------------------------

    def run(self) -> None:  # pragma: no cover - thread entry
        try:
            self._run_with_retry()
        except Exception as exc:  # noqa: BLE001 - never let a thread die silently
            self.signals.failed.emit(str(exc), "Unexpected error")

    def _run_with_retry(self) -> None:
        request = self.request
        self.signals.started.emit(request.title, ST_DOWNLOADING)

        props = {
            "title": request.title,
            "percent": 0.0,
            "speed": 0.0,
            "eta": 0.0,
            "downloaded": 0.0,
            "total": 0.0,
            "status": ST_QUEUED,
            "stage": "started",
            "filename": "",
        }

        def hook(d: dict) -> None:
            if self.stop_event.is_set():
                d["abort"] = True  # type: ignore
            if self._paused.is_set():
                d["paused"] = True  # type: ignore
                time.sleep(0.05)

            status = d.get("status")
            props["status"] = ST_PAUSED if self._paused.is_set() else status
            if self._paused.is_set():
                props["stage"] = "paused"
            elif status == "finished":
                props["status"] = ST_PROCESSING
                props["stage"] = "merging"
                props["percent"] = 99.9

            downloaded = float(d.get("downloaded_bytes", 0) or 0)
            total = float(d.get("total_bytes") or d.get("total_bytes_estimate") or 0 or 0)
            props["downloaded"] = downloaded
            props["total"] = total
            props["percent"] = (downloaded / total * 100.0) if total else 0.0
            props["speed"] = float(d.get("speed") or 0)
            props["eta"] = float(d.get("eta") or 0)
            props["filename"] = d.get("filename") or props["filename"]
            self.signals.progress.emit(dict(props))

        selector = request.choice.selector if request.choice else "bestvideo+bestaudio/best"
        try:
            opts = build_ydl_opts(
                request.out_dir,
                progress_hook=hook,
                stop_event=self.stop_event,
                audio_only=request.audio_only,
                audio_format=request.audio_format,
                audio_bitrate=request.audio_bitrate,
                selector=selector,
                subtitles=request.subtitles,
                subtitle_language=request.subtitle_language,
                embed_subtitles=request.embed_subtitles,
            )
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([request.url])
        except (OSError, PermissionError) as exc:
            if self.stop_event.is_set():
                self.signals.stopped.emit("cancel")
                return
            self.signals.failed.emit(
                _os_error_message(exc, request.out_dir), str(exc)
            )
            return
        except yt_dlp.utils.DownloadError as exc:
            if self.stop_event.is_set():
                self.signals.stopped.emit("cancel")
                return
            message = str(exc)
            lowered = message.lower()
            if "ffmpeg" in lowered and "not installed" in lowered:
                message = ("ffmpeg is not installed. Install ffmpeg to merge video/audio "
                           "separately, then retry.")
            elif "no space left" in lowered:
                message = "Not enough disk space on the destination drive."
            self.signals.failed.emit(friendly_ytdlp_error(message, request.url), message)
            return
        except Exception as exc:  # noqa: BLE001
            if self.stop_event.is_set():
                self.signals.stopped.emit("cancel")
                return
            self.signals.failed.emit(str(exc), "Unexpected error")
            return

        if self.stop_event.is_set():
            self.signals.stopped.emit("cancel")
            return

        # Guess the produced file path: prefer the field-progress filename,
        # else derive from the sanitized title so the UI can open the file.
        final_path = self._resolve_output(
            out_dir=request.out_dir,
            title=request.title,
            ext=request.audio_format if request.audio_only else None,
        )
        self.signals.completed.emit(str(final_path))

    def _resolve_output(self, out_dir: Path, title: str, ext: Optional[str]) -> Path:
        """Guess the produced file path; yt-dlp usually matches this pattern."""
        safe = sanitize_filename(title)
        if ext:
            return Path(out_dir) / f"{safe}.{ext}"
        for candidate in Path(out_dir).glob(f"{safe}.*"):
            if candidate.suffix.lower() in {".mp4", ".webm", ".mkv", ".mp4", ".mov"}:
                return candidate
        return Path(out_dir) / safe


# ---------------------------------------------------------------------------
# Download manager (owns the pool + concurrency cap)
# ---------------------------------------------------------------------------

@dataclass
class PoolStats:
    active: int = 0
    total_speed: float = 0.0
    bytes_downloaded: int = 0

    def to_dict(self) -> dict:
        return {"active": self.active, "total_speed": self.total_speed,
                "bytes_downloaded": self.bytes_downloaded}


class DownloadManager(QObject):
    """Coordinates scheduling, pause-all/resume-all and global stats."""

    stats_changed = Signal(dict)  # {"active": int, "total_speed": float}

    def __init__(self, max_concurrent: int = 3, parent: Optional[QObject] = None,
                 progress_collector: Optional[Callable] = None) -> None:
        super().__init__(parent)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(1, max_concurrent))
        self._tasks: List[DownloadTask] = []
        self._paused_all = False
        self._progress_collector = progress_collector

    # -- public ------------------------------------------------------------

    def set_max_concurrent(self, n: int) -> None:
        self._pool.setMaxThreadCount(max(1, int(n)))

    def submit(self, task: DownloadTask) -> DownloadTask:
        self._tasks.append(task)
        self._pool.start(task)
        self._refresh_stats()
        return task

    def pause_all(self) -> None:
        self._paused_all = True
        for t in self._tasks:
            t.pause()
        self._refresh_stats()

    def resume_all(self) -> None:
        self._paused_all = False
        for t in self._tasks:
            t.resume()
        self._refresh_stats()

    def is_paused_all(self) -> bool:
        return self._paused_all

    def cancel_all(self) -> None:
        for t in self._tasks:
            t.cancel()

    def active_tasks(self) -> List[DownloadTask]:
        return self._tasks

    def _refresh_stats(self) -> None:
        self.stats_changed.emit(self.stats().to_dict())

    def stats(self) -> PoolStats:
        active = 0
        for t in self._tasks:
            if not t.stop_event.is_set() and not t._paused.is_set():
                active += 1
        return PoolStats(active=active)