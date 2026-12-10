"""Every read, kept in SQLite: the summary as it was shown and what the provider read.

One row per read, summary or not (a read whose summary failed can be summarized again from what
was stored, without spending). The full ``ReadResult`` is stored as JSON, transcript and timings
included, so a summary can be redone at another level after the cache has expired; a few columns
are copied out of it to list, filter and search. ``search_text`` is lowercased and without
accents, so "camion" finds "Camión".

The methods are blocking and open a connection per call: callers in async code run them with
``asyncio.to_thread``, and each thread gets its own connection.
"""

import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.config import Provider
from app.models import Detail, ReadResult

PAGE_SIZE = 25

# Each entry takes the schema from version N to N+1; ``PRAGMA user_version`` says where a file is.
MIGRATIONS = [
    """
    CREATE TABLE summaries (
        id INTEGER PRIMARY KEY,
        created_at TEXT NOT NULL,
        video_id TEXT NOT NULL,
        title TEXT NOT NULL,
        channel TEXT NOT NULL,
        provider TEXT NOT NULL,
        detail TEXT NOT NULL,
        has_summary INTEGER NOT NULL,
        search_text TEXT NOT NULL,
        obsidian_note TEXT,
        result TEXT NOT NULL
    );
    CREATE INDEX summaries_video ON summaries (video_id);
    CREATE INDEX summaries_created ON summaries (created_at);
    """,
    # The levels got English names (the JSON keeps the old ones; ``Detail`` still reads them).
    """
    UPDATE summaries SET detail = CASE detail
        WHEN 'breve' THEN 'brief' WHEN 'detallado' THEN 'detailed' ELSE detail END;
    """,
]


@dataclass(frozen=True)
class Entry:
    id: int
    created_at: datetime
    result: ReadResult
    # The file name of the note it was exported to, inside the Obsidian folder; None if never.
    obsidian_note: str | None = None


@dataclass(frozen=True)
class Page:
    entries: list[Entry]
    total: int
    page: int
    pages: int


def fold(text: str) -> str:
    """Lowercase, without accents and with single spaces: how text is compared in searches."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


def _search_text(result: ReadResult) -> str:
    info = result.content.info
    parts = [info.title, info.channel]
    if result.summary:
        parts += [result.summary.summary, *result.summary.key_points, *result.summary.topics]
    if result.detailed:
        d = result.detailed
        parts += [d.summary, d.verdict, *d.facts, *d.pros, *d.cons, *d.topics]
        parts += [f"{s.title} {s.body}" for s in d.sections]
    return fold(" ".join(parts))


def _like(word: str) -> str:
    escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class HistoryStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as db:
            db.row_factory = sqlite3.Row
            with db:  # commits, or rolls back on an error
                yield db

    def add(self, result: ReadResult, when: datetime | None = None) -> int:
        info = result.content.info
        created = (when or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds")
        has_summary = result.summary is not None or result.detailed is not None
        with self._connect() as db:
            cursor = db.execute(
                "INSERT INTO summaries (created_at, video_id, title, channel, provider, detail,"
                " has_summary, search_text, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    created,
                    info.id,
                    info.title,
                    info.channel,
                    result.content.provider.value,
                    result.detail.value,
                    int(has_summary),
                    _search_text(result),
                    result.model_dump_json(),
                ),
            )
            assert cursor.lastrowid is not None
            return cursor.lastrowid

    def get(self, entry_id: int) -> Entry | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM summaries WHERE id = ?", (entry_id,)).fetchone()
        return _entry(row) if row else None

    def search(
        self,
        query: str = "",
        provider: Provider | None = None,
        detail: Detail | None = None,
        page: int = 1,
        page_size: int = PAGE_SIZE,
    ) -> Page:
        """Newest first; every word of ``query`` must appear (title, channel or summary)."""
        where: list[str] = []
        args: list[object] = []
        for word in fold(query).split():
            where.append("search_text LIKE ? ESCAPE '\\'")
            args.append(_like(word))
        if provider is not None:
            where.append("provider = ?")
            args.append(provider.value)
        if detail is not None:
            where.append("detail = ?")
            args.append(detail.value)
        condition = f"WHERE {' AND '.join(where)}" if where else ""
        with self._connect() as db:
            total = db.execute(f"SELECT COUNT(*) FROM summaries {condition}", args).fetchone()[0]
            pages = max(1, -(-total // page_size))
            page = min(max(1, page), pages)
            rows = db.execute(
                f"SELECT * FROM summaries {condition} ORDER BY created_at DESC, id DESC"
                " LIMIT ? OFFSET ?",
                [*args, page_size, (page - 1) * page_size],
            ).fetchall()
        return Page([_entry(r) for r in rows], total, page, pages)

    def for_video(self, video_id: str, exclude: int | None = None) -> list[Entry]:
        """The other reads of the same video, newest first."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM summaries WHERE video_id = ? AND id IS NOT ?"
                " ORDER BY created_at DESC, id DESC",
                (video_id, exclude),
            ).fetchall()
        return [_entry(r) for r in rows]

    def mark_exported(self, entry_id: int, note: str) -> None:
        with self._connect() as db:
            db.execute("UPDATE summaries SET obsidian_note = ? WHERE id = ?", (note, entry_id))

    def delete(self, entry_id: int) -> bool:
        with self._connect() as db:
            return db.execute("DELETE FROM summaries WHERE id = ?", (entry_id,)).rowcount > 0


def _entry(row: sqlite3.Row) -> Entry:
    return Entry(
        id=row["id"],
        created_at=datetime.fromisoformat(row["created_at"]),
        result=ReadResult.model_validate_json(row["result"]),
        obsidian_note=row["obsidian_note"],
    )
