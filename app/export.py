"""A kept read as a Markdown note for Obsidian: front matter, the summary and links to minutes.

A note is only ever created, never overwritten: once exported it belongs to the vault and may be
edited there. The file name comes from the video's title, cleaned of the characters that file
systems or Obsidian links do not accept, and stays inside the chosen folder.
"""

import json
import re
from pathlib import Path

from app.history import Entry
from app.models import Basis, ReadResult
from app.providers.decodo import format_seconds

_UNSAFE = re.compile(r'[\\/:*?"<>|#^\[\]\x00-\x1f]+')
MAX_NAME = 90
PROVIDER_NAMES = {"decodo": "Decodo", "google": "API de Google"}


class ExportError(Exception):
    """The note could not be written (no folder set, folder missing, too many duplicates)."""


def note_name(entry: Entry) -> str:
    """``"<title> - detallado 2026-12-10"`` (without ``.md``), safe as a file name."""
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
        "  - resumen",
        f"video: {_quoted(info.url)}",
        f"canal: {_quoted(info.channel)}",
    ]
    if info.duration:
        lines.append(f"duracion: {_quoted(info.duration)}")
    if info.published:
        lines.append(f"publicado: {_quoted(info.published)}")
    lines += [
        f"proveedor: {PROVIDER_NAMES.get(result.content.provider.value, '?')}",
        f"detalle: {result.detail.value}",
        "---",
        f"# {' '.join(info.title.split())}",
        "",
        f"[Ver en YouTube]({info.url}) · {info.channel}",
        "",
    ]
    if result.content.basis is Basis.TRANSCRIPT:
        lines.append("> Resumen basado en la transcripción del video.")
    else:
        lines.append("> Resumen basado solo en la descripción y los comentarios.")
    lines.append("")
    if result.detailed:
        d = result.detailed
        lines += ["## Resumen", "", d.summary, ""]
        if d.verdict:
            lines += ["## Conclusión", "", d.verdict, ""]
        chapters = d.sections[0].start is not None
        lines += ["## Por capítulo" if chapters else "## Por tema", ""]
        for section in d.sections:
            if section.start is not None:
                minute = f"[{format_seconds(section.start)}]({info.url}&t={section.start}s) "
            else:
                minute = ""
            lines += [f"### {minute}{' '.join(section.title.split())}", "", section.body, ""]
        if d.facts:
            lines += ["## Datos concretos", "", *_bullets(d.facts), ""]
        if d.pros:
            lines += ["## A favor", "", *_bullets(d.pros), ""]
        if d.cons:
            lines += ["## En contra", "", *_bullets(d.cons), ""]
        topics = d.topics
    elif result.summary:
        s = result.summary
        lines += ["## Resumen", "", s.summary, "", "## Puntos clave", "", *_bullets(s.key_points)]
        lines.append("")
        topics = s.topics
    else:
        lines += [f"> {result.summary_error or 'Sin resumen.'}", ""]
        topics = []
    if topics:
        lines += ["## Temas", "", " · ".join(" ".join(t.split()) for t in topics), ""]
    return "\n".join(lines)


def export_note(entry: Entry, folder: Path | None) -> str:
    """Create the note in ``folder``; returns its file name. Never overwrites a file."""
    if folder is None:
        raise ExportError("No hay carpeta de Obsidian: define YOUTUBE_READER_OBSIDIAN_DIR.")
    folder = folder.expanduser()
    if not folder.is_dir():
        raise ExportError(f"La carpeta de Obsidian no existe: {folder}")
    text = to_markdown(entry)
    base = note_name(entry)
    for n in range(1, 100):
        name = f"{base}.md" if n == 1 else f"{base} ({n}).md"
        path = folder / name
        if path.resolve().parent != folder.resolve():
            raise ExportError("Nombre de nota no válido.")
        try:
            with path.open("x", encoding="utf-8") as note:
                note.write(text)
        except FileExistsError:
            continue
        return name
    raise ExportError("Ya hay demasiadas notas con ese nombre.")
