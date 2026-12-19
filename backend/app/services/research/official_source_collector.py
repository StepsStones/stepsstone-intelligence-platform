"""Phase 9B Offline-Safe, SSRF-Hardened Official-Source Collector (httpx + stdlib html.parser)."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import re
import socket
import time
import zlib
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urljoin, urlparse, urlunparse

import httpcore
import httpx
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Explicit curated authoritative host allowlist (exact host matching only; zero wildcards)
DEFAULT_ALLOWED_OFFICIAL_HOSTS: frozenset[str] = frozenset(
    {
        "pib.gov.in",
        "www.pib.gov.in",
        "chennaimetrorail.org",
        "www.chennaimetrorail.org",
        "nhai.gov.in",
        "www.nhai.gov.in",
        "morth.nic.in",
        "www.morth.nic.in",
        "tnhighways.tn.gov.in",
        "www.tnhighways.tn.gov.in",
        "cmdachennai.gov.in",
        "www.cmdachennai.gov.in",
        "chennaicorporation.gov.in",
        "www.chennaicorporation.gov.in",
        "aai.aero",
        "www.aai.aero",
        "sr.indianrailways.gov.in",
        "indianrailways.gov.in",
        "www.indianrailways.gov.in",
        "chennaiport.gov.in",
        "www.chennaiport.gov.in",
        "sagarmala.gov.in",
        "www.sagarmala.gov.in",
        "sipcot.tn.gov.in",
        "www.sipcot.tn.gov.in",
        "elcot.in",
        "www.elcot.in",
        "tidco.com",
        "www.tidco.com",
        "cmwssb.tn.gov.in",
        "www.cmwssb.tn.gov.in",
        "twadboard.tn.gov.in",
        "www.twadboard.tn.gov.in",
        "tn.gov.in",
        "www.tn.gov.in",
        "mohua.gov.in",
        "www.mohua.gov.in",
        "sansad.in",
        "mospi.gov.in",
        "smartcities.gov.in",
        "etenders.gov.in",
        "eprocure.gov.in",
        "gem.gov.in",
        "tenders.gov.in",
        "tntenders.gov.in",
        "etenders.tn.nic.in",
    }
)

DEFAULT_ALLOWED_MIME_TYPES: frozenset[str] = frozenset(
    {
        "text/html",
        "application/xhtml+xml",
        "text/plain",
        "application/xml",
        "text/xml",
        "application/rss+xml",
        "application/atom+xml",
    }
)

CAPTCHA_AND_WAF_MARKERS: tuple[str, ...] = (
    "cf-turnstile",
    "g-recaptcha",
    "h-captcha",
    "verify you are human",
    "attention required! | cloudflare",
    "please verify that you are human",
    "enter captcha",
    "captcha verification",
)

JS_SHELL_MARKERS: tuple[str, ...] = (
    "enable javascript",
    "you need to enable javascript to run this app",
    "please enable javascript",
    "javascript is required",
)

_IGNORED_HTML_TAGS: frozenset[str] = frozenset(
    {"script", "style", "noscript", "template", "svg", "nav", "footer", "aside"}
)
_BLOCK_HTML_TAGS: frozenset[str] = frozenset(
    {"p", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "td", "th", "article", "section", "br"}
)
_DATE_META_NAMES: frozenset[str] = frozenset(
    {"article:published_time", "pubdate", "publishdate", "publish_date", "date", "dc.date", "dc.date.issued"}
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})(?:T|\b)")


class CollectorSecurityError(ValueError):
    """Raised when URL validation, host allowlisting, DNS, or SSRF protection fails closed."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


class CollectedOfficialSource(BaseModel):
    """Structured record returned per processed URL (collected, skipped, or failed)."""

    source_url: str
    source_title: Optional[str] = None
    publication_date: Optional[str] = None
    content_type: Optional[str] = None
    extracted_text: Optional[str] = None
    sha256: Optional[str] = None
    downloaded_bytes: int = 0
    extracted_characters: int = 0
    collection_status: str  # collected | skipped | failed
    failure_reason: Optional[str] = None


