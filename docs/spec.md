# Substack Personal Archiver — Implementation Spec

> A build spec for an AI coding agent (Cursor). It defines **what** to build and the
> **constraints**, and leaves the implementation to you. Implement phase by phase
> (Section 8) and check each phase against Section 9 before moving on.

---

## 0. Purpose & scope

Build a single-user Python CLI that archives **one** Substack publication the operator
is a **paid subscriber** to. It must capture the full historical back catalogue as:

- **text posts** → Markdown files, and
- **transcripts of the publication's audio and video** → text files,

and place everything in a **locally searchable** store. Runs on Windows with an NVIDIA
GPU. Single-threaded, resumable, offline once media is fetched.

**Non-goals / explicit constraints**
- Personal archive only. Do **not** add any republishing/redistribution features.
- Automated access is against Substack's ToS — treat *polite, low-rate, single-threaded*
  access and a configurable delay as **hard requirements**, not options.
- No paywall *circumvention*: access to paid post bodies comes solely from the
  operator's own logged-in session cookie (they are entitled to that content).

---

## 1. Tech stack & environment

| Concern | Choice |
|---|---|
| Language | Python 3.11+ |
| OS target | Windows (keep paths `pathlib`-based; avoid POSIX-isms) |
| HTTP | `requests` |
| HTML → Markdown | `markdownify` (fallback: `html2text`) |
| Media fetch | `yt-dlp` (invoked as a subprocess) |
| Transcription | `faster-whisper` (CTranslate2) on CUDA |
| System deps | `ffmpeg` on PATH; NVIDIA GPU + CUDA runtime |
| Search index | `sqlite3` (stdlib) with FTS5 |
| Auth | operator-exported `cookies.txt` (Netscape format) |

`pip install requests markdownify yt-dlp faster-whisper`

---

## 2. High-level architecture

Five idempotent stages in a resumable pipeline:

```
enumerate posts ──► save text (md) ──► download audio (yt-dlp) ──► transcribe (whisper) ──► FTS5 index
   archive API         posts/*.md            media/*.mp3              transcripts/*.txt        archive.db
```

Each stage **skips work already on disk**, so a re-run resumes rather than repeats.
One failing post must never abort the whole run.

Output tree (created on startup):

```
archive/
  posts/          # <date>-<slug>.md  (frontmatter + body)
  media/          # <slug>.mp3
  transcripts/    # <slug>.txt
  archive.db      # SQLite FTS5 index
```

---

## 3. External interfaces (the facts you need)

Substack exposes the same unofficial JSON API its own site uses. **Verify exact field
names against one real response before hardcoding them** — they drift, and this spec
lists the *expected* shape, not a guarantee.

**Enumerate archive** — paginate until an empty array is returned:
```
GET {PUBLICATION}/api/v1/archive?sort=new&limit={PAGE_SIZE}&offset={N}
→ JSON array of post summaries
```
Expected per-item fields: `slug`, `title`, `post_date` (or `published_at`),
`canonical_url`, `type` (`newsletter` | `podcast` | `video`), `audience`
(`everyone` | `only_paid` | ...).

**Post detail**:
```
GET {PUBLICATION}/api/v1/posts/{slug}
→ { body_html, title, canonical_url, type, audience, ... }
```
`body_html` is populated only when the session cookie is **entitled** to the post
(free posts always; paid posts if subscribed).

**Authentication** — the operator exports their logged-in cookies to `cookies.txt`
(browser extension such as "Get cookies.txt LOCALLY", captured on the publication's
site). The relevant cookie is the Substack session (`connect.sid` / `substack.sid`).
Load it into the `requests` session **and** pass the same file to `yt-dlp`.

**Media** — do **not** parse Substack's media JSON. Hand each post's `canonical_url`
to `yt-dlp` with `--cookies cookies.txt`; its Substack extractor resolves podcast audio
and native (HLS) video. Extract **audio only** — transcription needs nothing else.

---

## 4. Module layout

Prefer a small package over one file:

```
substack_archiver/
  config.py       # settings (env/CLI-backed) — Section 6
  session.py      # cookie loading → requests.Session
  archive.py      # enumerate_posts, fetch_detail, html_to_markdown, save_post_text
  media.py        # download_audio (yt-dlp subprocess wrapper)
  transcribe.py   # lazy WhisperModel loader + transcribe
  index.py        # build_fts_index
  main.py         # CLI + orchestration
```

---

## 5. Component contracts

Signatures and behaviour only — you write the bodies.

**`session.make_session() -> requests.Session`**
Load `cookies.txt` via `http.cookiejar.MozillaCookieJar(...).load(ignore_discard=True,
ignore_expires=True)`, attach to a `Session`, set a plain desktop `User-Agent`.

**`archive.enumerate_posts(session) -> list[dict]`**
Page the archive endpoint from `offset=0` in steps of `PAGE_SIZE`; stop on an empty
array; sleep `DELAY_SECONDS` between pages; log a running count. Return all summaries.

**`archive.save_post_text(session, post) -> Path | None`**
Derive filename `{date}-{slugify(title)}.md`. **If the file exists, return early
(idempotent).** Fetch detail; convert `body_html` → Markdown (ATX headings). Write a
YAML frontmatter block (`title`, `url`, `date`, `type`, `audience`) followed by the
body. If `body_html` is missing/empty, still write the file with a clear placeholder
note (paywalled-beyond-access or media-only) rather than failing.

