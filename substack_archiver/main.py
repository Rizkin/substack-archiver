from __future__ import annotations

import logging
import sys
import time

from substack_archiver.archive import enumerate_posts, save_post_text
from substack_archiver.config import load_config
from substack_archiver.index import build_fts_index
from substack_archiver.media import download_audio, ffmpeg_available
from substack_archiver.session import make_session
from substack_archiver.transcribe import transcribe

log = logging.getLogger("substack_archiver")


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )


def main(argv: list[str] | None = None) -> None:
    setup_logging()
    try:
        cfg = load_config(argv)
    except SystemExit:
        raise
    except Exception as exc:
        log.error("%s", exc)
        sys.exit(1)

    if not cfg.COOKIES_FILE.is_file():
        log.error(
            "Cookies file not found: %s\n"
            "Export logged-in cookies from the publication site "
            "(Netscape format, e.g. Get cookies.txt LOCALLY) and save as cookies.txt.",
            cfg.COOKIES_FILE.resolve(),
        )
        sys.exit(1)

    if not ffmpeg_available():
        log.error(
            "ffmpeg is not on PATH. Install it before downloading or converting audio "
            "(Windows: choco install ffmpeg, or add ffmpeg.exe to PATH)."
        )
        sys.exit(1)

    cfg.ensure_dirs()
    session = make_session(cfg)

    log.info("=== enumerate ===")
    log.info("Publication: %s", cfg.PUBLICATION)
    posts = enumerate_posts(session, cfg)
    log.info("Found %d posts", len(posts))

    total = len(posts)
    for i, post in enumerate(posts, start=1):
        title = post.get("title") or post.get("slug") or "(untitled)"
        log.info("[%d/%d] %s", i, total, title)
        try:
            save_post_text(session, post, cfg)
            audio_path = download_audio(post, cfg)
            if audio_path is not None:
                transcribe(audio_path, cfg)
        except Exception:
            log.exception("  failed; skipping this post")
        time.sleep(cfg.DELAY_SECONDS)

    if cfg.BUILD_INDEX:
        log.info("=== index ===")
        build_fts_index(cfg)

    log.info("Done.")


if __name__ == "__main__":
    main()
