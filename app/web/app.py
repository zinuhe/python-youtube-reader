"""The local web page: paste a link, pick Decodo or Google, read the result and the spend.

HTML and CSS only (no JavaScript): while a read runs the job page refreshes itself with a
``<meta http-equiv="refresh">``. It listens on 127.0.0.1 only; requests whose Host is not this
server are refused (so a web page elsewhere cannot start reads through DNS rebinding) and so are
POSTs whose Origin is another site. Keys are never read here: they only live in the providers.

Every read is kept in the history (``/history``): it can be searched, opened, summarized again
at another level without spending, deleted, and exported as a Markdown note for Obsidian.
"""

import asyncio
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, urlencode, urlsplit

from fastapi import FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import Provider
from app.export import ExportError, export_note, note_name, to_markdown
from app.history import Entry, HistoryStore
from app.jobs import JobStatus, JobStore, ReaderFactory
from app.models import Detail, Language
from app.providers.decodo import format_seconds

WEB_DIR = Path(__file__).parent
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
MAX_FORM_BYTES = 4096
REFRESH_SECONDS = 3
PROVIDER_NAMES = {Provider.DECODO: "Decodo", Provider.GOOGLE: "Google API"}
LEVEL_NAMES = {Detail.BRIEF: "Brief", Detail.DETAILED: "Detailed"}
# In the order of the dropdown: most speakers first. The native name helps who reads only it.
LANGUAGE_NAMES = {
    Language.ENGLISH: "English",
    Language.CHINESE: "Chinese (中文)",
    Language.HINDI: "Hindi (हिन्दी)",
    Language.SPANISH: "Spanish (Español)",
    Language.FRENCH: "French (Français)",
    Language.ARABIC: "Arabic (العربية)",
}
DEFAULT_LANGUAGE = Language.SPANISH
# Named here rather than read from ``Spend.unit``: reads kept from before the interface was in
# English stored it in Spanish.
UNIT_NAMES = {Provider.DECODO: "requests", Provider.GOOGLE: "quota units"}


def thousands(value: int) -> str:
    """``10000`` -> ``"10,000"``."""
    return f"{value:,}"


def local_time(value: datetime) -> str:
    """A stored UTC time as this computer's local time: ``"2026-12-10 14:05"``."""
    return f"{value.astimezone():%Y-%m-%d %H:%M}"


def check_post(request: Request) -> None:
    """Refuse a POST sent by another site (CSRF) or one far larger than any form here."""
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="Origin not allowed.")
    if int(request.headers.get("content-length") or 0) > MAX_FORM_BYTES:
        raise HTTPException(status_code=413, detail="Form too large.")


