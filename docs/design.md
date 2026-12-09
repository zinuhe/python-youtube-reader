# python-youtube-reader: design

Approved plan (2026-12-09): link -> video id -> cache or provider -> summary in Spanish with a
local model -> page with the data, the summary and the provider's spend.

Decisions:

1. **Two providers behind one interface** (`app/providers/base.py`): Decodo (metadata +
   transcript) and Google (metadata + description + top comments; the official API cannot give
   transcripts without OAuth and ownership of the video).
2. **Spend is quota, not money**: Decodo requests per UTC month, Google units per Pacific-time
   day, from a local ledger (`app/usage.py`).
3. **FastAPI + Jinja2**, HTML and CSS only; progress through `<meta http-equiv="refresh">`.
4. **Local model through PydanticAI + Ollama**, typed output (`VideoSummary`), long transcripts
   summarized in parts and merged. Text from the video is data between `<datos>` tags.
5. Code is copied from python-review-finder (Decodo client, usage count, summarizer batching,
   host and origin checks), not imported: the two repos stay independent.

Out of scope: history, accounts, playlists and channels, chapters with timestamps, downloading
video or audio, modes with other models, listening outside 127.0.0.1.
