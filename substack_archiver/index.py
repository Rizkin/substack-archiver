from __future__ import annotations

import logging
import sqlite3

from substack_archiver.config import Config

log = logging.getLogger(__name__)


def build_fts_index(cfg: Config) -> None:
    cfg.ensure_dirs()
    db_path = cfg.db_path
    log.info("Building FTS5 index at %s", db_path)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("DROP TABLE IF EXISTS docs")
        conn.execute("CREATE VIRTUAL TABLE docs USING fts5(path, kind, content)")

        rows: list[tuple[str, str, str]] = []
        for path in sorted(cfg.posts_dir.glob("*.md")):
            rows.append((str(path), "post", path.read_text(encoding="utf-8")))
        for path in sorted(cfg.transcripts_dir.glob("*.txt")):
            rows.append((str(path), "transcript", path.read_text(encoding="utf-8")))

        conn.executemany("INSERT INTO docs (path, kind, content) VALUES (?, ?, ?)", rows)
        conn.commit()
        count = conn.execute("SELECT count(*) FROM docs").fetchone()[0]
        log.info("Indexed %d documents", count)
        print("Sample query:")
        print("  SELECT path FROM docs WHERE docs MATCH 'phrase';")
        if count:
            sample = conn.execute(
                "SELECT path, kind FROM docs LIMIT 3"
            ).fetchall()
            for path, kind in sample:
                print(f"  [{kind}] {path}")
    finally:
        conn.close()