class OfficialCollectionResult(BaseModel):
    """Bounded external collection output preserving counts, skipped reasons, and limitations."""

    sources: list[CollectedOfficialSource] = Field(default_factory=list)
    skipped_sources: list[CollectedOfficialSource] = Field(default_factory=list)
    discovered_urls_count: int = 0
    fetched_pages_count: int = 0
    total_downloaded_bytes: int = 0
    total_extracted_characters: int = 0
    limitations: list[str] = Field(default_factory=list)


@dataclass
class CollectorConfig:
    """Deterministic limits and security parameters for OfficialSourceCollector."""

    allowed_hosts: frozenset[str] = DEFAULT_ALLOWED_OFFICIAL_HOSTS
    allowed_mime_types: frozenset[str] = DEFAULT_ALLOWED_MIME_TYPES
    max_discovered_urls: int = 60
    max_fetched_pages: int = 24
    max_redirects: int = 2
    request_timeout_seconds: float = 10.0
    connect_timeout_seconds: float = 5.0
    max_bytes_per_page: int = 512 * 1024
    max_decompressed_bytes_per_page: int = 512 * 1024
    max_total_bytes: int = 8 * 1024 * 1024
    max_extracted_chars_per_page: int = 2_500
    max_total_extracted_chars: int = 30_000
    min_meaningful_chars: int = 35
    follow_discovered_links: bool = False
    dns_resolver: Optional[Callable[[str, int], list[str]]] = None
    transport: Optional[httpx.BaseTransport] = None
    clock: Callable[[], float] = field(default=time.monotonic)


def _unwrap_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Parse IP address cleanly, stripping IPv6 zone IDs and unwrapping IPv4-mapped IPv6."""
    clean = raw_ip.strip().split("%", 1)[0]
    parsed = ipaddress.ip_address(clean)
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped is not None:
        return parsed.ipv4_mapped
    return parsed


def is_public_routable_ip(raw_ip: str) -> bool:
    """Return True strictly for globally routable public IPs; reject private, loopback, metadata, reserved."""
    try:
        ip_obj = _unwrap_ip(raw_ip)
    except ValueError:
        return False

    if (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    ):
        return False
    if not ip_obj.is_global:
        return False

    # Explicit cloud metadata & CGNAT defense-in-depth checks
    if isinstance(ip_obj, ipaddress.IPv4Address):
        if ip_obj == ipaddress.IPv4Address("169.254.169.254"):
            return False
        if ip_obj in ipaddress.IPv4Network("100.64.0.0/10"):
            return False
    return True


def canonicalize_url(raw_url: str) -> str:
    """Normalize scheme/host casing and strip fragments without dropping query parameters."""
    parsed = urlparse((raw_url or "").strip())
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc
    if parsed.hostname:
        host_clean = parsed.hostname.lower().rstrip(".")
        port_part = f":{parsed.port}" if parsed.port else ""
        netloc = f"{host_clean}{port_part}"
    path = parsed.path or "/"
    return urlunparse((scheme, netloc, path, parsed.params, parsed.query, ""))


def default_dns_resolver(host: str, port: int) -> list[str]:
    """Resolve host via OS getaddrinfo returning unique raw IP strings."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    seen: set[str] = set()
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        ip_str = str(sockaddr[0])
        if ip_str not in seen:
            seen.add(ip_str)
            ips.append(ip_str)
    return ips


