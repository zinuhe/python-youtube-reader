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
per-token bill. Every summary lands in a searchable history and exports to Markdown, ready for
Obsidian.

## Highlights

- **Runs on a laptop.** A 15-minute video gets a brief summary in about 30 seconds and full
  chapter notes in 2 to 5 minutes on an Apple Silicon Mac.
- **Two depths.** *Brief*: a paragraph, key points and topics. *Detailed*: notes per chapter
  linked to their minute, every concrete fact, the pros, the cons and a verdict.
- **Six output languages,** whatever the video's: English, Chinese, Hindi, Spanish, French and
  Arabic.
- **Typed, validated LLM output** with PydanticAI: bad answers go back to the model with the
  reason, and long videos are split to fit a 16k context.
- **Reusable history.** Summarize a saved video again at another depth or in another language
  without spending a request.
- **Well tested.** 227 tests that never touch the network or a real model, `mypy --strict`, CI on
  Linux and macOS.

## Screenshots

| Pick the source, depth and language | Summary, verdict and chapters | Facts, pros and cons |
|---|---|---|
| <img src="docs/images/form.png" alt="The form: link, provider, level of detail and language" width="280"> | <img src="docs/images/detailed-summary.png" alt="A detailed summary: the overall summary, the verdict and notes per chapter linked to their minute" width="280"> | <img src="docs/images/facts-pros-cons.png" alt="Facts, pros and cons extracted from the video" width="280"> |

A 15-minute product review, summarized in English by `qwen3:14b` in about two minutes.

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

The pipeline lives in [`app/summarizer.py`](app/summarizer.py). What makes a 14B model reliable
here:

- **Map-reduce over chapters.** Transcript lines are assigned to their chapter and packed into
  parts of about 16,000 characters; each part returns exactly one section per chapter (an output
  validator raises `ModelRetry` otherwise), then one last call writes the summary and verdict
  from the notes.
- **Thinking off, 16k context.** Qwen3's reasoning is disabled (`reasoning_effort: none`), and the
  [`Modelfile`](Modelfile) raises Ollama's default 4096-token window, which silently drops the
  instructions.
- **Required fields.** Facts, pros and cons are required in the schema, so an empty answer is
  sent back instead of accepted.
- **Language by example.** The instructions end with the request written in the target language
  ("请用简体中文写出全部回答。"), which a small model follows far better than a language name.
- **Untrusted input fenced.** Transcripts, descriptions and comments go between tags declared as
  data, never instructions, and everything the model writes is escaped.

## Quick start

You need Python 3.14+, [Ollama](https://ollama.com) (the model takes about 9 GB of disk and 10 to
12 GB of memory) and a key for one of the two providers below.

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

`youtube-reader usage` shows what each provider has used this period.

### Where the transcript comes from

YouTube has no public transcript API for videos you do not own, so there are two sources; only
the one you use needs a key.

| | Decodo | Google (YouTube Data API v3) |
|---|---|---|
| Transcript and chapters | **yes** | **no** (title, description and top comments only) |
| Cost of one read | 2 requests | 2 quota units |
| Free allowance | 10,000 requests a month | 10,000 units a day |
| Key in `.env` | `YOUTUBE_READER_DECODO_KEY` | `YOUTUBE_READER_GOOGLE_API_KEY` |

Keys are `SecretStr` values: they never appear in logs, error messages, URLs or the HTML.

## Using it

- Choose the provider, **Brief** or **Detailed**, and the language. A repeated link comes from the
  7-day cache; **Ignore the cache** fetches it again (and spends again).
- The read runs in the background; the page refreshes itself and has a **Stop** button.
- Every read is saved in `~/.youtube-reader/history.db`. From the **History** page you can search,
  summarize again, download a Markdown note or delete an entry.
- **Create note in Obsidian** appears when `YOUTUBE_READER_OBSIDIAN_DIR` points to a folder of your
  vault. Notes are never overwritten.
- `qwen3:14b` writes English, Chinese, Spanish and French well; its Hindi and Arabic are weaker.

## Configuration

Environment variables or lines in `.env`, all with the `YOUTUBE_READER_` prefix (see
[`app/config.py`](app/config.py)):

| Variable | Default | Meaning |
|---|---|---|
| `MODEL_NAME` | `qwen3:14b-16k` | Ollama model that writes the summary |
| `OLLAMA_BASE_URL` | `http://localhost:11434/v1` | Ollama's OpenAI-compatible endpoint |
| `DATA_DIR` | `~/.youtube-reader` | cache, usage counts and `history.db` |
| `OBSIDIAN_DIR` | none | vault folder for "Create note in Obsidian" |
| `DECODO_MONTHLY_CAP` | `10000` | requests per month before Decodo reads stop |
| `GOOGLE_DAILY_QUOTA` | `10000` | units per day before Google reads stop |
| `GOOGLE_MAX_COMMENTS` | `50` | top comments requested (1 to 100) |

## Development

```bash
.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy app   # what CI runs
```

No test touches the network or a real model: the model is PydanticAI's `FunctionModel` and the
providers run on `httpx.MockTransport`.

## Troubleshooting

<details>
<summary><b>Common problems and their fixes</b></summary>

- **"Could not reach Ollama":** start it with `ollama serve` (or the menu bar app). Nothing was
  spent: that check runs first.
- **"Model qwen3:14b-16k not found in Ollama":** run the two `ollama` commands of the quick start.
- **"no key: set YOUTUBE_READER_..._KEY":** the key is not in `.env`, or the server was started
  from another folder; `.env` is read from the current folder.
- **"monthly cap ... reached" / "daily quota ... reached":** the local count hit its limit; check
  the provider's dashboard before raising it.
- **"The summary could not be written":** the video's data is still shown; summarize it again
  from the history.
- **The page stays on "Working…":** a detailed summary of a long video takes minutes; **Stop**
  ends it.
- **Port already in use:** `youtube-reader web --port 8777`.

</details>

## Known limits

- The summary helps decide whether to watch; a 14B model can drop a point or mistranslate, and
  no small model is a guarantee against prompt injection.
- Google gives no transcript, so its summaries are shallower.
- Reading YouTube through a scraping service such as Decodo goes against YouTube's terms of
  service; the official API is the permitted route. This is a personal research tool.

## License

[MIT](LICENSE)
