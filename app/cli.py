from contextlib import AbstractAsyncContextManager
from typing import Annotated

import typer
import uvicorn

from app.config import Provider, get_settings
from app.factory import make_ledger, open_reader
from app.history import HistoryStore
from app.reader import VideoReader
from app.web.app import create_app

app = typer.Typer(help="Read a YouTube video and summarize it in Spanish with a local model.")
HOST = "127.0.0.1"


@app.command("web")
def web_command(
    port: Annotated[int, typer.Option(help=f"Port on {HOST}.")] = 8766,
) -> None:
    """Start the local web page (http://127.0.0.1:PORT)."""
    settings = get_settings()

    def factory(provider: Provider) -> AbstractAsyncContextManager[VideoReader]:
        return open_reader(settings, provider)

    history = HistoryStore(settings.history_path)
    app_ = create_app(factory, history, settings.obsidian_dir)
    uvicorn.run(app_, host=HOST, port=port, log_level="warning")


@app.command("usage")
def usage_command() -> None:
    """What each provider has used in the current period (a local count)."""
    settings = get_settings()
    for provider in Provider:
        status = make_ledger(settings, provider).status()
        unit = "peticiones" if provider is Provider.DECODO else "unidades"
        typer.echo(
            f"{provider.value}: {status.billed} de {status.cap} {unit} ({status.period}); "
            f"{status.failed} fallidas sin cobro; quedan {status.remaining}"
        )


if __name__ == "__main__":
    app()
