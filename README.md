# Substack Personal Archiver

A single-user Python CLI that archives **one** Substack publication you are a paid subscriber to: Markdown for text posts, audio via `yt-dlp`, transcripts via `faster-whisper` on CUDA, and a local SQLite FTS5 search index.

Personal archive only. Do not republish or redistribute archived content. Automated access is against Substack's terms of service — this tool is deliberately **single-threaded** with a configurable delay. Paid post bodies come only from **your** logged-in session cookie.

## Requirements

- Python 3.11+ (3.12 recommended)
- Windows (paths are `pathlib`-based)
- [ffmpeg](https://ffmpeg.org/download.html) on `PATH` (required for audio extract/convert)
- NVIDIA GPU + CUDA runtime for transcription (`device="cuda"`)
- A Netscape `cookies.txt` exported while logged into the publication

On this class of laptop GPU (e.g. RTX 3050, ~4 GB VRAM), keep `COMPUTE_TYPE=int8_float16`. `float16` with `large-v3-turbo` can run out of memory.

CPU transcription works as a last-resort fallback but is impractically slow for a large backlog.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
```

Install ffmpeg if it is missing, then confirm:

```powershell
ffmpeg -version
```

Chocolatey: `choco install ffmpeg`. Otherwise download a Windows build and add its `bin` folder to PATH.

### Cookies

1. Sign in to the publication in your browser (the account that is subscribed).
2. Export cookies with an extension such as **Get cookies.txt LOCALLY**.
3. Save the file as `cookies.txt` in this directory (or set `COOKIES_FILE`).

The Substack session cookie (`connect.sid` / `substack.sid`) is what entitles the client to paid bodies. Tiered sections can still omit a body; the tool writes a placeholder instead of failing.

## Usage

```powershell
python -m substack_archiver
```

CLI flags override `.env`:

```powershell
python -m substack_archiver --publication https://vblgoldfix.substack.com --delay-seconds 2
python -m substack_archiver --no-build-index
python -m substack_archiver --whisper-model large-v3 --language en
```

Output tree (created on startup):

```
archive/
  posts/          # YYYY-MM-DD-<slug>.md
  media/          # <slug>.mp3
  transcripts/    # <slug>.txt
  archive.db      # SQLite FTS5 index
```

Each stage skips work already on disk. Re-run to resume. One failing post is logged and skipped.

## Search

After a run with `BUILD_INDEX=true`:

```powershell
python -c "import sqlite3; c=sqlite3.connect('archive/archive.db'); print(*c.execute(\"SELECT path FROM docs WHERE docs MATCH 'gold'\"), sep='\n')"
```

Or ripgrep the files:

```powershell
rg -n "gold" archive\posts archive\transcripts
```

## Pipeline

1. Paginate `GET {PUBLICATION}/api/v1/archive`
2. Fetch each post, convert `body_html` to Markdown
3. Hand `canonical_url` to `yt-dlp` (audio only; text posts with no media are a normal miss)
4. Transcribe `.mp3` files with faster-whisper (`vad_filter=True`)
5. Drop-and-rebuild `docs` FTS5 over posts and transcripts

## Known limitations

- Archive JSON field names can drift; this client uses `slug`, `title`, `post_date` (fallback `published_at`), `canonical_url`, `type`, `audience`, and `body_html`.
- If `large-v3-turbo` is not recognised, the client tries `deepdml/faster-whisper-large-v3-turbo-ct2`, then `large-v3`.
- HLS video is pulled as audio only.
- ffmpeg is mandatory for media. The process exits at startup if it is not on PATH.
