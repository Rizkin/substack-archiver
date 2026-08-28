from __future__ import annotations

import argparse
import os
import re
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36"
)


def _truthy(value: str | None, default: bool = True) -> bool:
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _optional_str(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if stripped == "" or stripped.lower() in {"none", "auto"}:
        return None
    return stripped


def normalize_publication(url: str) -> str:
    """Return a publication origin suitable for /api/v1/... paths."""
    raw = url.strip().rstrip("/")
    if not raw:
        raise ValueError("PUBLICATION is required")

    handle = re.match(
        r"^(?:https?://)?(?:www\.)?substack\.com/@([^/?#]+)",
        raw,
        re.IGNORECASE,
    )
    if handle:
        return f"https://{handle.group(1)}.substack.com"

    if not re.match(r"^https?://", raw, re.IGNORECASE):
        raw = f"https://{raw}"
    return raw.rstrip("/")


@dataclass
class Config:
    PUBLICATION: str
    OUTPUT_DIR: Path
    COOKIES_FILE: Path
    WHISPER_MODEL: str
    LANGUAGE: str | None
    COMPUTE_TYPE: str
    DELAY_SECONDS: float
    PAGE_SIZE: int
    BUILD_INDEX: bool

    @property
    def posts_dir(self) -> Path:
        return self.OUTPUT_DIR / "posts"

    @property
    def media_dir(self) -> Path:
        return self.OUTPUT_DIR / "media"

    @property
    def transcripts_dir(self) -> Path:
        return self.OUTPUT_DIR / "transcripts"

    @property
    def db_path(self) -> Path:
        return self.OUTPUT_DIR / "archive.db"

    def ensure_dirs(self) -> None:
        self.posts_dir.mkdir(parents=True, exist_ok=True)
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.transcripts_dir.mkdir(parents=True, exist_ok=True)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="substack-archiver",
        description="Archive one Substack publication you subscribe to (personal use).",
    )
    parser.add_argument("--publication", help="Publication URL, e.g. https://name.substack.com")
    parser.add_argument("--output-dir", help="Archive root directory (default: ./archive)")
    parser.add_argument("--cookies-file", help="Netscape cookies.txt path (default: cookies.txt)")
    parser.add_argument("--whisper-model", help="faster-whisper model id (default: large-v3-turbo)")
    parser.add_argument("--language", help="Force language code (default: auto-detect)")
    parser.add_argument("--compute-type", help="CTranslate2 compute type (default: int8_float16)")
    parser.add_argument("--delay-seconds", type=float, help="Pause between network calls (default: 1.5)")
    parser.add_argument("--page-size", type=int, help="Archive pagination size (default: 50)")
    parser.add_argument(
        "--build-index",
        dest="build_index",
        action="store_true",
        default=None,
        help="Rebuild the FTS5 index at the end (default: true)",
    )
    parser.add_argument(
        "--no-build-index",
        dest="build_index",
        action="store_false",
        help="Skip the FTS5 index rebuild",
    )
    return parser.parse_args(argv)


def load_config(argv: list[str] | None = None) -> Config:
    load_dotenv()
    args = parse_args(argv)

    publication = args.publication or os.getenv("PUBLICATION")
    if not publication:
        raise SystemExit(
            "PUBLICATION is required. Set it in .env or pass --publication https://name.substack.com"
        )

    language = args.language if args.language is not None else os.getenv("LANGUAGE")
    build_index = args.build_index
    if build_index is None:
        build_index = _truthy(os.getenv("BUILD_INDEX"), default=True)

    delay = args.delay_seconds
    if delay is None:
        delay = float(os.getenv("DELAY_SECONDS", "1.5"))

    page_size = args.page_size
    if page_size is None:
        page_size = int(os.getenv("PAGE_SIZE", "50"))

    return Config(
        PUBLICATION=normalize_publication(publication),
        OUTPUT_DIR=Path(args.output_dir or os.getenv("OUTPUT_DIR", "./archive")),
        COOKIES_FILE=Path(args.cookies_file or os.getenv("COOKIES_FILE", "cookies.txt")),
        WHISPER_MODEL=args.whisper_model or os.getenv("WHISPER_MODEL", "large-v3-turbo"),
        LANGUAGE=_optional_str(language),
        COMPUTE_TYPE=args.compute_type or os.getenv("COMPUTE_TYPE", "int8_float16"),
        DELAY_SECONDS=delay,
        PAGE_SIZE=page_size,
        BUILD_INDEX=build_index,
    )