def validate_and_resolve_url(
    raw_url: str,
    *,
    allowed_hosts: frozenset[str],
    dns_resolver: Optional[Callable[[str, int], list[str]]] = None,
) -> tuple[str, str, int, list[str]]:
    """Validate URL scheme/credentials/port/allowlist and resolve DNS rejecting any unsafe IP."""
    if not raw_url or not isinstance(raw_url, str):
        raise CollectorSecurityError("invalid_url", "URL is empty or invalid.")

    parsed = urlparse(raw_url.strip())
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise CollectorSecurityError("invalid_scheme", f"Blocked non-HTTP(S) scheme '{scheme}'.")

    if parsed.username is not None or parsed.password is not None:
        raise CollectorSecurityError("url_credentials_rejected", "URL userinfo/credentials are forbidden.")

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        raise CollectorSecurityError("invalid_host", "Missing URL hostname.")

    try:
        ipaddress.ip_address(hostname.split("%", 1)[0])
        is_ip_literal = True
    except ValueError:
        is_ip_literal = False
    if is_ip_literal:
        raise CollectorSecurityError("ip_literal_rejected", "Direct IP literal URLs are forbidden.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise CollectorSecurityError("invalid_port", f"Invalid URL port: {exc}") from exc

    if port not in (None, 80, 443):
        raise CollectorSecurityError("invalid_port", f"Blocked non-standard port '{port}'.")
    effective_port = port if port is not None else (443 if scheme == "https" else 80)

    if hostname not in allowed_hosts:
        raise CollectorSecurityError("unapproved_domain", f"Host '{hostname}' is not in official allowlist.")

    resolver = dns_resolver or default_dns_resolver
    try:
        resolved_ips = resolver(hostname, effective_port)
    except Exception as exc:
        raise CollectorSecurityError("dns_resolution_failed", f"DNS lookup failed for '{hostname}': {exc}") from exc

    if not resolved_ips:
        raise CollectorSecurityError("dns_empty_result", f"DNS returned no addresses for '{hostname}'.")

    public_ips: list[str] = []
    for raw_ip in resolved_ips:
        if not is_public_routable_ip(raw_ip):
            raise CollectorSecurityError(
                "unsafe_ip_rejected",
                f"Resolved non-public/unsafe IP '{raw_ip}' for host '{hostname}'.",
            )
        public_ips.append(str(_unwrap_ip(raw_ip)))

    return canonicalize_url(raw_url), hostname, effective_port, public_ips


class PinnedDNSBackend(httpcore.SyncBackend):
    """httpcore NetworkBackend enforcing DNS resolution, IP pinning, and post-connect peer check."""

    def __init__(
        self,
        *,
        allowed_hosts: frozenset[str],
        dns_resolver: Optional[Callable[[str, int], list[str]]] = None,
        connection_factory: Optional[Callable[..., socket.socket]] = None,
    ) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts
        self._dns_resolver = dns_resolver or default_dns_resolver
        self._connection_factory = connection_factory or socket.create_connection

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: Optional[float] = None,
        local_address: Optional[str] = None,
        socket_options: Optional[Iterable[Any]] = None,
    ) -> httpcore.NetworkStream:
        clean_host = (host or "").lower().rstrip(".")
        if clean_host not in self._allowed_hosts:
            raise httpcore.ConnectError(f"SSRF guard blocked unapproved host '{clean_host}'.")

        try:
            resolved = self._dns_resolver(clean_host, port)
        except Exception as exc:
            raise httpcore.ConnectError(f"DNS lookup failed for '{clean_host}': {exc}") from exc

        if not resolved:
            raise httpcore.ConnectError(f"DNS returned zero addresses for '{clean_host}'.")

        pinned_ips: list[str] = []
        for raw_ip in resolved:
            if not is_public_routable_ip(raw_ip):
                raise httpcore.ConnectError(
                    f"SSRF guard rejected non-public resolved IP '{raw_ip}' for '{clean_host}'."
                )
            pinned_ips.append(str(_unwrap_ip(raw_ip)))

        target_ip = pinned_ips[0]
        source_address = None if local_address is None else (local_address, 0)
        try:
            sock = self._connection_factory(
                (target_ip, port),
                timeout,
                source_address=source_address,
            )
        except OSError as exc:
            raise httpcore.ConnectError(f"Connection to pinned IP '{target_ip}' failed: {exc}") from exc

        # Post-connect actual destination verification (blocks DNS rebinding / NAT redirection tricks)
        try:
            peer = sock.getpeername()
            peer_ip_raw = str(peer[0]) if peer else ""
            if not peer_ip_raw or not is_public_routable_ip(peer_ip_raw):
                sock.close()
                raise httpcore.ConnectError(
                    f"DNS rebinding/SSRF violation: peer '{peer_ip_raw}' is not globally routable."
                )
            peer_ip_norm = str(_unwrap_ip(peer_ip_raw))
            if peer_ip_norm not in pinned_ips:
                sock.close()
                raise httpcore.ConnectError(
                    f"DNS rebinding detected: connected peer '{peer_ip_norm}' mismatches pinned IPs {pinned_ips}."
                )
        except httpcore.ConnectError:
            raise
        except Exception as exc:
            try:
                sock.close()
            except Exception:
                pass
            raise httpcore.ConnectError(f"Failed peer destination verification: {exc}") from exc

        return httpcore._backends.sync.SyncStream(sock)


