"""The local web page: paste a link, pick Decodo or Google, read the result and the spend.

HTML and CSS only (no JavaScript): while a read runs the job page refreshes itself with a
``<meta http-equiv="refresh">``. It listens on 127.0.0.1 only; requests whose Host is not this
server are refused (so a web page elsewhere cannot start reads through DNS rebinding) and so are
POSTs whose Origin is another site. Keys are never read here: they only live in the providers.
"""

from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import Provider
from app.jobs import JobStatus, JobStore, ReaderFactory

WEB_DIR = Path(__file__).parent
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
MAX_FORM_BYTES = 4096
REFRESH_SECONDS = 3
PROVIDER_NAMES = {Provider.DECODO: "Decodo", Provider.GOOGLE: "API de Google"}


def thousands(value: int) -> str:
    """``10000`` -> ``"10 000"`` (a no-break space, as in Spanish)."""
    return f"{value:,}".replace(",", " ")


def create_app(factory: ReaderFactory) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = Jinja2Templates(directory=WEB_DIR / "templates")
    templates.env.filters["num"] = thousands
    store = JobStore(factory)

    def page(request: Request, name: str, status: int = 200, **context: object) -> HTMLResponse:
        context.update(providers=list(Provider), names=PROVIDER_NAMES)
        response = templates.TemplateResponse(request, name, context, status_code=status)
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/", response_class=HTMLResponse)
    async def form(request: Request) -> HTMLResponse:
        return page(request, "form.html", message="", url="", chosen=Provider.DECODO)

    @app.post("/read", response_model=None)
    async def read(
        request: Request,
        url: str = Form(""),
        provider: str = Form(Provider.DECODO.value),
        no_cache: str | None = Form(None),
    ) -> RedirectResponse | HTMLResponse:
        origin = request.headers.get("origin")
        if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
            raise HTTPException(status_code=403, detail="Origen no permitido.")
        if int(request.headers.get("content-length") or 0) > MAX_FORM_BYTES:
            raise HTTPException(status_code=413, detail="Formulario demasiado grande.")
        try:
            chosen = Provider(provider)
        except ValueError:
            return page(
                request, "form.html", 400, message="Elige Decodo o la API de Google.",
                url=url, chosen=Provider.DECODO,
            )  # fmt: skip
        try:
            job = store.start(url, chosen, use_cache=no_cache is None)
        except ValueError as error:
            return page(request, "form.html", 400, message=str(error), url=url, chosen=chosen)
        return RedirectResponse(f"/job/{job.id}", status_code=303)

    @app.get("/job/{job_id}", response_class=HTMLResponse)
    async def job_page(request: Request, job_id: str) -> HTMLResponse:
        job = store.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="No encontrado.")
        if job.status is JobStatus.DONE and job.result is not None:
            return page(request, "result.html", job=job, result=job.result)
        return page(request, "job.html", job=job, refresh=REFRESH_SECONDS)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> HTMLResponse:
        return page(request, "error.html", error.status_code, detail=error.detail)

    return app