**`media.download_audio(post) -> Path | None`**
Target `media/{slug}.mp3`; return early if it exists. Run
`yt-dlp --cookies cookies.txt -f bestaudio/best -x --audio-format mp3 --no-playlist
-o media/{slug}.%(ext)s {canonical_url}` as a subprocess. Success = the mp3 now exists.
Treat "no media / unsupported URL" as a **normal** outcome for text posts (log quietly,
return `None`) — never raise.

**`transcribe.transcribe(audio_path) -> Path | None`**
Target `transcripts/{stem}.txt`; return early if it exists. **Lazy-load** a single
module-level `WhisperModel(WHISPER_MODEL, device="cuda", compute_type=COMPUTE_TYPE)` on
first use. Transcribe with `vad_filter=True` and `language=LANGUAGE` (None = auto). Join
segment text; write the transcript.

**`index.build_fts_index() -> None`**
(Re)create an FTS5 table and load all `posts/*.md` and `transcripts/*.txt`:
```sql
CREATE VIRTUAL TABLE docs USING fts5(path, kind, content);
```
Drop-and-rebuild each run (the index is derived). Print a sample query, e.g.
`SELECT path FROM docs WHERE docs MATCH 'phrase';`

**`main.main() -> None`**
Guard: exit if `cookies.txt` is absent. Enumerate → for each post, inside a
`try/except` that logs and continues: `save_post_text` → `download_audio` →
(if audio) `transcribe`. Sleep `DELAY_SECONDS` between posts. Optionally build the index.

---

## 6. Configuration surface

Back config with a `.env` (via `python-dotenv`) **and** override via `argparse` flags.

| Key | Default | Meaning |
|---|---|---|
| `PUBLICATION` | — (required) | Subdomain URL or custom domain |
| `OUTPUT_DIR` | `./archive` | Root of the output tree |
| `COOKIES_FILE` | `cookies.txt` | Netscape-format cookie export |
| `WHISPER_MODEL` | `large-v3-turbo` | Clean English → turbo; non-English/accented → `large-v3` |
| `LANGUAGE` | `None` | e.g. `en`; None = auto-detect per file |
| `COMPUTE_TYPE` | `float16` | GPU precision; `int8_float16` to save VRAM |
| `DELAY_SECONDS` | `1.5` | Politeness pause between network calls |
| `PAGE_SIZE` | `50` | Archive pagination size |
| `BUILD_INDEX` | `true` | Build the FTS5 index at the end |

---

## 7. Non-functional requirements

- **Idempotent / resumable:** every stage skips outputs already on disk.
- **Polite:** single-threaded; configurable delay between all network calls; plain
  `User-Agent`. This is a personal-use tool — keep request rates gentle.
- **Robust:** a single bad post is logged and skipped; the run continues.
- **Observable:** per-post progress line (`[i/N] title`) and per-stage status.
- **Secrets hygiene:** add `cookies.txt`, `.env`, and `archive/` to `.gitignore`; never
  commit credentials or scraped content.

---

## 8. Implementation phases (build order)

1. **Skeleton + config + session + enumerate.** Print the post count. *Verify against
   the real publication before continuing.*
2. **Text saving.** Markdown + frontmatter; idempotent skip.
3. **Media download** via yt-dlp; confirm an mp3 appears for a known audio post.
4. **Transcription.** Confirm a transcript is produced; confirm the model loads on GPU.
5. **FTS5 index** + a documented query example.
6. **Polish:** `argparse` CLI, logging, `.gitignore`, short `README.md`.

Ask the operator to run each phase against the real target before moving on — the
archive JSON shape is the main unknown and is cheapest to confirm early.

---

## 9. Acceptance criteria

- [ ] Enumerated post count matches the publication's visible archive.
- [ ] A paid post readable in the operator's browser is saved with its **full** text.
- [ ] A podcast/video post produces both an `.mp3` and a `.txt` transcript.
- [ ] Re-running the tool skips already-completed posts, media, and transcripts.
- [ ] A full-text query (ripgrep over the files, or the FTS5 `MATCH`) returns hits.
- [ ] A text-only post (no media) completes without raising.

---

## 10. Known gotchas (address these explicitly)

- **Verify archive/detail field names** on a live response before trusting them; the
  media path uses yt-dlp specifically to avoid depending on Substack's media JSON.
- **`large-v3-turbo` model id:** if the installed `faster-whisper` build doesn't
  recognise the string, use the CT2 repo id `deepdml/faster-whisper-large-v3-turbo-ct2`,
  or fall back to `large-v3`. Use `large-v3` for non-English/accented audio regardless.
- **ffmpeg is mandatory** (yt-dlp extraction + audio conversion). Fail early with a
  clear message if it's missing.
- **GPU/CUDA:** `device="cuda"` requires a working CUDA runtime; a CPU fallback works
  but is impractically slow for a large backlog — surface this in the README.
- **Entitlement:** paid bodies require the cookie's account to be subscribed; tiered
  sections can still gate individual posts. Handle a missing body gracefully.
- **HLS video:** yt-dlp handles the stream; we only ever pull audio.

---

## 11. Out of scope (optional future work)

- Incremental "sync new posts since last run" mode (store last-seen post date/id).
- Speaker diarization / word-level timestamps → swap `faster-whisper` for **WhisperX**
  (needs a Hugging Face token for the pyannote diarization model).
- A parallel transcription queue for large archives.
- A local reader UI over the Markdown + transcripts.