def build_ssrf_safe_transport(config: CollectorConfig) -> httpx.HTTPTransport:
    """Create httpx.HTTPTransport backed by PinnedDNSBackend with trust_env=False (no ambient proxies)."""
    transport = httpx.HTTPTransport(trust_env=False, retries=0)
    backend = PinnedDNSBackend(
        allowed_hosts=config.allowed_hosts,
        dns_resolver=config.dns_resolver,
    )
    transport._pool._network_backend = backend  # type: ignore[attr-defined]
    return transport


class _CleanHTMLTextExtractor(HTMLParser):
    """Stdlib HTMLParser extracting title, publication date, links, and clean body text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._ignore_depth = 0
        self._in_title = False
        self._in_time = False
        self.title_chunks: list[str] = []
        self.og_title: Optional[str] = None
        self.publication_date: Optional[str] = None
        self.text_parts: list[str] = []
        self.discovered_links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag_l = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs if k}

        if tag_l in _IGNORED_HTML_TAGS:
            self._ignore_depth += 1
            return

        if tag_l == "title":
            self._in_title = True

        if tag_l == "meta":
            name_key = (attr_map.get("name") or attr_map.get("property") or "").strip().lower()
            content = attr_map.get("content", "").strip()
            if name_key == "og:title" and content and not self.og_title:
                self.og_title = content
            if name_key in _DATE_META_NAMES and content and not self.publication_date:
                iso_match = _ISO_DATE_RE.search(content)
                self.publication_date = iso_match.group(1) if iso_match else content[:32]

        if tag_l == "time" and not self.publication_date:
            dt_attr = attr_map.get("datetime", "").strip()
            if dt_attr:
                iso_match = _ISO_DATE_RE.search(dt_attr)
                self.publication_date = iso_match.group(1) if iso_match else dt_attr[:32]
            self._in_time = True

        if tag_l == "a" and self._ignore_depth == 0:
            href = attr_map.get("href", "").strip()
            if href:
                self.discovered_links.append(href)

        if self._ignore_depth == 0 and tag_l in _BLOCK_HTML_TAGS:
            self.text_parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        if tag_l in _IGNORED_HTML_TAGS and self._ignore_depth > 0:
            self._ignore_depth -= 1
            return
        if tag_l == "title":
            self._in_title = False
        if tag_l == "time":
            self._in_time = False
        if self._ignore_depth == 0 and tag_l in _BLOCK_HTML_TAGS:
            self.text_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_chunks.append(data)
            return
        if self._in_time and not self.publication_date:
            iso_match = _ISO_DATE_RE.search(data)
            if iso_match:
                self.publication_date = iso_match.group(1)
        if self._ignore_depth == 0:
            self.text_parts.append(data)


def parse_clean_html(
    html_text: str,
    *,
    base_url: str,
) -> tuple[Optional[str], Optional[str], str, list[str]]:
    """Extract normalized title, publication date, clean body text, and absolute candidate links."""
    parser = _CleanHTMLTextExtractor()
    parser.feed(html_text)
    parser.close()

    raw_title = "".join(parser.title_chunks).strip() or (parser.og_title or "").strip()
    title_clean = re.sub(r"\s+", " ", raw_title).strip() or None

    combined = "".join(parser.text_parts)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in combined.splitlines()]
    clean_text = "\n".join(ln for ln in lines if ln).strip()

    abs_links: list[str] = []
    for href in parser.discovered_links:
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        abs_links.append(urljoin(base_url, href))

    return title_clean, parser.publication_date, clean_text, abs_links


def truncate_unicode_safely(text: str, max_chars: int) -> str:
    """Truncate text within max_chars on a clean Unicode codepoint/whitespace boundary (never splitting UTF-8)."""
    if max_chars <= 0 or not text:
        return ""
    if len(text) <= max_chars:
        return text
    sliced = text[:max_chars]
    # Trim to last whitespace if within the trailing 15% so words are not split arbitrarily
    ws_idx = sliced.rfind(" ")
    if ws_idx > int(max_chars * 0.85):
        sliced = sliced[:ws_idx]
    result = sliced.rstrip()
    # Assert valid UTF-8 round-trip (proving zero split multi-byte characters)
    result.encode("utf-8")
    return result


class OfficialSourceCollector:
    """Deterministic, SSRF-hardened, budget-bounded HTTP collector for official govt portals."""

    def __init__(self, config: Optional[CollectorConfig] = None) -> None:
        self.config = config or CollectorConfig()

    def _build_client(self) -> httpx.Client:
        transport = self.config.transport or build_ssrf_safe_transport(self.config)
        timeout = httpx.Timeout(
            self.config.request_timeout_seconds,
            connect=self.config.connect_timeout_seconds,
            read=self.config.request_timeout_seconds,
        )
        return httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
            headers={
                "User-Agent": "StepsStone-OfficialSourceCollector/1.0 (+offline-safe)",
                "Accept": "text/html,application/xhtml+xml,text/plain,application/xml;q=0.9",
                "Accept-Encoding": "gzip, deflate, identity",
            },
        )

    def _stream_and_decompress(
        self,
        response: httpx.Response,
        *,
        req_start: float,
        remaining_run_bytes: int,
    ) -> tuple[bytes, int, Optional[str]]:
        """Stream response body strictly enforcing deadline, wire cap, run cap, and zip-bomb cap."""
        raw_cl = response.headers.get("content-length")
        if raw_cl and raw_cl.isdigit():
            cl_val = int(raw_cl)
            if cl_val > self.config.max_bytes_per_page:
                return b"", 0, "oversized_page"
            if cl_val > remaining_run_bytes:
                return b"", 0, "total_download_cap_reached"

        encoding = (response.headers.get("content-encoding") or "").strip().lower()
        decompressor: Any = None
        fallback_deflate = False
        if encoding in ("", "identity"):
            decompressor = None
        elif encoding in ("gzip", "x-gzip"):
            decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif encoding == "deflate":
            decompressor = zlib.decompressobj()
            fallback_deflate = True
        else:
            return b"", 0, f"unsupported_content_encoding:{encoding}"

        raw_total = 0
        out_chunks: list[bytes] = []
        decompressed_total = 0

        if not response.is_stream_consumed:
            chunk_iter: Iterable[bytes] = response.iter_raw(chunk_size=16384)
        else:
            # Support MockTransport Response(text=.../content=...) where ByteStream.read() already ran
            raw_fallback = getattr(response.stream, "_stream", None)
            if isinstance(raw_fallback, (bytes, bytearray)):
                buf = bytes(raw_fallback)
                chunk_iter = (buf[i : i + 16384] for i in range(0, len(buf), 16384))
            else:
                buf = response.content
                decompressor = None  # already decoded by Response.read()
                chunk_iter = (buf[i : i + 16384] for i in range(0, len(buf), 16384))

        for raw_chunk in chunk_iter:
            if (self.config.clock() - req_start) > self.config.request_timeout_seconds:
                return b"", raw_total, "request_deadline_exceeded"

            raw_total += len(raw_chunk)
            if raw_total > self.config.max_bytes_per_page:
                return b"", raw_total, "oversized_page"
            if raw_total > remaining_run_bytes:
                return b"", raw_total, "total_download_cap_reached"

            if decompressor is None:
                decompressed_total += len(raw_chunk)
                if decompressed_total > self.config.max_decompressed_bytes_per_page:
                    return b"", raw_total, "decompression_limit_exceeded"
                out_chunks.append(raw_chunk)
            else:
                remaining_decomp = self.config.max_decompressed_bytes_per_page - decompressed_total
                if remaining_decomp <= 0:
                    return b"", raw_total, "decompression_limit_exceeded"
                try:
                    plain = decompressor.decompress(raw_chunk, max_length=remaining_decomp)
                except zlib.error:
                    if fallback_deflate:
                        fallback_deflate = False
                        decompressor = zlib.decompressobj(-zlib.MAX_WBITS)
                        try:
                            plain = decompressor.decompress(raw_chunk, max_length=remaining_decomp)
                        except zlib.error:
                            return b"", raw_total, "corrupt_compressed_stream"
                    else:
                        return b"", raw_total, "corrupt_compressed_stream"

                decompressed_total += len(plain)
                out_chunks.append(plain)
                if getattr(decompressor, "unconsumed_tail", b""):
                    return b"", raw_total, "decompression_limit_exceeded"

        if decompressor is not None:
            remaining_decomp = self.config.max_decompressed_bytes_per_page - decompressed_total
            try:
                tail = decompressor.flush(max(1, remaining_decomp)) if remaining_decomp > 0 else b""
            except zlib.error:
                return b"", raw_total, "corrupt_compressed_stream"
            decompressed_total += len(tail)
            if decompressed_total > self.config.max_decompressed_bytes_per_page or getattr(
                decompressor, "unconsumed_tail", b""
            ):
                return b"", raw_total, "decompression_limit_exceeded"
            out_chunks.append(tail)

        return b"".join(out_chunks), raw_total, None

    def collect(self, seed_urls: Iterable[str]) -> OfficialCollectionResult:
        """Fetch and validate up to configured limits without exceeding bounds or crashing on bad portals."""
        cfg = self.config
        result = OfficialCollectionResult()

        queue: list[str] = []
        seen_urls: set[str] = set()
        seen_hashes: set[str] = set()

        def _enqueue(raw_u: str) -> None:
            if len(queue) >= cfg.max_discovered_urls:
                return
            try:
                canon = canonicalize_url(raw_u)
            except Exception:
                return
            if canon not in seen_urls:
                seen_urls.add(canon)
                queue.append(raw_u)

        for raw in seed_urls:
            if len(queue) >= cfg.max_discovered_urls:
                result.skipped_sources.append(
                    CollectedOfficialSource(
                        source_url=str(raw),
                        collection_status="skipped",
                        failure_reason="max_discovered_urls_reached",
                    )
                )
                continue
            _enqueue(raw)

        result.discovered_urls_count = len(queue)

        idx = 0
        with self._build_client() as client:
            while idx < len(queue):
                current_seed = queue[idx]
                idx += 1

                if result.fetched_pages_count >= cfg.max_fetched_pages:
                    result.skipped_sources.append(
                        CollectedOfficialSource(
                            source_url=current_seed,
                            collection_status="skipped",
                            failure_reason="max_fetched_pages_reached",
                        )
                    )
                    continue

                if result.total_downloaded_bytes >= cfg.max_total_bytes:
                    result.skipped_sources.append(
                        CollectedOfficialSource(
                            source_url=current_seed,
                            collection_status="skipped",
                            failure_reason="total_download_cap_reached",
                        )
                    )
                    continue

                if result.total_extracted_characters >= cfg.max_total_extracted_chars:
                    result.skipped_sources.append(
                        CollectedOfficialSource(
                            source_url=current_seed,
                            collection_status="skipped",
                            failure_reason="max_total_extracted_chars_reached",
                        )
                    )
                    continue

                item, links = self._fetch_single_url(
                    client,
                    current_seed,
                    remaining_run_bytes=cfg.max_total_bytes - result.total_downloaded_bytes,
                    remaining_run_chars=cfg.max_total_extracted_chars - result.total_extracted_characters,
                    seen_hashes=seen_hashes,
                )

                if item.downloaded_bytes > 0 or item.failure_reason not in (
                    "unapproved_domain",
                    "unsafe_ip_rejected",
                    "invalid_scheme",
                    "invalid_url",
                    "invalid_port",
                    "url_credentials_rejected",
                    "ip_literal_rejected",
                    "dns_resolution_failed",
                    "dns_empty_result",
                ):
                    result.fetched_pages_count += 1
                    result.total_downloaded_bytes += item.downloaded_bytes

                if item.collection_status == "collected":
                    result.sources.append(item)
                    result.total_extracted_characters += item.extracted_characters
                    if cfg.follow_discovered_links and links:
                        for link in links:
                            if len(queue) >= cfg.max_discovered_urls:
                                break
                            _enqueue(link)
                        result.discovered_urls_count = len(queue)
                else:
                    result.skipped_sources.append(item)
                    if item.failure_reason == "unsupported_pdf_document":
                        result.limitations.append(
                            f"PDF document skipped cleanly without PDF/OCR parsing dependency: {item.source_url}"
                        )
                    elif item.failure_reason == "empty_javascript_shell":
                        result.limitations.append(
                            f"JavaScript-only portal skipped cleanly: {item.source_url}"
                        )
                    elif item.failure_reason == "captcha_or_waf_challenge":
                        result.limitations.append(
                            f"CAPTCHA/WAF protected portal skipped without bypass: {item.source_url}"
                        )

        return result

    def _fetch_single_url(
        self,
        client: httpx.Client,
        start_url: str,
        *,
        remaining_run_bytes: int,
        remaining_run_chars: int,
        seen_hashes: set[str],
    ) -> tuple[CollectedOfficialSource, list[str]]:
        cfg = self.config
        req_start = cfg.clock()
        current_url = start_url
        redirects = 0
        cumulative_bytes = 0

        while True:
            if (cfg.clock() - req_start) > cfg.request_timeout_seconds:
                return (
                    CollectedOfficialSource(
                        source_url=current_url,
                        downloaded_bytes=cumulative_bytes,
                        collection_status="failed",
                        failure_reason="request_deadline_exceeded",
                    ),
                    [],
                )

            try:
                canon_url, _, _, _ = validate_and_resolve_url(
                    current_url,
                    allowed_hosts=cfg.allowed_hosts,
                    dns_resolver=cfg.dns_resolver,
                )
            except CollectorSecurityError as exc:
                return (
                    CollectedOfficialSource(
                        source_url=current_url,
                        downloaded_bytes=cumulative_bytes,
                        collection_status="skipped",
                        failure_reason=exc.reason,
                    ),
                    [],
                )

            try:
                with client.stream("GET", canon_url) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308):
                        redirects += 1
                        if redirects > cfg.max_redirects:
                            return (
                                CollectedOfficialSource(
                                    source_url=canon_url,
                                    downloaded_bytes=cumulative_bytes,
                                    collection_status="failed",
                                    failure_reason="redirect_limit_exceeded",
                                ),
                                [],
                            )
                        loc = resp.headers.get("location")
                        if not loc:
                            return (
                                CollectedOfficialSource(
                                    source_url=canon_url,
                                    downloaded_bytes=cumulative_bytes,
                                    collection_status="failed",
                                    failure_reason="invalid_redirect_missing_location",
                                ),
                                [],
                            )
                        next_url = urljoin(canon_url, loc.strip())
                        try:
                            validate_and_resolve_url(
                                next_url,
                                allowed_hosts=cfg.allowed_hosts,
                                dns_resolver=cfg.dns_resolver,
                            )
                        except CollectorSecurityError as exc:
                            return (
                                CollectedOfficialSource(
                                    source_url=next_url,
                                    downloaded_bytes=cumulative_bytes,
                                    collection_status="skipped",
                                    failure_reason=f"redirect_{exc.reason}",
                                ),
                                [],
                            )
                        current_url = next_url
                        continue

                    if resp.status_code in (403, 429):
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason=f"http_blocked_{resp.status_code}",
                            ),
                            [],
                        )
                    if resp.status_code == 401:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="authentication_required",
                            ),
                            [],
                        )
                    if resp.status_code >= 400:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="failed",
                                failure_reason=f"http_status_{resp.status_code}",
                            ),
                            [],
                        )

                    raw_ct = resp.headers.get("content-type", "")
                    base_mime = raw_ct.split(";", 1)[0].strip().lower()
                    if base_mime == "application/pdf" or canon_url.lower().endswith(".pdf"):
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                content_type=base_mime or "application/pdf",
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="unsupported_pdf_document",
                            ),
                            [],
                        )
                    if base_mime not in cfg.allowed_mime_types:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                content_type=base_mime or None,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason=f"unsupported_mime:{base_mime or 'missing'}",
                            ),
                            [],
                        )

                    body_bytes, raw_dl, err_reason = self._stream_and_decompress(
                        resp,
                        req_start=req_start,
                        remaining_run_bytes=max(0, remaining_run_bytes - cumulative_bytes),
                    )
                    cumulative_bytes += raw_dl
                    if err_reason:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                content_type=base_mime,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="failed",
                                failure_reason=err_reason,
                            ),
                            [],
                        )

                    # Signature check in case PDF served with generic MIME
                    if body_bytes.lstrip().startswith(b"%PDF-"):
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                content_type=base_mime,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="unsupported_pdf_document",
                            ),
                            [],
                        )

                    charset = "utf-8"
                    ct_match = re.search(r"charset=([A-Za-z0-9._-]+)", raw_ct, re.IGNORECASE)
                    if ct_match:
                        charset = ct_match.group(1)
                    try:
                        decoded_text = body_bytes.decode(charset, errors="replace")
                    except LookupError:
                        decoded_text = body_bytes.decode("utf-8", errors="replace")

                    lower_doc = decoded_text.lower()
                    if any(marker in lower_doc for marker in CAPTCHA_AND_WAF_MARKERS):
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                content_type=base_mime,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="captcha_or_waf_challenge",
                            ),
                            [],
                        )

                    if base_mime in ("text/html", "application/xhtml+xml"):
                        try:
                            title, pub_date, clean_text, links = parse_clean_html(
                                decoded_text, base_url=canon_url
                            )
                        except Exception as exc:
                            return (
                                CollectedOfficialSource(
                                    source_url=canon_url,
                                    content_type=base_mime,
                                    downloaded_bytes=cumulative_bytes,
                                    collection_status="failed",
                                    failure_reason=f"invalid_html:{exc}",
                                ),
                                [],
                            )
                    else:
                        title, pub_date, links = None, None, []
                        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in decoded_text.splitlines()]
                        clean_text = "\n".join(ln for ln in lines if ln).strip()

                    lower_clean = clean_text.lower()
                    if any(m in lower_clean for m in JS_SHELL_MARKERS) or (
                        len(clean_text) < cfg.min_meaningful_chars
                        and (
                            'id="root"' in lower_doc
                            or 'id="app"' in lower_doc
                            or "__next_data__" in lower_doc
                            or "<script" in lower_doc
                        )
                    ):
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                source_title=title,
                                content_type=base_mime,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="empty_javascript_shell",
                            ),
                            [],
                        )

                    if not clean_text:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                source_title=title,
                                content_type=base_mime,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="failed",
                                failure_reason="empty_or_invalid_html",
                            ),
                            [],
                        )

                    content_sha256 = hashlib.sha256(clean_text.encode("utf-8")).hexdigest()
                    if content_sha256 in seen_hashes:
                        return (
                            CollectedOfficialSource(
                                source_url=canon_url,
                                source_title=title,
                                publication_date=pub_date,
                                content_type=base_mime,
                                sha256=content_sha256,
                                downloaded_bytes=cumulative_bytes,
                                collection_status="skipped",
                                failure_reason="duplicate_content_sha256",
                            ),
                            [],
                        )
                    seen_hashes.add(content_sha256)

                    allowed_chars = min(cfg.max_extracted_chars_per_page, remaining_run_chars)
                    final_text = truncate_unicode_safely(clean_text, allowed_chars)
                    return (
                        CollectedOfficialSource(
                            source_url=canon_url,
                            source_title=title,
                            publication_date=pub_date,
                            content_type=base_mime,
                            extracted_text=final_text,
                            sha256=content_sha256,
                            downloaded_bytes=cumulative_bytes,
                            extracted_characters=len(final_text),
                            collection_status="collected",
                            failure_reason=None,
                        ),
                        links,
                    )

            except httpx.TimeoutException:
                return (
                    CollectedOfficialSource(
                        source_url=current_url,
                        downloaded_bytes=cumulative_bytes,
                        collection_status="failed",
                        failure_reason="timeout",
                    ),
                    [],
                )
            except httpx.RequestError as exc:
                msg = str(exc)
                reason = "dns_rebinding_or_ssrf_blocked" if "SSRF" in msg or "rebinding" in msg else "connection_failure"
                return (
                    CollectedOfficialSource(
                        source_url=current_url,
                        downloaded_bytes=cumulative_bytes,
                        collection_status="failed",
                        failure_reason=reason,
                    ),
                    [],
                )
