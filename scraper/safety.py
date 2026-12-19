"""Strict link-safety validation, URL sanitization, and robots.txt caching."""

from __future__ import annotations

import ipaddress
import logging
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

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
_HTML_TAG_RE = re.compile(r"<[^>]*>")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WS_RE = re.compile(r"\s+")

URL_SHORTENER_DOMAINS = frozenset({
    "bit.ly", "bitly.com", "tinyurl.com", "t.co", "goo.gl", "ow.ly",
    "rb.gy", "is.gd", "buff.ly", "shorturl.at", "cutt.ly", "rebrand.ly",
    "lnkd.in", "youtu.be",
})

_RESERVED_HOST_SUFFIXES = (".local", ".internal", ".localhost", ".arpa", ".home", ".lan", ".corp")
_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = frozenset({"fbclid", "gclid", "dclid", "msclkid", "mc_cid", "mc_eid", "ref_src"})


def sanitize_text_field(text: Any, max_len: int = 220) -> str:
    """Strip HTML tags, angle brackets, and control characters from untrusted text (stdlib-only)."""
    if not isinstance(text, str):
        return ""
    cleaned = _HTML_TAG_RE.sub("", text)
    cleaned = cleaned.replace("<", "").replace(">", "")
    cleaned = _CONTROL_RE.sub(" ", cleaned)
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned[:max_len]


def _is_ip_literal(host: str) -> bool:
    stripped = host.strip("[]")
    if not stripped:
        return True
    try:
        ipaddress.ip_address(stripped)
        return True
    except ValueError:
        return bool(_IPV4_RE.match(stripped))


def is_safe_proactive_url(url: str) -> bool:
    """Validate an externally discovered URL without a fixed university allowlist.

    Enforces HTTPS, default port, public non-IP hostname, no credentials,
    no blocked binary/media extensions, and no URL shorteners.
    """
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
    try:
        port = parsed.port
    except ValueError:
        return False
    if port is not None and port != 443:
        return False
    host = normalize_domain(parsed.hostname or "")
    if not host or "." not in host or host == "localhost" or ":" in host:
        return False
    if _is_ip_literal(host):
        return False
    if any(host.endswith(suffix) for suffix in _RESERVED_HOST_SUFFIXES):
        return False
    if host in URL_SHORTENER_DOMAINS or any(host.endswith("." + d) for d in URL_SHORTENER_DOMAINS):
        return False
    path_lower = (parsed.path or "").lower()
    for ext in BLOCKED_EXTENSIONS:
        if path_lower.endswith(ext):
            return False
    return True


def sanitize_proactive_url(url: str) -> str | None:
    """Validate and canonicalize a proactive-discovery HTTPS URL, stripping fragments and tracking params."""
    if not is_safe_proactive_url(url):
        return None
    try:
        parsed = urlsplit(url.strip())
    except ValueError:
        return None
    kept_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS
        and not any(k.lower().startswith(p) for p in _TRACKING_PARAM_PREFIXES)
    ]
    clean_query = urlencode(kept_qs, doseq=True)
    host = normalize_domain(parsed.hostname or "")
    return urlunsplit((
        "https",
        host,
        parsed.path or "/",
        clean_query,
        "",
    ))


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

    def __init__(self, client: Any | None = None, user_agent: str = USER_AGENT) -> None:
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
            import httpx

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
