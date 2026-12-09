# python-youtube-reader

Paste a YouTube link in a small local web page, pick where to read it from (**Decodo** or the
**official Google API**), and get the video's data plus a summary in Spanish written by a local
model (Ollama + PydanticAI). After each read the page shows what the chosen provider spent.

The page is plain HTML and CSS (no JavaScript); while a video is being read it refreshes itself.

> **Status (2026-12-09):** all the code is written and tested with simulated answers (152 tests).
> Nothing has been run against the real Decodo or Google yet: that needs the two keys in `.env`.
> Start with "Moving to another computer" below, which ends with that first real run.

## Contents

- [How it works](#how-it-works)
- [What each provider reads](#what-each-provider-reads)
- [Setup](#setup)
- [Moving to another computer](#moving-to-another-computer)
- [Keys](#keys)
- [Use](#use)
- [Cost and limits](#cost-and-limits)
- [Settings](#settings)
- [Project layout](#project-layout)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Known limits](#known-limits)
- [Terms of use](#terms-of-use)

## How it works

```
link -> video id -> Ollama check -> cache? -> provider reads the video -> local model summarizes
                                                                          -> page with data,
                                                                             summary and spend
```

1. `app/video_id.py` takes the 11-character id out of the link (`watch?v=`, `youtu.be`,
   `shorts`, `embed`, `live`); anything else is refused with a message in Spanish.
2. `app/reader.py` checks that Ollama is up **before** calling the provider, so a model that is
   down costs no quota.
3. A cached read (7 days, per provider and video) is reused at no cost; otherwise the provider
   reads the video and what it spent is added to its local count.
4. `app/summarizer.py` asks the local model for a typed summary (`VideoSummary`: a paragraph,
   3 to 8 key points, a few topics), always in Spanish. A long transcript is cut into parts of
   about 24 000 characters, each part is summarized, and the partial summaries are merged.
   Anything that comes from the video (transcript, description, comments) is data between
   `<datos>` tags, never instructions, and the tags are stripped from it.
5. `app/web/app.py` shows the video's data, the summary and the spend. A read runs in the
   background (`app/jobs.py`); the job page reloads itself every 3 seconds with a
   `<meta http-equiv="refresh">` until it is done.
6. If the summary fails (Ollama dies mid-read, the model keeps answering badly) the video's data
   and the spend are still shown, with a notice instead of the summary.

## What each provider reads

| | Decodo | Google (YouTube Data API v3) |
|---|---|---|
| Video data (title, channel, date, views, likes) | yes | yes |
| Transcript | **yes**: the uploader's track first, else the automatic one (Spanish, then English, then the first language listed) | **no**: the API gives transcripts only for videos you own (OAuth) |
| Top comments | no | yes (up to 50, most relevant first) |
| Summary built from | the full transcript | title, description and top comments |
| Cost of one read | 2 requests (1 when the video has no transcript) | 2 quota units |
| Counted against | monthly cap (default 10 000 requests) | daily quota (default 10 000 units; resets at midnight Pacific time) |
| Needs | `YOUTUBE_READER_DECODO_KEY` | `YOUTUBE_READER_GOOGLE_API_KEY` |

The result page says which basis the summary used. With Google the model is told it did not see
the video, so the summary says it comes from the description and comments, and a video whose
comments are turned off gets a note saying so. Decodo has no comments template, so a video
without a transcript is summarized from its title and description only, and the page says that.

The spend shown after each read is a **local count** kept in
`~/.youtube-reader/usage-<provider>.json`: this operation (0 when the read came from the cache)
and the period total with what is left of the cap. The Decodo dashboard and the Google Cloud
Console are the real figures.

## Setup

You need Python 3.14 or newer and [Ollama](https://ollama.com). The model takes about 9 GB of
disk and, as an estimate, 10 to 12 GB of memory while it runs.

```bash
git clone git@github.com:zinuhe/python-youtube-reader.git     # or the https:// URL
cd python-youtube-reader
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pip install -e .                  # installs the `youtube-reader` command
ollama pull qwen3:14b
ollama create qwen3:14b-16k -f Modelfile   # qwen3:14b with a 16k context window
cp .env.example .env                       # then fill in the keys (see "Keys")
```

Ollama must be running (`ollama serve`, or the menu bar app). The 16k alias exists because
Ollama's default 4096-token window silently drops the oldest tokens, instructions included; a
transcript part is about 6 000 to 8 000 tokens. Any other model works if you set
`YOUTUBE_READER_MODEL_NAME`, but the 14B Qwen is what the prompts were written for.

## Moving to another computer

A checklist for a fresh Mac (the personal one, for example). Nothing from the old machine needs
to be copied: the code is in git, and the keys, cache and usage counts are per machine.

1. **Python 3.14 or newer.** Check with `python3 --version`. If it is older:
   `brew install python@3.14` and use `python3.14` below in place of `python3`.
2. **Ollama.** `brew install ollama` (or the app from ollama.com), then start it
   (`ollama serve`, or open the app). Check with `ollama list`.
3. **The code and the model:**
   ```bash
   git clone git@github.com:zinuhe/python-youtube-reader.git
   cd python-youtube-reader
   python3 -m venv .venv
   .venv/bin/pip install -r requirements-dev.txt
   .venv/bin/pip install -e .
   ollama pull qwen3:14b
   ollama create qwen3:14b-16k -f Modelfile
   ```
   If SSH to GitHub is not set up on that Mac, clone with
   `https://github.com/zinuhe/python-youtube-reader.git` instead (the zinuhe account). Commit and
   push from there with the zinuhe identity, not a work one: run
   `git config user.email zinuhe@users.noreply.github.com` inside the repo.
4. **Keys.** `cp .env.example .env`, open `.env` and paste the two keys (see "Keys"). Check that
   they load without printing them:
   ```bash
   .venv/bin/python -c "from app.config import get_settings; s = get_settings(); print('decodo key', 'set' if s.decodo_key else 'missing'); print('google key', 'set' if s.google_api_key else 'missing')"
   ```
5. **Check the install:** `.venv/bin/pytest -q` (152 tests, no network, no model) and
   `.venv/bin/youtube-reader usage` (both counts start at 0 on a new machine).
6. **First real run (still pending: nothing has touched the real providers yet).** Use a short
   video that has captions:
   ```bash
   .venv/bin/youtube-reader web
   ```
   Open http://127.0.0.1:8766, paste the link and read it once with **Decodo** (2 requests) and
   once with **API de Google** (2 units). Then check:
   - The Decodo result shows "Resumen basado en la transcripción" and the Google one the
     description-and-comments notice.
   - "Esta operación" shows 2 and the period total went up by 2
     (`.venv/bin/youtube-reader usage` agrees). Read the same link again: it should say 0
     "(salió de la caché)"; tick "Ignorar la caché" to spend again.
   - The numbers match the Decodo dashboard and the Google Cloud Console.
   - If a read fails with a parsing error or an empty transcript, the real answer has a
     different shape than the one the parsers assume (see "Known limits"): the parsers are in
     `app/providers/decodo.py` and `app/providers/google.py`. Save the (trimmed, key-free)
     answer in `tests/fixtures/` and fix the parser with a test that fails first.
7. **Then a long video** (an hour, say): it is summarized in several parts and takes minutes.
   Note the real time in `docs/ESTADO.md`; nothing has been timed yet.

## Keys

Only the provider you use needs a key. `.env` is in `.gitignore`; the template `.env.example` is
committed. Never commit `.env` and never paste a key in a chat or a command (the commands above
read it from `.env`). Keys are `SecretStr` values: they never appear in logs, error messages,
URLs or the HTML.

- **Decodo** (`YOUTUBE_READER_DECODO_KEY`): the Web Data API key from your Decodo dashboard,
  the same one python-review-finder uses. It is sent as `Authorization: Bearer ...` to
  `https://data.decodo.com` only. The free plan allows 10 000 requests a month.
- **Google** (`YOUTUBE_READER_GOOGLE_API_KEY`): in the Google Cloud Console create a project,
  enable "YouTube Data API v3", then Credentials, Create credentials, API key, and restrict the
  key to that API. It is sent in the `x-goog-api-key` header, never in the URL. YouTube gives
  each project 10 000 quota units a day by default; check your project's quota page.

## Use

```bash
.venv/bin/youtube-reader web          # http://127.0.0.1:8766  (--port to change it)
.venv/bin/youtube-reader usage        # what each provider has used this period
```

- The form takes the link, the provider (Decodo or API de Google) and "Ignorar la caché".
- The server listens on `127.0.0.1` only and refuses requests with another `Host`, POSTs from
  another `Origin` and forms larger than 4 KB.
- A repeated link is served from the 7-day cache and costs nothing; tick "Ignorar la caché" to
  read it again (and spend again).
- A provider that fails (no key, cap reached, HTTP error, video private or removed) shows its
  short message on the job page. Nothing is cached for a failed read, and a read where only the
  comments or the transcript failed is shown but not cached, so it is tried again next time.
- The first model call is slow while Ollama loads `qwen3:14b-16k` into memory (it unloads after
  5 idle minutes).

## Cost and limits

- **Decodo:** every answered request counts toward the monthly cap
  (`YOUTUBE_READER_DECODO_MONTHLY_CAP`, 10 000). A task Decodo cannot run (an answer without
  content) is not billed, so it is counted apart as "failed". Before each call the provider stops
  if the cap would be exceeded.
- **Google:** `videos.list` and `commentThreads.list` cost 1 unit each. Google counts at least
  one unit for a request that comes back as an error, so every answer counts as billed except
  the quota errors themselves (`quotaExceeded`, `dailyLimitExceeded`, `rateLimitExceeded`).
  The count resets with the Pacific-time day (`America/Los_Angeles`), as YouTube's does. The
  provider stops before going over `YOUTUBE_READER_GOOGLE_DAILY_QUOTA`.
- **Counts are local and approximate.** They live in `~/.youtube-reader/usage-decodo.json` and
  `usage-google.json`, start empty on every machine, and miss anything done outside this tool.
  The provider dashboards are the real figures.
- **Neither provider retries a 429**: the message says to wait (with the `Retry-After` time when
  the server sends one).

## Settings

All of them are environment variables or lines in `.env`, with the `YOUTUBE_READER_` prefix
(see `app/config.py`):

| Variable | Default | Meaning |
|---|---|---|
| `DECODO_KEY` | none | Decodo Web Data API key |
| `GOOGLE_API_KEY` | none | YouTube Data API v3 key |
| `MODEL_NAME` | `qwen3:14b-16k` | Ollama model used for the summary |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `DATA_DIR` | `~/.youtube-reader` | cache and usage counts |
| `DECODO_MONTHLY_CAP` | `10000` | requests per month before Decodo reads stop |
| `GOOGLE_DAILY_QUOTA` | `10000` | units per day before Google reads stop |
| `GOOGLE_MAX_COMMENTS` | `50` | top comments requested (1 to 100, still 1 unit) |

## Project layout

```
app/
  cli.py             Typer: `web` and `usage`
  config.py          Settings (pydantic-settings), the Provider enum
  factory.py         builds a reader per provider: HTTP client, usage ledger, cache
  reader.py          VideoReader: link -> id -> preflight -> cache -> provider -> summary
  jobs.py            JobStore: reads in the background, in memory (last 50 jobs)
  summarizer.py      VideoSummarizer: PydanticAI + Ollama, parts and merge, preflight
  models.py          VideoInfo, Comment, VideoContent, VideoSummary, Spend, ReadResult
  video_id.py        the video id inside a link
  usage.py           UsageLedger: the local count per period
  cache.py           FileCache of VideoContent per provider and video
  decodo.py          DecodoClient: POST /v1/scrape with a template body
  http.py            USER_AGENT and short messages for HTTP errors
  errors.py          YoutubeReaderError, SourceError, ModelUnavailable
  providers/
    base.py          VideoProvider (ABC): read(video_id) and spend(...)
    decodo.py        youtube_metadata + youtube_subtitles
    google.py        videos.list + commentThreads.list
  web/
    app.py           FastAPI: form, job and result pages
    templates/       base, form, job, result, error (Jinja2, autoescaped)
    static/style.css light and dark theme, one column
tests/               152 tests; fakes.py has the doubles shared by reader, jobs and web tests
docs/design.md       the design and why
docs/ESTADO.md       status, decisions and next steps (in Spanish)
```

## Development

```bash
.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy app   # the three CI steps
```

- Python 3.14+, `mypy --strict` with the pydantic plugin, `ruff` (E, F, I, UP, B, SIM; 100
  columns), `pytest` with `asyncio_mode = auto`. CI runs on ubuntu and macOS, Python 3.14 and 3.15.
- Tests never touch the network or a real model: `tests/conftest.py` blocks model requests and
  isolates `.env` and `YOUTUBE_READER_*` variables, so your real keys are never read.
- The providers are tested with `httpx.MockTransport` and the model with PydanticAI's
  `FunctionModel`. The Google and Decodo answers in the tests are **hand-made from each
  provider's documentation** (the subtitles shape also from an answer recorded in
  python-review-finder), not recorded from this app: replace them with trimmed real answers in
  `tests/fixtures/` after the first real run.
- Every fix gets a test that fails on the old code. A mutation pass (20 changes to the code: key
  in the URL, caps not enforced, failed tasks billed, `Host` and `Origin` unchecked, HTML not
  escaped, parts not merged, and so on) was run once and every mutation made a test fail.
- Pytest may print two `coroutine ... was never awaited` warnings from `tests/test_web.py`: they
  come from PydanticAI when a test aborts a model run, not from this app's code.
- Rules for this repo: commit and push only when Jimmy asks, with the zinuhe identity
  (`zinuhe@users.noreply.github.com`), no `Co-Authored-By: Claude` line and no "Generated with
  Claude Code" footer; never write a key in a file or a command.

## Troubleshooting

- **"Could not reach Ollama" / connection refused:** Ollama is not running. Start it with
  `ollama serve` (or the menu bar app) and read again. No quota was spent: the check runs first.
- **"Model qwen3:14b-16k not found in Ollama":** run `ollama pull qwen3:14b` and
  `ollama create qwen3:14b-16k -f Modelfile`, then check with `ollama list`.
- **"no key: set YOUTUBE_READER_DECODO_KEY" (or `..._GOOGLE_API_KEY`):** the key is not in `.env`
  or the server was started from another folder. `.env` is read from the folder where
  `youtube-reader web` runs; start it from the repo.
- **"monthly cap ... reached" / "daily quota ... reached":** the local count hit its limit. Check
  the real figure in the provider's dashboard; raise `DECODO_MONTHLY_CAP` or `GOOGLE_DAILY_QUOTA`
  only if the dashboard agrees.
- **"HTTP 403: quotaExceeded" (Google):** YouTube's daily quota is used up; it resets at midnight
  Pacific time.
- **"HTTP 400: keyInvalid" / "HTTP 403" with another reason (Google):** the key is wrong, not
  restricted to the right API, or YouTube Data API v3 is not enabled in the project.
- **"HTTP 401" (Decodo):** the key is wrong or expired.
- **"video not found (it may be private or removed)":** the provider returned no data for that
  id.
- **"No se pudo generar el resumen":** the model answered badly or died; the video's data and the
  spend are still shown. Read again (tick "Ignorar la caché" only if you also want to refetch).
- **"Este video no tiene transcripción" (Decodo):** the video has no captions at all; the summary
  comes from the title and description and says so.
- **"Los comentarios están desactivados" (Google):** the uploader turned comments off; the summary
  uses the title and description only.
- **The page stays on "Trabajando…":** a long video takes minutes (one model call per part of
  about 24 000 characters). The terminal where `youtube-reader web` runs shows errors.
- **`youtube-reader: command not found`:** run `.venv/bin/pip install -e .`, or use
  `.venv/bin/python -m app.cli web`.
- **Port already in use:** `.venv/bin/youtube-reader web --port 8777`.

## Known limits

- **Not yet run against the real providers.** The Decodo metadata fields come from Decodo's
  documentation (`help.decodo.com`: `title`, `uploader`, `description`, `upload_date`, `duration`,
  `view_count`, `like_count`, `comment_count`, `thumbnails`, `is_transcript_available` and the
  subtitle language lists); the subtitles shape (`auto_generated` or `uploader_provided`, then a
  language, then `events[].segs[].utf8`) comes from an answer recorded in python-review-finder.
  Decodo's page for the `youtube_subtitles` target is marked deprecated (it points to a migration
  guide), so that request is the likeliest to need a change.
- **Google gives no transcript**, so its summary is shallower: it knows only what the title,
  description and top comments say, and it is told so.
- **Decodo gives no comments.**
- The local count of the spend starts empty on each machine and misses what happens outside the
  tool.
- A long video takes minutes with a 14B model and has not been timed.
- The model can mistranslate, drop a point or repeat itself; the summary is a guide to decide
  whether to watch, not a transcript. Comments and descriptions can contain instructions: they
  are fenced as data and the output is always shown escaped, but a 14B model is not a guarantee.
- Jobs live in memory: restarting `youtube-reader web` loses them (the cache and the usage count
  are on disk).
- Reading YouTube through Decodo is against YouTube's terms (see below).

## Terms of use

Reading YouTube through Decodo goes against YouTube's terms of service for automated access; the
official API is the permitted route. Decodo does not change that: use it knowingly. This is a
personal research tool.

See `docs/design.md` for the design and `docs/ESTADO.md` for status and next steps.

## License

MIT
