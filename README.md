# python-youtube-reader

Paste a YouTube link in a small local web page, pick where to read it from (**Decodo** or the
**official Google API**), and get the video's data plus a summary written by a local
model (Ollama + PydanticAI), either brief or detailed (notes per chapter with their minute, the
concrete facts, what the video praises and criticizes, and its verdict), in the language you choose
(English, Chinese, Hindi, Spanish, French or Arabic; Spanish by default). After each read the page
shows what the chosen provider spent. Every read is kept in a local history (SQLite) that can be
searched, summarized again without spending, and exported as a note for Obsidian.

The page is plain HTML and CSS (no JavaScript); while a video is being read it refreshes itself.

## Contents

- [How it works](#how-it-works)
- [What each provider reads](#what-each-provider-reads)
- [Setup](#setup)
- [Keys](#keys)
- [Use](#use)
- [History and Obsidian](#history-and-obsidian)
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
   `shorts`, `embed`, `live`); anything else is refused with a message.
2. `app/reader.py` checks that Ollama is up **before** calling the provider, so a model that is
   down costs no quota.
3. A cached read (7 days, per provider and video) is reused at no cost; otherwise the provider
   reads the video and what it spent is added to its local count.
4. `app/summarizer.py` asks the local model for a typed summary (`VideoSummary`: a paragraph,
   3 to 8 key points, a few topics) in the chosen language, whatever the video's. The
   instructions are in Spanish; they name the language and end with the request written in that
   language, which a 14B model follows more reliably. A long transcript is cut into parts of
   about 24,000 characters, each part is summarized, and the partial summaries are merged.
   Anything that comes from the video (transcript, description, comments) is data between
   `<datos>` tags, never instructions, and the tags are stripped from it.
   The **detailed** mode (`DetailedSummary`) takes notes instead. When the uploader marked
   chapters and the transcript has timings (Decodo), the transcript is cut at the chapters and
   the model writes one section per chapter, each linked to its minute in the video; otherwise
   it writes sections by theme. Each part also gives the concrete facts (prices, measures,
   models), what the video praises and what it criticizes; a last call writes the overall
   summary, the verdict and the topics from those notes. Parts are about 16,000 characters.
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
| Counted against | monthly cap (default 10,000 requests) | daily quota (default 10,000 units; resets at midnight Pacific time) |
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

You need Python 3.14 or newer (`brew install python@3.14` if `python3 --version` is older) and
[Ollama](https://ollama.com). The model takes about 9 GB of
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

## Keys

Only the provider you use needs a key. `.env` is in `.gitignore`; the template `.env.example` is
committed. Never commit `.env` and never paste a key in a chat or a command (the commands above
read it from `.env`). Keys are `SecretStr` values: they never appear in logs, error messages,
URLs or the HTML.

- **Decodo** (`YOUTUBE_READER_DECODO_KEY`): the Web Data API key from your Decodo dashboard,
  the same one python-review-finder uses. It is sent as `Authorization: Bearer ...` to
  `https://data.decodo.com` only. The free plan allows 10,000 requests a month.
- **Google** (`YOUTUBE_READER_GOOGLE_API_KEY`): in the Google Cloud Console create a project,
  enable "YouTube Data API v3", then Credentials, Create credentials, API key, and restrict the
  key to that API. It is sent in the `x-goog-api-key` header, never in the URL. YouTube gives
  each project 10,000 quota units a day by default; check your project's quota page.

To check that the keys load without printing them:

```bash
.venv/bin/python -c "from app.config import get_settings; s = get_settings(); print('decodo key', 'set' if s.decodo_key else 'missing'); print('google key', 'set' if s.google_api_key else 'missing')"
```

## Use

```bash
.venv/bin/youtube-reader web          # http://127.0.0.1:8766  (--port to change it)
.venv/bin/youtube-reader usage        # what each provider has used this period
```

- The form takes the link, the provider (Decodo or Google API), the level of detail (Brief or
  Detailed), the language of the summary and "Ignore the cache".
- The language costs nothing extra either, and an Arabic summary is shown right to left.
  `qwen3:14b` writes English, Chinese, Spanish and French well; its Hindi and Arabic are weaker.
- The detail level costs nothing extra: it uses the same read, so a cached video can be
  summarized again in detail for free. A detailed summary takes several minutes (about 5 for a
  15-minute video with `qwen3:14b-16k`).
- A video read before chapters were supported has no line timings in the cache: its detailed
  summary goes by theme. Tick "Ignore the cache" once to get the chapters (that read spends).
- The server listens on `127.0.0.1` only and refuses requests with another `Host`, POSTs from
  another `Origin` and forms larger than 4 KB.
- A repeated link is served from the 7-day cache and costs nothing; tick "Ignore the cache" to
  read it again (and spend again).
- A provider that fails (no key, cap reached, HTTP error, video private or removed) shows its
  short message on the job page. Nothing is cached for a failed read, and a read where only the
  comments or the transcript failed is shown but not cached, so it is tried again next time.
- While a read runs, **Stop** stops it: the request to the provider or to Ollama is dropped and
  nothing is saved in the history. If the provider had already answered, that read is in the
  cache, so reading the video again does not spend again.
- The first model call is slow while Ollama loads `qwen3:14b-16k` into memory (it unloads after
  5 idle minutes).

## History and Obsidian

Every finished read is saved in `~/.youtube-reader/history.db` (SQLite), also the ones whose
summary failed. A row keeps the summary as it was shown and everything the provider read
(transcript and timings included), so it outlives the 7-day cache.

- **History** (top of every page, `/history`): newest first, 25 per page, with a search box
  (every word must appear in the title, the channel or the summary; case and accents ignored) and
  filters by provider and level of detail.
- **An entry** (`/history/<n>`) shows the summary and offers:
  - **Summarize again**, brief or detailed and in any of the languages, from what was kept: no
    request or quota unit is spent, and the new summary is saved as a new entry. The other
    reads of the same video are listed below.
  - **Download the note (.md)**: the summary as Markdown with front matter (`date`, `tags`,
    `video`, `channel`, `language`, ...) and each chapter linked to its minute.
  - **Create note in Obsidian**, when `YOUTUBE_READER_OBSIDIAN_DIR` names a folder of the vault:
    the note is written there once, named `<title> - <brief|detailed> <date>.md`. It is never
    overwritten (a second note gets ` (2)`), so what you edit in Obsidian is safe; the history
    remembers the file name.
  - **Delete**, after a confirmation page. It does not touch a note already exported.
- To start over, stop the server and delete `history.db`; to keep a copy, copy that file.

## Cost and limits

- **Decodo:** every answered request counts toward the monthly cap
  (`YOUTUBE_READER_DECODO_MONTHLY_CAP`, 10,000). A task Decodo cannot run (an answer without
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
| `DATA_DIR` | `~/.youtube-reader` | cache, usage counts and the history (`history.db`) |
| `DECODO_MONTHLY_CAP` | `10000` | requests per month before Decodo reads stop |
| `GOOGLE_DAILY_QUOTA` | `10000` | units per day before Google reads stop |
| `GOOGLE_MAX_COMMENTS` | `50` | top comments requested (1 to 100, still 1 unit) |
| `OBSIDIAN_DIR` | none | vault folder where "Create note in Obsidian" writes notes |

## Project layout

```
app/
  cli.py             Typer: `web` and `usage`
  config.py          Settings (pydantic-settings), the Provider enum
  factory.py         builds a reader per provider: HTTP client, usage ledger, cache
  reader.py          VideoReader: link -> id -> preflight -> cache -> provider -> summary
  jobs.py            JobStore: reads in the background (last 50 in memory), each saved
  history.py         HistoryStore: every read in SQLite, search, schema migrations
  export.py          a kept read as a Markdown note for Obsidian
  summarizer.py      VideoSummarizer: PydanticAI + Ollama, brief (parts and merge) and
                     detailed (notes per chapter or theme, then a synthesis), preflight
  models.py          VideoInfo, Chapter, Cue, VideoContent, VideoSummary, DetailedSummary,
                     Spend, ReadResult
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
tests/               226 tests; fakes.py has the doubles shared by reader, jobs and web tests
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
  `FunctionModel`. Most provider answers in the tests are hand-made to cover edge cases;
  `tests/fixtures/` holds trimmed answers recorded from the real services.
- Every fix gets a test that fails on the old code.
- Pytest may print two `coroutine ... was never awaited` warnings from `tests/test_web.py`: they
  come from PydanticAI when a test aborts a model run, not from this app's code.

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
- **"The summary could not be written":** the model answered badly or died; the video's data and
  the spend are still shown. Read again (tick "Ignore the cache" only if you also want to refetch).
- **"This video has no transcript" (Decodo):** the video has no captions at all; the summary
  comes from the title and description and says so.
- **"Comments are turned off on this video" (Google):** the uploader turned comments off; the
  summary uses the title and description only.
- **The page stays on "Working…":** a detailed summary or a long video takes minutes (one model
  call per part of about 24,000 characters); **Stop** ends it. The terminal where
  `youtube-reader web` runs shows errors.
- **`youtube-reader: command not found`:** run `.venv/bin/pip install -e .`, or use
  `.venv/bin/python -m app.cli web`.
- **Port already in use:** `.venv/bin/youtube-reader web --port 8777`.

## Known limits

- Decodo's page for the `youtube_subtitles` target is marked deprecated (it points to a
  migration guide), so that request may need a change some day.
- **Google gives no transcript**, so its summary is shallower: it knows only what the title,
  description and top comments say, and it is told so.
- **Decodo gives no comments.**
- The local count of the spend starts empty on each machine and misses what happens outside the
  tool.
- A long video takes minutes with a 14B model (one model call per part of the transcript).
- The model can mistranslate, drop a point or repeat itself; the summary is a guide to decide
  whether to watch, not a transcript. Comments and descriptions can contain instructions: they
  are fenced as data and the output is always shown escaped, but a 14B model is not a guarantee.
- A read that is still running is lost if `youtube-reader web` is restarted; finished ones are
  in the history.
- Reading YouTube through Decodo is against YouTube's terms (see below).

## Terms of use

Reading YouTube through Decodo goes against YouTube's terms of service for automated access; the
official API is the permitted route. Decodo does not change that: use it knowingly. This is a
personal research tool.

## License

MIT
