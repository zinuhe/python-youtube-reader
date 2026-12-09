# python-youtube-reader

Paste a YouTube link in a small local web page, pick where to read it from (**Decodo** or the
**official Google API**), and get the video's data plus a summary in Spanish written by a local
model (Ollama + PydanticAI). After each read the page shows what the chosen provider spent.

The page is plain HTML and CSS (no JavaScript); while a video is being read it refreshes itself.

## What each provider reads

| | Decodo | Google (YouTube Data API v3) |
|---|---|---|
| Video data (title, channel, date, views, likes) | yes | yes |
| Transcript | **yes** (uploader's track first, else automatic) | **no**: the API only gives transcripts of videos you own (OAuth) |
| Top comments | no | yes (up to 50) |
| Summary built from | the full transcript | title, description and top comments |
| Cost of one read | 2 requests (1 without a transcript) | 2 quota units |
| Counted against | monthly cap (default 10 000 requests) | daily quota (default 10 000 units, resets at midnight Pacific) |

The result page says which basis the summary used. With Google the model is told it did not see
the video, so the summary says it comes from the description and comments.

The spend shown is a **local count** (`~/.youtube-reader/usage-<provider>.json`); the Decodo
dashboard and Google Cloud Console are the real figures. `youtube-reader usage` prints both.

## Setup

Python 3.14+ and [Ollama](https://ollama.com) with a model that follows instructions in Spanish.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt -e .
ollama create qwen3:14b-16k -f Modelfile   # qwen3:14b with a 16k context window
cp .env.example .env                       # then fill in the keys you will use
```

Keys (only the provider you use needs one; `.env` is git-ignored and keys are never logged):

- `YOUTUBE_READER_DECODO_KEY`: Decodo Web Data API key.
- `YOUTUBE_READER_GOOGLE_API_KEY`: Google Cloud Console, enable "YouTube Data API v3", create an
  API key and restrict it to that API.

Other settings (all `YOUTUBE_READER_*`): `MODEL_NAME`, `OLLAMA_BASE_URL`, `DATA_DIR`,
`DECODO_MONTHLY_CAP`, `GOOGLE_DAILY_QUOTA`, `GOOGLE_MAX_COMMENTS`.

## Use

```bash
.venv/bin/youtube-reader web          # http://127.0.0.1:8766  (--port to change it)
.venv/bin/youtube-reader usage        # what each provider has used this period
```

- The server listens on `127.0.0.1` only and refuses other `Host` and `Origin` headers.
- Ollama is checked **before** the provider is called, so a model that is down costs no quota.
- A repeated link is served from a 7-day cache and costs nothing; tick "Ignorar la caché" to read
  it again.
- A long transcript is summarized in parts and merged; a very long video takes minutes.
- If the summary fails the video's data and the spend are still shown.

## Development

```bash
.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy app   # the three CI steps
```

Tests never touch the network or a real model (`tests/conftest.py` blocks model requests and
isolates `.env`). The Google and Decodo answers in the tests are hand-made from each provider's
documentation, not recorded: see `docs/ESTADO.md`.

## Terms of use

Reading YouTube through Decodo goes against YouTube's terms of service; the official API is the
permitted route. This is a personal research tool.

## License

MIT
