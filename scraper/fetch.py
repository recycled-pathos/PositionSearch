"""Rate-limited, allowlist-enforcing HTTP client with redirect hop verification."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit, urlunsplit

import httpx

from scraper.safety import (
    MAX_HTML_BYTES,
    MAX_PDF_BYTES,
    USER_AGENT,
    RobotsCache,
    host_matches_allowlist,
    is_allowed_content_type,
    is_allowed_url,
    parse_content_type,
)

logger = logging.getLogger(__name__)

ATS_RETRY_DELAY_SECONDS = 3.0
_TRANSIENT_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def send_with_retry(send: Callable[[], httpx.Response]) -> httpx.Response:
    """Call `send`, repeating it once after a transient failure (the second httpx error propagates)."""
    try:
        resp = send()
        if resp.status_code not in _TRANSIENT_STATUS_CODES:
            return resp
    except httpx.TransportError as exc:
        logger.debug("Retrying after transport error: %s", exc)
    time.sleep(ATS_RETRY_DELAY_SECONDS)
    return send()


@dataclass
class FetchResult:
    url: str
    status_code: int
    content_type: str
    content: bytes
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status_code < 300

    @property
    def text(self) -> str:
        for enc in ("utf-8", "latin-1"):
            try:
                return self.content.decode(enc)
            except UnicodeDecodeError:
                continue
        return self.content.decode("utf-8", errors="replace")


class SafeFetcher:
    """Fetches URLs strictly inside allowed_domains with redirect validation and size caps."""

    def __init__(
        self,
        min_interval: float = 1.2,
        max_redirects: int = 4,
        respect_robots: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.min_interval = min_interval
        self.max_redirects = max_redirects
        self.respect_robots = respect_robots
        self._last_fetch: dict[str, float] = {}
        self._client = httpx.Client(
            timeout=httpx.Timeout(25.0, connect=10.0),
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/pdf;q=0.8,*/*;q=0.5",
                "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
            },
            follow_redirects=False,
            transport=transport,
        )
        self._robots = RobotsCache(client=self._client, user_agent=USER_AGENT)

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> SafeFetcher:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def _throttle(self, hostname: str) -> None:
        if self.min_interval <= 0:
            return
        now = time.monotonic()
        last = self._last_fetch.get(hostname)
        if last is not None:
            wait = self.min_interval - (now - last)
            if wait > 0:
                time.sleep(wait)
        self._last_fetch[hostname] = time.monotonic()

    def get(self, url: str, allowed_domains: list[str], retries: int = 1) -> FetchResult:
        last_result: FetchResult | None = None
        for attempt in range(retries + 1):
            result = self._get_once(url, allowed_domains)
            last_result = result
            is_transient = (
                result.status_code in (502, 503, 504)
                or (
                    result.status_code == 0
                    and result.error is not None
                    and result.error.startswith("HTTP error:")
                    and "Blocked" not in result.error
                )
            )
            if result.ok or not is_transient or attempt >= retries:
                return result
            time.sleep(2.0 if self.min_interval > 0 else 0.0)
        return last_result  # type: ignore[return-value]

    def _get_once(self, url: str, allowed_domains: list[str]) -> FetchResult:
        current_url = url.strip()
        for hop in range(self.max_redirects + 1):
            if not is_allowed_url(current_url, allowed_domains):
                return FetchResult(
                    url=current_url,
                    status_code=0,
                    content_type="",
                    content=b"",
                    error=f"Blocked non-allowlisted URL: {current_url}",
                )

            if self.respect_robots and not self._robots.can_fetch(current_url):
                return FetchResult(
                    url=current_url,
                    status_code=0,
                    content_type="",
                    content=b"",
                    error=f"Disallowed by robots.txt: {current_url}",
                )

            host = (urlsplit(current_url).hostname or "").lower()
            self._throttle(host)

            try:
                with self._client.stream("GET", current_url) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        location = resp.headers.get("location")
                        if not location:
                            return FetchResult(
                                url=current_url,
                                status_code=resp.status_code,
                                content_type="",
                                content=b"",
                                error="Redirect missing Location header",
                            )
                        next_url = urljoin(current_url, location.strip())
                        # Upgrade accidental http:// redirects on allowlisted university hosts to https://
                        parsed_next = urlsplit(next_url)
                        if parsed_next.scheme.lower() == "http" and host_matches_allowlist(
                            parsed_next.hostname or "", allowed_domains
                        ):
                            next_url = urlunsplit((
                                "https",
                                parsed_next.netloc,
                                parsed_next.path,
                                parsed_next.query,
                                parsed_next.fragment,
                            ))
                        if not is_allowed_url(next_url, allowed_domains):
                            return FetchResult(
                                url=current_url,
                                status_code=resp.status_code,
                                content_type="",
                                content=b"",
                                error=f"Blocked redirect outside allowlist: {next_url}",
                            )
                        current_url = next_url
                        continue

                    ct_raw = resp.headers.get("content-type", "")
                    ct = parse_content_type(ct_raw)
                    if resp.status_code >= 400:
                        return FetchResult(
                            url=current_url,
                            status_code=resp.status_code,
                            content_type=ct,
                            content=b"",
                            error=f"HTTP {resp.status_code}",
                        )

                    if ct and not is_allowed_content_type(ct_raw):
                        return FetchResult(
                            url=current_url,
                            status_code=resp.status_code,
                            content_type=ct,
                            content=b"",
                            error=f"Blocked Content-Type: {ct}",
                        )

                    max_bytes = MAX_PDF_BYTES if ct == "application/pdf" else MAX_HTML_BYTES
                    cl_header = resp.headers.get("content-length")
                    if cl_header and cl_header.isdigit() and int(cl_header) > max_bytes:
                        return FetchResult(
                            url=current_url,
                            status_code=resp.status_code,
                            content_type=ct,
                            content=b"",
                            error=f"Response exceeds size limit ({cl_header} > {max_bytes})",
                        )

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in resp.iter_bytes(chunk_size=16384):
                        total += len(chunk)
                        if total > max_bytes:
                            return FetchResult(
                                url=current_url,
                                status_code=resp.status_code,
                                content_type=ct,
                                content=b"",
                                error=f"Streamed response exceeded {max_bytes} bytes",
                            )
                        chunks.append(chunk)

                    return FetchResult(
                        url=current_url,
                        status_code=resp.status_code,
                        content_type=ct or "text/html",
                        content=b"".join(chunks),
                    )
            except httpx.HTTPError as exc:
                return FetchResult(
                    url=current_url,
                    status_code=0,
                    content_type="",
                    content=b"",
                    error=f"HTTP error: {exc}",
                )

        return FetchResult(
            url=current_url,
            status_code=0,
            content_type="",
            content=b"",
            error="Too many redirects",
        )
