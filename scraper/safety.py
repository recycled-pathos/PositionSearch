"""Strict link-safety validation, URL sanitization, and robots.txt caching."""

from __future__ import annotations

import logging
import re
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

logger = logging.getLogger(__name__)

USER_AGENT = "GermanArtUniJobMonitor/1.0 (+https://github.com; polite academic job indexer)"
MAX_HTML_BYTES = 5 * 1024 * 1024   # 5 MB
MAX_PDF_BYTES = 10 * 1024 * 1024   # 10 MB

ALLOWED_CONTENT_TYPES = frozenset({
    "text/html",
    "application/xhtml+xml",
    "application/xml",
    "text/xml",
    "application/rss+xml",
    "application/atom+xml",
    "application/json",
    "application/pdf",
})

BLOCKED_EXTENSIONS = frozenset({
    ".exe", ".zip", ".dmg", ".apk", ".msi", ".sh", ".bat", ".cmd",
    ".tar", ".gz", ".tgz", ".bz2", ".xz", ".rar", ".7z",
    ".docm", ".xlsm", ".pptm", ".iso", ".bin", ".dll",
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".ico",
    ".mp3", ".mp4", ".mov", ".avi", ".wav", ".webm", ".woff", ".woff2", ".ttf",
})

_DISALLOWED_SCHEMES = ("javascript:", "data:", "vbscript:", "mailto:", "tel:", "file:", "ftp:")
_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def normalize_domain(domain: str) -> str:
    return domain.strip().lower().rstrip(".")


def host_matches_allowlist(hostname: str, allowed_domains: list[str]) -> bool:
    """Return True iff hostname matches or is a subdomain of an allowlisted domain."""
    host = normalize_domain(hostname)
    if not host or host == "localhost" or _IPV4_RE.match(host) or ":" in host:
        return False
    for raw_allowed in allowed_domains:
        allowed = normalize_domain(raw_allowed)
        if not allowed:
            continue
        if host == allowed or host.endswith("." + allowed):
            return True
    return False


def is_allowed_url(url: str, allowed_domains: list[str]) -> bool:
    """Strictly verify that a URL is HTTPS, allowlisted, free of credentials, and safe to fetch."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    lower = cleaned.lower()
    if any(lower.startswith(prefix) for prefix in _DISALLOWED_SCHEMES):
        return False

    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return False

    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    if not parsed.hostname:
        return False
    if not host_matches_allowlist(parsed.hostname, allowed_domains):
        return False

    path_lower = (parsed.path or "").lower()
    for ext in BLOCKED_EXTENSIONS:
        if path_lower.endswith(ext):
            return False

    return True


def sanitize_public_url(url: str, allowed_domains: list[str] | None = None) -> str | None:
    """Canonicalize and validate a public HTTPS link before persisting or rendering."""
    if not url or not isinstance(url, str):
        return None
    cleaned = url.strip()
    if allowed_domains is not None and not is_allowed_url(cleaned, allowed_domains):
        return None
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    # Strip URL fragment for clean canonical deduplication
    return urlunsplit((
        "https",
        parsed.netloc.lower(),
        parsed.path or "/",
        parsed.query,
        "",
    ))


def resolve_and_validate_link(href: str, base_url: str, allowed_domains: list[str]) -> str | None:
    """Resolve a potentially relative link against base_url and validate against allowed_domains."""
    if not href or not isinstance(href, str):
        return None
    stripped = href.strip()
    if not stripped or stripped.startswith("#"):
        return None
    lower = stripped.lower()
    if any(lower.startswith(prefix) for prefix in _DISALLOWED_SCHEMES):
        return None

    joined = urljoin(base_url, stripped)
    # Upgrade accidental http:// links ONLY if same host? No — keep strict HTTPS verification.
    if not is_allowed_url(joined, allowed_domains):
        return None
    return sanitize_public_url(joined, allowed_domains)


def parse_content_type(header_value: str | None) -> str:
    if not header_value:
        return ""
    return header_value.split(";", 1)[0].strip().lower()


def is_allowed_content_type(header_value: str | None) -> bool:
    ct = parse_content_type(header_value)
    return ct in ALLOWED_CONTENT_TYPES


class RobotsCache:
    """Per-host robots.txt cache enforcing explicit Disallow directives over HTTPS."""

    def __init__(self, client: httpx.Client | None = None, user_agent: str = USER_AGENT) -> None:
        self._client = client
        self._user_agent = user_agent
        self._cache: dict[str, RobotFileParser | None] = {}

    def can_fetch(self, url: str) -> bool:
        try:
            parsed = urlsplit(url)
        except ValueError:
            return False
        if parsed.scheme.lower() != "https" or not parsed.hostname:
            return False

        origin = f"https://{parsed.netloc.lower()}"
        if origin not in self._cache:
            self._cache[origin] = self._load_robots(origin)

        parser = self._cache[origin]
        if parser is None:
            # Missing/unreachable robots.txt defaults to allow (standard RFC 9309 behavior)
            return True
        try:
            return bool(parser.can_fetch(self._user_agent, url))
        except Exception:
            return True

    def _load_robots(self, origin: str) -> RobotFileParser | None:
        robots_url = f"{origin}/robots.txt"
        client = self._client
        close_after = False
        if client is None:
            client = httpx.Client(
                timeout=httpx.Timeout(5.0, connect=4.0),
                headers={"User-Agent": self._user_agent},
                follow_redirects=False,
            )
            close_after = True

        try:
            resp = client.get(robots_url, timeout=5.0)
            if resp.status_code == 200 and len(resp.content) <= 512 * 1024:
                parser = RobotFileParser()
                parser.set_url(robots_url)
                parser.parse(resp.text.splitlines())
                return parser
        except Exception as exc:
            logger.debug("robots.txt unavailable for %s: %s", origin, exc)
        finally:
            if close_after:
                client.close()
        return None
