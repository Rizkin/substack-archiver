from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from substack_archiver.config import Config

log = logging.getLogger(__name__)

_WIN_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_NON_SLUG = re.compile(r"[^a-z0-9]+")


def slugify(title: str, fallback: str = "post") -> str:
    text = title.strip().lower()
    text = _WIN_UNSAFE.sub(" ", text)
    text = _NON_SLUG.sub("-", text).strip("-")
    if not text:
        text = fallback
    return text[:80]


def post_date(post: dict[str, Any]) -> str:
    raw = post.get("post_date") or post.get("published_at") or ""
    if not raw:
        return "undated"
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return str(raw)[:10]


def post_slug(post: dict[str, Any]) -> str:
    slug = post.get("slug")
    if slug:
        return slugify(str(slug), fallback="post")
    return slugify(str(post.get("title") or "post"))


def html_to_markdown(html: str) -> str:
    try:
        from markdownify import markdownify
    except ImportError:
        import html2text

        converter = html2text.HTML2Text()
        converter.body_width = 0
        converter.ignore_images = False
        return converter.handle(html).strip()

    return markdownify(html, heading_style="ATX").strip()


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return '""'
    text = str(value)
    if text == "" or re.search(r'[:#{}[\],&*?|!<>=%@`\'"\n]', text) or text[:1].isspace():
        escaped = text.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return text


def enumerate_posts(session: requests.Session, cfg: Config) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    offset = 0
    url = f"{cfg.PUBLICATION}/api/v1/archive"

    while True:
        log.info("Fetching archive offset=%d limit=%d", offset, cfg.PAGE_SIZE)
        response = session.get(
            url,
            params={"sort": "new", "limit": cfg.PAGE_SIZE, "offset": offset},
            timeout=60,
        )
        response.raise_for_status()
        page = response.json()
        if not isinstance(page, list) or not page:
            break
        posts.extend(page)
        log.info("Enumerated %d posts so far", len(posts))
        offset += cfg.PAGE_SIZE
        time.sleep(cfg.DELAY_SECONDS)

    return posts


def fetch_detail(session: requests.Session, slug: str, cfg: Config) -> dict[str, Any]:
    url = f"{cfg.PUBLICATION}/api/v1/posts/{slug}"
    last_error: Exception | None = None
    attempts = 5
    for attempt in range(1, attempts + 1):
        try:
            response = session.get(url, timeout=60)
            response.raise_for_status()
            break
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            wait = min(60.0, max(cfg.DELAY_SECONDS, 5.0) * (2 ** (attempt - 1)))
            log.warning(
                "  text: fetch %s failed (%s); retry %d/%d in %.0fs",
                slug,
                exc,
                attempt,
                attempts,
                wait,
            )
            time.sleep(wait)
    else:
        raise last_error if last_error else RuntimeError(f"Failed to fetch {slug}")
    payload = response.json()
    if isinstance(payload, dict) and isinstance(payload.get("post"), dict):
        return payload["post"]
    if isinstance(payload, dict):
        return payload
    raise ValueError(f"Unexpected post detail shape for {slug}")


def save_post_text(
    session: requests.Session,
    post: dict[str, Any],
    cfg: Config,
) -> Path | None:
    slug = post_slug(post)
    date = post_date(post)
    title = str(post.get("title") or slug)
    filename = f"{date}-{slugify(title, fallback=slug)}.md"
    dest = cfg.posts_dir / filename

    if dest.exists():
        log.info("  text: skip (exists) %s", dest.name)
        return dest

    detail = fetch_detail(session, str(post.get("slug") or slug), cfg)
    body_html = detail.get("body_html") or ""
    if body_html.strip():
        body = html_to_markdown(body_html)
    else:
        post_type = str(detail.get("type") or post.get("type") or "")
        if post_type in {"podcast", "video"}:
            reason = "media-only post (no HTML body)"
        else:
            reason = "paywalled beyond this session, or empty body"
        body = f"_No body text was returned ({reason})._"
        log.warning("  text: empty body_html for %s (%s)", slug, reason)

    url = detail.get("canonical_url") or post.get("canonical_url") or ""
    frontmatter = "\n".join(
        [
            "---",
            f"title: {_yaml_scalar(detail.get('title') or title)}",
            f"url: {_yaml_scalar(url)}",
            f"date: {_yaml_scalar(post_date(detail) if detail.get('post_date') or detail.get('published_at') else date)}",
            f"type: {_yaml_scalar(detail.get('type') or post.get('type') or '')}",
            f"audience: {_yaml_scalar(detail.get('audience') or post.get('audience') or '')}",
            "---",
            "",
        ]
    )
    dest.write_text(frontmatter + body + "\n", encoding="utf-8")
    log.info("  text: wrote %s", dest.name)
    return dest