def create_app(
    factory: ReaderFactory, history: HistoryStore, obsidian_dir: Path | None = None
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=WEB_DIR / "templates")
    templates.env.filters["num"] = thousands
    templates.env.filters["clock"] = format_seconds
    templates.env.filters["when"] = local_time
    store = JobStore(factory, history)

    async def entry_or_404(entry_id: int) -> Entry:
        entry = await asyncio.to_thread(history.get, entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail="That summary is not in the history.")
        return entry

    def page(request: Request, name: str, status: int = 200, **context: object) -> HTMLResponse:
        context.update(
            providers=list(Provider),
            names=PROVIDER_NAMES,
            details=list(Detail),
            levels=LEVEL_NAMES,
            units=UNIT_NAMES,
            languages=LANGUAGE_NAMES,
        )
        response = templates.TemplateResponse(request, name, context, status_code=status)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def form(request: Request) -> HTMLResponse:
        return page(
            request, "form.html", message="", url="", chosen=Provider.DECODO,
            detail=Detail.BRIEF, language=DEFAULT_LANGUAGE,
        )  # fmt: skip

    @app.post("/read", response_model=None)
    async def read(
        request: Request,
        url: str = Form(""),
        provider: str = Form(Provider.DECODO.value),
        no_cache: str | None = Form(None),
        detail: str = Form(Detail.BRIEF.value),
        language: str = Form(DEFAULT_LANGUAGE.value),
    ) -> RedirectResponse | HTMLResponse:
        check_post(request)
        try:
            chosen = Provider(provider)
        except ValueError:
            return page(
                request, "form.html", 400, message="Choose Decodo or the Google API.",
                url=url, chosen=Provider.DECODO, detail=Detail.BRIEF, language=DEFAULT_LANGUAGE,
            )  # fmt: skip
        try:
            level = Detail(detail)
        except ValueError:
            return page(
                request, "form.html", 400, message="Choose a brief or a detailed summary.",
                url=url, chosen=chosen, detail=Detail.BRIEF, language=DEFAULT_LANGUAGE,
            )  # fmt: skip
        try:
            tongue = Language(language)
        except ValueError:
            return page(
                request, "form.html", 400, message="Choose one of the languages in the list.",
                url=url, chosen=chosen, detail=level, language=DEFAULT_LANGUAGE,
            )  # fmt: skip
        try:
            job = store.start(
                url, chosen, use_cache=no_cache is None, detail=level, language=tongue
            )
        except ValueError as error:
            return page(
                request, "form.html", 400, message=str(error), url=url, chosen=chosen,
                detail=level, language=tongue,
            )  # fmt: skip
        return RedirectResponse(f"/job/{job.id}", status_code=303)

    @app.get("/job/{job_id}", response_class=HTMLResponse)
    async def job_page(request: Request, job_id: str) -> HTMLResponse:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Not found.")
        if job.status is JobStatus.DONE and job.result is not None:
            return page(request, "result.html", job=job, result=job.result)
        return page(request, "job.html", job=job, refresh=REFRESH_SECONDS)

    @app.post("/job/{job_id}/stop", response_model=None)
    async def stop_job(request: Request, job_id: str) -> RedirectResponse:
        check_post(request)
        job = store.cancel(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Not found.")
        return RedirectResponse(f"/job/{job.id}", status_code=303)

    @app.get("/history", response_class=HTMLResponse)
    async def history_page(
        request: Request,
        q: str = Query("", max_length=200),
        provider: str = "",
        detail: str = "",
        page_number: int = Query(1, alias="page", ge=1, le=100_000),
    ) -> HTMLResponse:
        chosen = Provider(provider) if provider in set(Provider) else None
        level = Detail(detail) if detail in set(Detail) else None
        found = await asyncio.to_thread(history.search, q, chosen, level, page_number)

        def link(number: int) -> str:
            query = {"q": q, "provider": provider, "detail": detail, "page": number}
            return "/history?" + urlencode({k: v for k, v in query.items() if v})

        return page(
            request, "history.html", found=found, q=q, provider=chosen, detail=level,
            previous=link(found.page - 1) if found.page > 1 else None,
            following=link(found.page + 1) if found.page < found.pages else None,
        )  # fmt: skip

    @app.get("/history/{entry_id}", response_class=HTMLResponse)
    async def entry_page(request: Request, entry_id: int, exported: str = "") -> HTMLResponse:
        entry = await entry_or_404(entry_id)
        others = await asyncio.to_thread(history.for_video, entry.result.content.info.id, entry.id)
        return page(
            request, "entry.html", entry=entry, result=entry.result, others=others,
            obsidian=obsidian_dir is not None, exported=bool(exported),
        )  # fmt: skip

    @app.post("/history/{entry_id}/summarize", response_model=None)
    async def summarize_again(
        request: Request,
        entry_id: int,
        detail: str = Form(Detail.DETAILED.value),
        language: str | None = Form(None),
    ) -> RedirectResponse:
        check_post(request)
        try:
            level = Detail(detail)
        except ValueError:
            raise HTTPException(status_code=400, detail="Choose brief or detailed.") from None
        entry = await entry_or_404(entry_id)
        try:
            tongue = entry.result.language if language is None else Language(language)
        except ValueError:
            raise HTTPException(status_code=400, detail="Choose a language in the list.") from None
        job = store.start_again(entry.result.content, level, tongue)
        return RedirectResponse(f"/job/{job.id}", status_code=303)

    @app.get("/history/{entry_id}/note.md")
    async def download_note(entry_id: int) -> Response:
        entry = await entry_or_404(entry_id)
        name = quote(f"{note_name(entry)}.md")
        return Response(
            to_markdown(entry),
            media_type="text/markdown; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{name}",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/history/{entry_id}/obsidian", response_model=None)
    async def export_to_obsidian(request: Request, entry_id: int) -> RedirectResponse:
        check_post(request)
        entry = await entry_or_404(entry_id)
        if entry.obsidian_note is None:
            try:
                name = await asyncio.to_thread(export_note, entry, obsidian_dir)
            except (ExportError, OSError) as error:
                raise HTTPException(status_code=400, detail=str(error)) from error
            await asyncio.to_thread(history.mark_exported, entry.id, name)
        return RedirectResponse(f"/history/{entry.id}?exported=1", status_code=303)

    @app.get("/history/{entry_id}/delete", response_class=HTMLResponse)
    async def confirm_delete(request: Request, entry_id: int) -> HTMLResponse:
        entry = await entry_or_404(entry_id)
        return page(request, "delete.html", entry=entry)

    @app.post("/history/{entry_id}/delete", response_model=None)
    async def delete_entry(request: Request, entry_id: int) -> RedirectResponse:
        check_post(request)
        if not await asyncio.to_thread(history.delete, entry_id):
            raise HTTPException(status_code=404, detail="That summary is not in the history.")
        return RedirectResponse("/history", status_code=303)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> HTMLResponse:
        return page(request, "error.html", error.status_code, detail=error.detail)

    return app
