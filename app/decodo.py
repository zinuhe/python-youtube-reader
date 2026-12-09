"""Decodo Web Data API client: ``POST /v1/scrape`` with a template body, counted in a ledger.

The API key is only read from settings (``YOUTUBE_READER_DECODO_KEY`` or ``.env``) and is never
logged or put in an error message. Decodo bills a request when it returns data; a failed task
(``status_code`` not 200 in the answer) is not billed, so only answered requests count against
the monthly cap. The local count is an estimate: the Decodo dashboard is the authority.
"""

import httpx
from pydantic import SecretStr

from app.errors import SourceError
from app.http import describe_http_error
from app.usage import UsageLedger

DECODO_URL = "https://data.decodo.com/v1"
# Decodo can take a while to answer; the default 5 s of httpx is far too short.
REQUEST_TIMEOUT = 120.0
SOURCE = "decodo"


class DecodoClient:
    def __init__(
        self,
        client: httpx.AsyncClient,
        key: SecretStr | None,
        ledger: UsageLedger,
        base_url: str = DECODO_URL,
    ) -> None:
        self._client = client
        self._key = key
        self._ledger = ledger
        self._base_url = base_url

    async def scrape(self, body: dict[str, object]) -> object:
        """The ``content`` Decodo returns for a ``/scrape`` request body.

        Raises ``SourceError`` when there is no key, the monthly cap is reached, the request
        fails or Decodo could not do the task. A billed answer counts against the cap.
        """
        what = f"{body.get('target')} {body.get('query')}"
        if self._key is None:
            raise SourceError(SOURCE, "no key: set YOUTUBE_READER_DECODO_KEY (see .env.example)")
        status = self._ledger.status()
        if status.billed + 1 > status.cap:
            raise SourceError(
                SOURCE, f"monthly cap of {status.cap} requests reached ({status.period})"
            )
        headers = {"Authorization": f"Bearer {self._key.get_secret_value()}"}
        try:
            response = await self._client.post(
                f"{self._base_url}/scrape", json=body, headers=headers, timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()
            data = response.json()
        except httpx.HTTPStatusError as error:
            raise SourceError(SOURCE, describe_http_error(error)) from error
        except (httpx.HTTPError, ValueError) as error:
            raise SourceError(SOURCE, f"could not scrape {what}: {type(error).__name__}") from error
        content = _content(data)
        if content is None:
            self._ledger.record(billed=False)
            code = data.get("status_code") if isinstance(data, dict) else None
            raise SourceError(SOURCE, f"could not scrape {what} (task failed, code {code})")
        self._ledger.record()
        return content


def _content(data: object) -> object | None:
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    return results[0].get("content")
