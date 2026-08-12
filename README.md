# Video-Downloader

A desktop YouTube downloader (single videos **and** playlists) built with
[**PySide6**](https://doc.qt.io/qtforpython-6/) on top of
[**yt-dlp**](https://github.com/yt-dlp/yt-dlp).

Fetch metadata before downloading, pick the resolution or audio-only mode,
queue multiple items, and download them **concurrently** without freezing the
UI.

> **A note on legality**
> Video-Downloader is intended for **personal, legal use** — downloading your
> own content or content you have the rights to. Always respect the rights of
> content creators. Downloading without permission may violate YouTube's
> **Terms of Service**; this tool merely automates what your browser does and
> takes no responsibility for how you use it. **Use at your own discretion.**

---

## Features

- ✅ Paste or **drag & drop** a YouTube URL (single video or playlist)
- ✅ Fetch metadata first — title, thumbnail, duration, uploader — *before* any download
- ✅ Clean **resolution dropdown** (Best / 1080p / 720p / 480p / … / Audio only)
- ✅ **Playlist support**: checklist of items, Select All / Select None, queue per-item
- ✅ Optional **subtitles** with language selection
- ✅ **Queue + concurrent downloads** (QThreadPool, configurable 1–5) with per-item progress
- ✅ Per-item **pause / resume / cancel / retry**, open file / show in folder when done
- ✅ Graceful errors — invalid URL, private/age-restricted, network failure, **missing ffmpeg**
- ✅ Dark & light themes (+ System), rounded-corner QSS look
- ✅ Status bar: active downloads, aggregate speed, free disk space

## Screenshots

| Main window (dark) | Main window (light) | Playlist preview |
| --- | --- | --- |
| ![Main dark](assets/screenshots/main-dark.png) | ![Main light](assets/screenshots/main-light.png) | ![Playlist](assets/screenshots/playlist.png) |

*Screenshots live in `assets/screenshots/`. Instructions for adding your own
are in `assets/screenshots/README.md`.*

---

## Requirements

- **Python 3.9+** (developed and tested on Python 3.12+)
- **ffmpeg** — needed to merge separate video/audio tracks and to extract MP3/M4A
- OS: Windows / macOS / Linux

## Installation

```bash
# 1) (recommended) create a virtual environment
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate

# 2) install dependencies
pip install -r requirements.txt

# 3) run the app
python -m app.main
```

### Installing ffmpeg

| OS | Command / instructions |
| --- | --- |
| **Windows** | `winget install ffmpeg` — or download a build from [ffmpeg.org](https://ffmpeg.org/download.html), unzip, and add the `bin` folder to your `PATH`. |
| **macOS** | `brew install ffmpeg` |
| **Linux (Debian/Ubuntu)** | `sudo apt install ffmpeg` — otherwise use your distro's package manager. |

You can verify it from inside the app via **Settings → “Check for ffmpeg”**
(green ✅ / red ❌ with install hints).

## Usage

1. **Paste a URL** into the top bar (or drop it from your browser) and press **Fetch**.
2. A **preview panel** appears with the title, thumbnail, duration, uploader and a
   format dropdown.
   - For a **playlist**, you get a scrollable checklist — tick what you want and
     choose a shared format.
3. Pick your quality or **Audio only**, optionally enable **Subtitles**, then click
   **Add to Queue** (or **Add Selected to Queue**).
4. Each queued item becomes a **download card** with its own progress bar, speed,
   ETA and status badge. Pause/Resume, cancel, retry, or open the finished file.
5. Use the bottom toolbar for **Pause All / Resume All**, **Clear Completed** and
   **Open Downloads**, plus the **Settings** gear.

### Where do files go?

Downloads land in `~/Downloads/Video-Downloader` by default. Change it in
**Settings → Download folder**.

## Project structure

```
Video-Downloader/
├── app/
│   ├── __init__.py
│   ├── main.py              # Entry point
│   ├── downloader.py        # yt-dlp wrapper: metadata, download tasks, signals
│   ├── formats.py           # Format-list parsing & clean dropdown entries
│   ├── utils.py             # URLs, filename sanitization, byte formatting
│   └── ui/
│       ├── __init__.py
│       ├── theme.py         # Dark / light QSS
│       ├── icons.py         # Inline SVG icon set
│       ├── main_window.py   # Main window
│       ├── download_card.py # Per-download widget
│       └── settings.py      # Settings dialog + Config (JSON)
├── assets/
│   ├── icons/               # Canonical SVG icons
│   └── screenshots/
├── downloads/               # Default download folder
├── tests/                   # pytest unit tests (no network)
├── requirements.txt
├── README.md
└── LICENSE
```

## Running the tests

```bash
python -m pytest tests -v
```

Tests cover the pure logic (`utils`, `formats`, `downloader` helpers) and mock
`yt-dlp` — no real network requests are made.

## How concurrent downloads work

Each download runs as a `QRunnable` on a shared `QThreadPool` (default **3**
workers, configurable 1–5). Every worker emits Qt signals through a
`DownloadSignals` object owned by the `DownloadManager`, so progress updates
arrive on the UI thread via queued connections — the interface never blocks.
Pause is cooperative (yt-dlp's progress hook throttles the transfer) and cancel
sets an abort flag that yt-dlp honors.

## License

[MIT](LICENSE)

## Disclaimer

This project is **not affiliated with, endorsed by, or connected to YouTube or
Google**. It uses `yt-dlp` and respects content rights; you are responsible for
complying with applicable law and YouTube's Terms of Service.