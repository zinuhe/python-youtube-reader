"""A kept read as a Markdown note for Obsidian: front matter, the summary and links to minutes.

A note is only ever created, never overwritten: once exported it belongs to the vault and may be
edited there. The file name comes from the video's title, cleaned of the characters that file
systems or Obsidian links do not accept, and stays inside the chosen folder.
"""

import json
import re
from pathlib import Path

from app.history import Entry
from app.models import Basis, Language, ReadResult
from app.providers.decodo import format_seconds

_UNSAFE = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+')
MAX_NAME = 90
PROVIDER_NAMES = {"decodo": "Decodo", "google": "Google API"}
LANGUAGE_NAMES = {
    Language.ENGLISH: "English",
    Language.CHINESE: "Chinese",
    Language.HINDI: "Hindi",
    Language.SPANISH: "Spanish",
    Language.FRENCH: "French",
    Language.ARABIC: "Arabic",
}


class ExportError(Exception):
    """The note could not be written (no folder set, folder missing, too many duplicates)."""


def note_name(entry: Entry) -> str:
    """``"<title> - detailed 2026-12-10"`` (without ``.md``), safe as a file name."""
    result = entry.result
    title = " ".join(_UNSAFE.sub(" ", result.content.info.title).split()).strip(". ")
    title = title[:MAX_NAME].rstrip(". ") or result.content.info.id
    return f"{title} - {result.detail.value} {entry.created_at.astimezone():%Y-%m-%d}"


def _quoted(value: str) -> str:
    # A JSON string is a valid double-quoted YAML scalar.
    return json.dumps(value, ensure_ascii=False)


def _bullets(items: list[str]) -> list[str]:
    return [f"- {' '.join(item.split())}" for item in items]


def to_markdown(entry: Entry) -> str:
    result: ReadResult = entry.result
    info = result.content.info
    lines = [
        "---",
        f'date: "{entry.created_at.astimezone():%Y-%m-%d}"',
        "tags:",
        "  - youtube",
        "  - summary",
        f"video: {_quoted(info.url)}",
        f"channel: {_quoted(info.channel)}",
    ]
    if info.duration:
        lines.append(f"duration: {_quoted(info.duration)}")
    if info.published:
        lines.append(f"published: {_quoted(info.published)}")
    lines += [
        f"provider: {PROVIDER_NAMES.get(result.content.provider.value, '?')}",
        f"detail: {result.detail.value}",
        f"language: {LANGUAGE_NAMES[result.language]}",
        "---",
        f"# {' '.join(info.title.split())}",
        "",
        f"[Watch on YouTube]({info.url}) · {info.channel}",
        "",
    ]
    if result.content.basis is Basis.TRANSCRIPT:
        lines.append("> Summary based on the video's transcript.")
    else:
        lines.append("> Summary based only on the description and the comments.")
    lines.append("")
    if result.detailed:
        d = result.detailed
        lines += ["## Summary", "", d.summary, ""]
        if d.verdict:
            lines += ["## Verdict", "", d.verdict, ""]
        chapters = d.sections[0].start is not None
        lines += ["## By chapter" if chapters else "## By topic", ""]
        for section in d.sections:
            if section.start is not None:
                minute = f"[{format_seconds(section.start)}]({info.url}&t={section.start}s) "
            else:
                minute = ""
            lines += [f"### {minute}{' '.join(section.title.split())}", "", section.body, ""]
        if d.facts:
            lines += ["## Facts", "", *_bullets(d.facts), ""]
        if d.pros:
            lines += ["## Pros", "", *_bullets(d.pros), ""]
        if d.cons:
            lines += ["## Cons", "", *_bullets(d.cons), ""]
        topics = d.topics
    elif result.summary:
        s = result.summary
        lines += ["## Summary", "", s.summary, "", "## Key points", "", *_bullets(s.key_points)]
        lines.append("")
        topics = s.topics
    else:
        lines += [f"> {result.summary_error or 'No summary.'}", ""]
        topics = []
    if topics:
        lines += ["## Topics", "", " · ".join(" ".join(t.split()) for t in topics), ""]
    return "\n".join(lines)


def export_note(entry: Entry, folder: Path | None) -> str:
    """Create the note in ``folder``; returns its file name. Never overwrites a file."""
    if folder is None:
        raise ExportError("No Obsidian folder: set YOUTUBE_READER_OBSIDIAN_DIR.")
    folder = folder.expanduser()
    if not folder.is_dir():
        raise ExportError(f"The Obsidian folder does not exist: {folder}")
    text = to_markdown(entry)
    base = note_name(entry)
    for n in range(1, 100):
        name = f"{base}.md" if n == 1 else f"{base} ({n}).md"
        path = folder / name
        if path.resolve().parent != folder.resolve():
            raise ExportError("Invalid note name.")
        try:
            with path.open("x", encoding="utf-8") as note:
                note.write(text)
        except FileExistsError:
            continue
        return name
    raise ExportError("There are already too many notes with that name.")
