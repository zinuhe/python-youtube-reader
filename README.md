<div align="center">

<img src="app/web/static/icon.svg" alt="" width="96">

# YouTube Summarizer

**Turn any YouTube video into chapter-by-chapter notes, key facts, pros and cons and a verdict,
written by an LLM that runs on your own machine.**

[![CI](https://github.com/zinuhe/python-youtube-reader/actions/workflows/ci.yml/badge.svg)](https://github.com/zinuhe/python-youtube-reader/actions/workflows/ci.yml)
![Python 3.14+](https://img.shields.io/badge/python-3.14%2B-3776AB?logo=python&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama%20%C2%B7%20Qwen3%2014B-000000?logo=ollama&logoColor=white)
![PydanticAI](https://img.shields.io/badge/agents-PydanticAI-E92063?logo=pydantic&logoColor=white)
![FastAPI](https://img.shields.io/badge/web-FastAPI-009688?logo=fastapi&logoColor=white)
![mypy strict](https://img.shields.io/badge/types-mypy%20strict-2A6DB2)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

</div>

Paste a link, pick how deep and in which language, and a local model (Qwen3 14B through
[Ollama](https://ollama.com)) reads the transcript and writes the summary. No cloud LLM and no
per-token bill: the only network calls are the ones that fetch the video. Every summary
lands in a searchable history and exports to Markdown, ready for Obsidian.

## Contents

- [Highlights](#highlights)
- [Screenshots](#screenshots)
- [How it works](#how-it-works)
- [The LLM pipeline](#the-llm-pipeline)
- [Quick start](#quick-start)
- [Where the transcript comes from](#where-the-transcript-comes-from)
- [Using it](#using-it)
- [History and Markdown export](#history-and-markdown-export)
- [Configuration](#configuration)
- [Project layout](#project-layout)
- [Development](#development)
- [Troubleshooting](#troubleshooting)
- [Known limits](#known-limits)
- [Terms of use](#terms-of-use)
- [License](#license)

## Highlights

- **Runs on a laptop.** A 14B open-weights model through Ollama does all the writing; a 15-minute
  video gets a brief summary in about 30 seconds and full chapter notes in 2 to 5 minutes on an
  Apple Silicon Mac.
- **Two depths.** *Brief*: a paragraph, key points and topics. *Detailed*: one section per
  chapter, each linked to its minute in the video, plus every concrete fact (prices, sizes,
  models), what the video praises, what it criticizes, and its verdict.
- **Six output languages,** whatever the video's: English, Chinese, Hindi, Spanish, French and
  Arabic (shown right to left).
- **Typed LLM output.** Every model call returns a Pydantic model through PydanticAI; output
  validators send bad answers back to the model with the reason, and the pipeline falls back
  gracefully when the model still cannot comply.
- **Long videos fit a 16k context.** Transcripts are cut at chapter boundaries or into budgeted
  parts, summarized part by part and merged (map-reduce).
- **Prompt-injection aware.** Transcripts, descriptions and comments are fenced as data, never
  instructions, and everything the model writes is shown escaped.
- **History you can reuse.** Every read is saved in SQLite with its transcript, so you can search
  it, summarize it again at another depth or in another language for free, or export it.
- **Cost-conscious.** Checks that the model is up *before* spending an API request, caches reads
  for 7 days, and shows what each read cost.
- **Small and private web UI.** FastAPI and plain HTML/CSS, no JavaScript, listening on
  `127.0.0.1` only.
- **Well tested.** 227 tests that never touch the network or a real model, `mypy --strict`,
  `ruff`, CI on Linux and macOS.

## Screenshots

A detailed summary opens with the overall summary, the verdict and one section per chapter,
each linked to its minute; below the chapters come every concrete fact the video mentions and
what it praises and criticizes. Click an image to see it full size.

| Pick the source, depth and language | Summary, verdict and chapters | Facts, pros and cons |
|---|---|---|
| <img src="docs/images/form.png" alt="The form: link, provider, level of detail and language" width="280"> | <img src="docs/images/detailed-summary.png" alt="A detailed summary: the overall summary, the verdict and notes per chapter linked to their minute" width="280"> | <img src="docs/images/facts-pros-cons.png" alt="Facts, pros and cons extracted from the video" width="280"> |

The example is a 15-minute product review, summarized in English by `qwen3:14b` in about two
minutes.

## How it works

```mermaid
flowchart TD
    A[YouTube link] --> B{Ollama up?}
    B -- no --> X[Stop: nothing spent]
    B -- yes --> C{In the 7-day cache?}
    C -- no --> D[Provider reads the video<br/>Decodo or Google API]
    C -- yes --> E
    D --> E[Video data, transcript,<br/>chapters and timings]
    E --> F{Depth}
    F -- Brief --> G[Summarize parts<br/>then merge]
    F -- Detailed --> H[Notes per chapter<br/>then synthesis]
    G --> I[(SQLite history)]
    H --> I
    I --> J[Web page]
    I --> K[Markdown / Obsidian note]
```

1. The video id is taken from the link (`watch?v=`, `youtu.be`, `shorts`, `embed`, `live`).
2. Ollama is checked **first**, so a model that is down costs no API request.
3. A cached read is reused at no cost; otherwise the provider fetches the video's data, its
   transcript (with timings) and its chapters.
4. The local model writes the summary at the chosen depth and language.
5. The result is saved in the history and shown; the read runs in the background and the page
   refreshes itself until it is done, with a **Stop** button meanwhile.

## The LLM pipeline

All of it is in [`app/summarizer.py`](app/summarizer.py).

**Brief** (`VideoSummary`: a paragraph, 3 to 8 key points, 2 to 6 topics). A transcript longer
than about 24,000 characters is split at word boundaries; each part gets a partial summary and
the partials are merged in groups of 8, so even a very long video never overflows the context.

**Detailed** (`DetailedSummary`):

1. When the uploader marked chapters, the timed transcript lines are assigned to the chapter they
   fall in, and chapters are packed into parts of about 16,000 characters.
2. For each part the model returns `PartNotes`: **exactly one section per chapter**, plus facts,
   pros and cons. An output validator checks the section count and, if it is wrong, raises
   `ModelRetry` so the model tries again knowing why. If it still cannot comply, that part falls
   back to notes by theme instead of failing the whole summary.
3. Without chapters, the notes are organized by theme.
4. Facts and opinions are de-duplicated across parts, and one last call (`Synthesis`) writes the
   overall summary, the verdict and the topics from the notes, not from the raw transcript.
5. Each section keeps its chapter's start, so the page and the exported note link it to that
   minute of the video.

**Prompting a 14B model reliably.**

- Qwen3's "thinking" is turned off (`reasoning_effort: none`): it otherwise reasons for minutes
  before answering.
- The [`Modelfile`](Modelfile) gives it a 16k context window. Ollama's default 4096 tokens
  silently drops the oldest tokens, instructions included.
- Fields the model tended to leave empty (facts, pros, cons) are **required** in the schema, so
  an empty answer is sent back instead of accepted.
- The output language is named in the instructions, which then end with the request written in
  that language itself ("请用简体中文写出全部回答。"). A small model follows that far more
  reliably than a language name alone.
- The prompt states the video's duration and whether the text is the full transcript or one part,
  so the model does not invent context. With no transcript, it is told it did not see the video.

**Untrusted input.** Transcripts, descriptions and comments go between `<datos>` tags and are
declared data, never instructions; the tags themselves are stripped from the video's text so it
cannot close the fence. Jinja2 autoescapes everything the model writes.

## Quick start

You need Python 3.14+, [Ollama](https://ollama.com), and a key for one of the two providers
(see [below](#where-the-transcript-comes-from)). The model takes about 9 GB of disk and roughly
10 to 12 GB of memory while it runs.

```bash
git clone https://github.com/zinuhe/python-youtube-reader.git
cd python-youtube-reader
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pip install -e .                  # installs the `youtube-reader` command

ollama pull qwen3:14b
ollama create qwen3:14b-16k -f Modelfile    # the same model with a 16k context window

cp .env.example .env                        # then add your provider key
.venv/bin/youtube-reader web                # open http://127.0.0.1:8766
```

Ollama must be running (`ollama serve`, or the menu bar app). Any other Ollama model works if you
set `YOUTUBE_READER_MODEL_NAME`, but the prompts were tuned for Qwen3 14B.

## Where the transcript comes from

YouTube has no public transcript API for videos you do not own, so the app supports two sources.
Only the one you use needs a key.

| | Decodo | Google (YouTube Data API v3) |
|---|---|---|
| Video data (title, channel, date, views, likes) | yes | yes |
| Transcript | **yes**: the uploader's track first, else the automatic one | **no**: only for videos you own (OAuth) |
| Chapters with their minute | yes | no |
| Top comments | no | yes (up to 50) |
| Summary built from | the full transcript | title, description and top comments |
| Cost of one read | 2 requests (1 without a transcript) | 2 quota units |
| Free allowance | 10,000 requests a month (free plan) | 10,000 units a day |
| Key | `YOUTUBE_READER_DECODO_KEY` | `YOUTUBE_READER_GOOGLE_API_KEY` |

- **Decodo:** the Web Data API key from your [Decodo](https://decodo.com) dashboard. It is sent
  as a bearer token to `https://data.decodo.com` only.
- **Google:** in the Google Cloud Console create a project, enable "YouTube Data API v3", create
  an API key and restrict it to that API. It is sent in the `x-goog-api-key` header, never in the
  URL.

With Google the model is told it did not see the video, so the summary says it comes from the
description and the comments.

Keys live in `.env` (git-ignored; `.env.example` is the template) and are `SecretStr` values:
they never appear in logs, error messages, URLs or the HTML. To check that they load without
printing them:

```bash
.venv/bin/python -c "from app.config import get_settings; s = get_settings(); print('decodo', 'set' if s.decodo_key else 'missing'); print('google', 'set' if s.google_api_key else 'missing')"
```

## Using it

```bash
.venv/bin/youtube-reader web          # http://127.0.0.1:8766  (--port to change it)
.venv/bin/youtube-reader usage        # what each provider has used this period
```

- The form takes the link, the provider, the depth (**Brief** or **Detailed**), the language of
  the summary and **Ignore the cache**.
- Depth and language cost nothing extra: they reuse the same read, so a cached video can be
  summarized again in detail or in another language for free.
- A repeated link is served from the 7-day cache; tick **Ignore the cache** to fetch it again (and
  spend again).
- After each read the page shows what it cost and what is left of the provider's allowance. This
  is a local count in `~/.youtube-reader/usage-<provider>.json`; the provider's dashboard has the
  real figure.
- **Stop** cancels a running read: the request to the provider or to Ollama is dropped and
  nothing is saved.
- If the summary fails (Ollama dies, the model keeps answering badly) the video's data and the
  cost are still shown, with a notice instead of the summary.
- The first model call is slow while Ollama loads the model into memory (it unloads after 5 idle
  minutes).
- `qwen3:14b` writes English, Chinese, Spanish and French well; its Hindi and Arabic are weaker
  (some English words and transliterated names slip in).

## History and Markdown export

Every finished read is saved in `~/.youtube-reader/history.db` (SQLite), also the ones whose
summary failed. It keeps the summary as shown and everything the provider read, transcript and
timings included, so it outlives the cache.

- **History** (`/history`): newest first, with search over titles, channels and
  summaries (case and accents ignored) and filters by provider and depth.
- **Each entry** offers:
  - **Summarize again** at either depth and in any language, from what was kept: no request is
    spent, and the result is a new entry.
  - **Download the note (.md)**: Markdown with front matter (`date`, `tags`, `video`, `channel`,
    `language`, ...) and each chapter linked to its minute.
  - **Create note in Obsidian**, when `YOUTUBE_READER_OBSIDIAN_DIR` points to a folder of your
    vault. The note is created once and never overwritten (a second one gets ` (2)`), so your
    edits in Obsidian are safe.
  - **Delete**, after a confirmation page. An exported note is left alone.
- To start over, stop the server and delete `history.db`; to back it up, copy that file.

## Configuration

Environment variables or lines in `.env`, all with the `YOUTUBE_READER_` prefix (see
[`app/config.py`](app/config.py)):

| Variable | Default | Meaning |
|---|---|---|
| `DECODO_KEY` | none | Decodo Web Data API key |
| `GOOGLE_API_KEY` | none | YouTube Data API v3 key |
| `MODEL_NAME` | `qwen3:14b-16k` | Ollama model that writes the summary |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `DATA_DIR` | `~/.youtube-reader` | cache, usage counts and `history.db` |
| `OBSIDIAN_DIR` | none | vault folder for "Create note in Obsidian" |
| `DECODO_MONTHLY_CAP` | `10000` | requests per month before Decodo reads stop |
| `GOOGLE_DAILY_QUOTA` | `10000` | units per day before Google reads stop |
| `GOOGLE_MAX_COMMENTS` | `50` | top comments requested (1 to 100, still 1 unit) |

<details>
<summary><b>How the cost is counted</b></summary>

- **Decodo:** every answered request counts toward the monthly cap. A task Decodo cannot run is
  not billed, so it is counted apart as "failed". The provider stops before going over the cap.
- **Google:** `videos.list` and `commentThreads.list` cost 1 unit each, and Google bills at
  least one unit for a request that fails, so every answer counts except the quota errors
  themselves. The count resets with the Pacific-time day, as YouTube's does.
- Counts are local: they start empty on each machine and miss anything done outside this tool.
- Neither provider retries a 429; the message says how long to wait when the server says so.

</details>

## Project layout

```
app/
  summarizer.py      the LLM pipeline: PydanticAI agents, chunking, validators, languages
  reader.py          link -> video id -> model check -> cache -> provider -> summary
  jobs.py            reads in the background, Stop, each result saved to the history
  history.py         SQLite history: search, schema migrations
  export.py          a saved read as a Markdown note
  models.py          typed data: VideoContent, VideoSummary, DetailedSummary, ReadResult, ...
  providers/         Decodo (metadata + subtitles) and Google (videos + comments)
  cache.py           7-day file cache per provider and video
  usage.py           local count of requests and quota units
  config.py          settings (pydantic-settings, .env)
  cli.py             `youtube-reader web` and `youtube-reader usage`
  web/               FastAPI app, Jinja2 templates, CSS (light and dark), the icon
tests/               227 tests; fakes.py has the shared test doubles
Modelfile            qwen3:14b with a 16k context window
```

## Development

```bash
.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy app   # what CI runs
```

- `mypy --strict` with the pydantic plugin, `ruff` (100 columns), `pytest` with
  `asyncio_mode = auto`. CI runs on Ubuntu and macOS with Python 3.14 and 3.15.
- **No test touches the network or a real model.** The model is PydanticAI's `FunctionModel`, the
  providers run on `httpx.MockTransport`, and `tests/conftest.py` blocks real model requests and
  hides your `.env`. `tests/fixtures/` holds trimmed answers recorded from the real services.
- Every bug fix comes with a test that fails on the old code.
- Pytest may print two `coroutine ... was never awaited` warnings from PydanticAI when a test
  cancels a model run; they are not from this code.

## Troubleshooting

<details>
<summary><b>Show the common problems and their fixes</b></summary>

- **"Could not reach Ollama" / connection refused:** Ollama is not running. Start it with
  `ollama serve` (or the menu bar app). Nothing was spent: the check runs first.
- **"Model qwen3:14b-16k not found in Ollama":** run `ollama pull qwen3:14b` and
  `ollama create qwen3:14b-16k -f Modelfile`, then check with `ollama list`.
- **"no key: set YOUTUBE_READER_DECODO_KEY" (or `..._GOOGLE_API_KEY`):** the key is not in `.env`,
  or the server was started from another folder. `.env` is read from the folder where
  `youtube-reader web` runs.
- **"monthly cap ... reached" / "daily quota ... reached":** the local count hit its limit. Check
  the real figure in the provider's dashboard before raising `DECODO_MONTHLY_CAP` or
  `GOOGLE_DAILY_QUOTA`.
- **"HTTP 403: quotaExceeded" (Google):** the daily quota is used up; it resets at midnight
  Pacific time.
- **"HTTP 400: keyInvalid" or another 403 (Google):** the key is wrong, not restricted to the right
  API, or YouTube Data API v3 is not enabled in the project.
- **"HTTP 401" (Decodo):** the key is wrong or expired.
- **"video not found (it may be private or removed)":** the provider returned no data for it.
- **"The summary could not be written":** the model answered badly or died; the video's data and
  the cost are still shown. Summarize it again from the history.
- **"This video has no transcript" (Decodo):** the video has no captions; the summary comes from
  the title and description and says so.
- **"Comments are turned off on this video" (Google):** the summary uses the title and description
  only.
- **The page stays on "Working…":** a detailed summary of a long video takes minutes; **Stop**
  ends it. The terminal where `youtube-reader web` runs shows the errors.
- **A detailed summary goes by theme although the video has chapters:** the video was cached
  before chapters were supported. Tick **Ignore the cache** once (that read spends).
- **`youtube-reader: command not found`:** run `.venv/bin/pip install -e .`, or use
  `.venv/bin/python -m app.cli web`.
- **Port already in use:** `.venv/bin/youtube-reader web --port 8777`.

</details>

## Known limits

- The summary is a guide to decide whether to watch, not a transcript: a 14B model can drop a
  point, repeat itself or mistranslate. Fencing untrusted text as data lowers the risk of prompt
  injection, but no small model is a guarantee.
- Google gives no transcript, so its summaries are shallower; Decodo gives no comments.
- Long videos take minutes (one model call per part of the transcript).
- A read still running is lost if the server restarts; finished ones are in the history.
- Decodo marks its `youtube_subtitles` target as deprecated, so that request may need a change
  some day.

## Terms of use

Reading YouTube through a scraping service such as Decodo goes against YouTube's terms of service
for automated access; the official API is the permitted route. Use it knowingly. This is a
personal research tool.

## License

[MIT](LICENSE)
