from __future__ import annotations

import logging
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from substack_archiver.archive import post_slug
from substack_archiver.config import Config

log = logging.getLogger(__name__)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def download_audio(post: dict[str, Any], cfg: Config) -> Path | None:
    slug = post_slug(post)
    dest = cfg.media_dir / f"{slug}.mp3"
    if dest.exists():
        log.info("  media: skip (exists) %s", dest.name)
        return dest

    url = post.get("canonical_url")
    if not url:
        log.debug("  media: no canonical_url for %s", slug)
        return None

    if not ffmpeg_available():
        log.warning("  media: ffmpeg not on PATH; skipping audio for %s", slug)
        return None

    output_template = str(cfg.media_dir / f"{slug}.%(ext)s")
    cmd = [
        sys.executable,
        "-m",
        "yt_dlp",
        "--cookies",
        str(cfg.COOKIES_FILE),
        "-f",
        "bestaudio/best",
        "-x",
        "--audio-format",
        "mp3",
        "--no-playlist",
        "--no-overwrites",
        "-o",
        output_template,
        str(url),
    ]
    log.info("  media: yt-dlp %s", url)
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        log.warning("  media: yt-dlp failed to start for %s: %s", slug, exc)
        return None

    if dest.exists():
        log.info("  media: wrote %s", dest.name)
        return dest

    combined = f"{completed.stdout}\n{completed.stderr}".lower()
    quiet = (
        "unsupported url",
        "no video",
        "no media",
        "does not contain",
        "requested format is not available",
        "unable to extract",
        "http error 404",
        "is not a valid url",
    )
    if completed.returncode != 0 and any(token in combined for token in quiet):
        log.debug("  media: no extractable audio for %s", slug)
        return None

    if completed.returncode != 0:
        snippet = (completed.stderr or completed.stdout or "").strip().splitlines()
        tail = snippet[-3:] if snippet else ["unknown yt-dlp error"]
        log.debug("  media: no mp3 for %s (%s)", slug, " | ".join(tail))
        return None

    log.debug("  media: no mp3 produced for %s", slug)
    return None
