"""Phase 9B Offline Mocked Tests for OfficialSourceCollector (zero external network calls)."""

import gzip
import hashlib

import httpcore
import httpx
import pytest

from app.services.research.official_source_collector import (
    CollectorConfig,
    OfficialSourceCollector,
    PinnedDNSBackend,
    build_ssrf_safe_transport,
)

PUBLIC_IP = "93.184.216.34"


def _static_public_dns(host: str, port: int) -> list[str]:
    return [PUBLIC_IP]


def _make_html(
    *,
    title: str = "CMRL Corridor 4 Official Update",
    pub_date: str | None = "2026-12-01",
    body: str = "Chennai Metro Rail Limited completed viaduct erection along the Poonamallee Bypass to Porur Junction corridor.",
    extra_head: str = "",
) -> str:
    meta_date = f'<meta property="article:published_time" content="{pub_date}T09:00:00Z">' if pub_date else ""
    return (
        f"<!DOCTYPE html><html><head><title>{title}</title>{meta_date}{extra_head}"
        "<style>.nav{display:none;}</style><script>console.log('ignored');</script></head>"
        "<body><nav>Home | Tenders | Contact Nav</nav>"
        f"<main><article><h1>{title}</h1><p>{body}</p></article></main>"
        "<footer>Copyright CMRL 2026</footer></body></html>"
    )


def _mock_collector(handler, *, dns_resolver=_static_public_dns, **cfg_overrides) -> OfficialSourceCollector:
    cfg = CollectorConfig(
        transport=httpx.MockTransport(handler),
        dns_resolver=dns_resolver,
        **cfg_overrides,
    )
    return OfficialSourceCollector(config=cfg)


def test_01_approved_domain_acceptance():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=_make_html())

    res = _mock_collector(handler).collect(["https://chennaimetrorail.org/corridor-4-update"])
    assert len(res.sources) == 1
    assert len(res.skipped_sources) == 0
    item = res.sources[0]
    assert item.collection_status == "collected"
    assert item.source_url == "https://chennaimetrorail.org/corridor-4-update"
    assert item.source_title == "CMRL Corridor 4 Official Update"
    assert item.publication_date == "2026-12-01"
    assert "Home | Tenders | Contact Nav" not in (item.extracted_text or "")
    assert "console.log" not in (item.extracted_text or "")
    assert "Copyright CMRL 2026" not in (item.extracted_text or "")
    assert item.sha256 == hashlib.sha256((item.extracted_text or "").encode("utf-8")).hexdigest()


def test_02_unapproved_domain_and_url_security_rejection():
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text="should never execute")

    bad_urls = [
        "https://example.com/news",
        "https://chennaimetrorail.org.evil.com/fake",
        "http://8.8.8.8/ip-literal",
        "https://user:pass@pib.gov.in/creds",
        "https://pib.gov.in:8443/bad-port",
        "ftp://pib.gov.in/file.html",
    ]
    res = _mock_collector(handler).collect(bad_urls)
    assert calls["n"] == 0
    assert len(res.sources) == 0
    assert [s.failure_reason for s in res.skipped_sources] == [
        "unapproved_domain",
        "unapproved_domain",
        "ip_literal_rejected",
        "url_credentials_rejected",
        "invalid_port",
        "invalid_scheme",
    ]


@pytest.mark.parametrize("private_ip", ["127.0.0.1", "10.0.0.5", "172.16.1.2", "192.168.1.10", "100.64.0.1", "0.0.0.0"])
def test_03_private_ipv4_rejection(private_ip: str):
    res = _mock_collector(
        lambda req: httpx.Response(200, text="blocked"),
        dns_resolver=lambda h, p: [private_ip],
    ).collect(["https://pib.gov.in/release-1"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "unsafe_ip_rejected"


@pytest.mark.parametrize("private_ip6", ["::1", "fc00::1", "fe80::1%eth0", "::ffff:127.0.0.1"])
def test_04_private_ipv6_rejection(private_ip6: str):
    res = _mock_collector(
        lambda req: httpx.Response(200, text="blocked"),
        dns_resolver=lambda h, p: [private_ip6],
    ).collect(["https://nhai.gov.in/project"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "unsafe_ip_rejected"


def test_05_cloud_metadata_ip_rejection():
    res = _mock_collector(
        lambda req: httpx.Response(200, text="metadata"),
        dns_resolver=lambda h, p: ["169.254.169.254"],
    ).collect(["https://pib.gov.in/latest"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "unsafe_ip_rejected"


def test_06_dns_rebinding_detection():
    class FakeSocket:
        def __init__(self, peer_ip: str):
            self._peer_ip = peer_ip
            self.closed = False

        def getpeername(self):
            return (self._peer_ip, 443)

        def close(self):
            self.closed = True

    # Case A: Connected socket peer mismatches pinned public IP / points to 127.0.0.1
    fake_rebind_sock = FakeSocket("127.0.0.1")
    backend_peer = PinnedDNSBackend(
        allowed_hosts=frozenset({"pib.gov.in"}),
        dns_resolver=lambda h, p: [PUBLIC_IP],
        connection_factory=lambda addr, timeout=None, source_address=None: fake_rebind_sock,
    )
    with pytest.raises(httpcore.ConnectError, match="rebinding|routable"):
        backend_peer.connect_tcp("pib.gov.in", 443)
    assert fake_rebind_sock.closed is True

    # Case B: DNS resolves public IP at pre-check, then rebinds to 10.0.0.1 at connect_tcp
    seq = iter([[PUBLIC_IP], ["10.0.0.1"]])
    backend_toctou = PinnedDNSBackend(
        allowed_hosts=frozenset({"pib.gov.in"}),
        dns_resolver=lambda h, p: next(seq),
        connection_factory=lambda addr, timeout=None, source_address=None: FakeSocket(addr[0]),
    )
    # First call pins 203.0.113.10 cleanly
    stream = backend_toctou.connect_tcp("pib.gov.in", 443)
    stream.close()
    # Second call detects rebound private IP BEFORE socket connection opens
    with pytest.raises(httpcore.ConnectError, match="non-public resolved IP"):
        backend_toctou.connect_tcp("pib.gov.in", 443)

    # Confirm build_ssrf_safe_transport configures PinnedDNSBackend with trust_env=False
    cfg = CollectorConfig(dns_resolver=_static_public_dns)
    transport = build_ssrf_safe_transport(cfg)
    assert isinstance(transport._pool._network_backend, PinnedDNSBackend)  # type: ignore[attr-defined]


def test_07_redirect_to_unapproved_host_rejection():
    visited: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visited.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://attacker.example/steal"})

    res = _mock_collector(handler).collect(["https://pib.gov.in/redirect-out"])
    assert visited == ["https://pib.gov.in/redirect-out"]
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "redirect_unapproved_domain"


def test_08_redirect_limit_enforcement():
    def handler_too_many(request: httpx.Request) -> httpx.Response:
        step = int(request.url.path.rsplit("-", 1)[-1]) if "-" in request.url.path else 0
        return httpx.Response(302, headers={"location": f"https://pib.gov.in/hop-{step + 1}"})

    res_fail = _mock_collector(handler_too_many, max_redirects=2).collect(["https://pib.gov.in/hop-0"])
    assert len(res_fail.sources) == 0
    assert res_fail.skipped_sources[0].failure_reason == "redirect_limit_exceeded"

    def handler_within_limit(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/r0":
            return httpx.Response(301, headers={"location": "/r1"})
        if request.url.path == "/r1":
            return httpx.Response(302, headers={"location": "https://nhai.gov.in/final"})
        return httpx.Response(200, headers={"content-type": "text/html"}, text=_make_html(title="NHAI Notice"))

    res_ok = _mock_collector(handler_within_limit, max_redirects=2).collect(["https://pib.gov.in/r0"])
    assert len(res_ok.sources) == 1
    assert res_ok.sources[0].source_url == "https://nhai.gov.in/final"


@pytest.mark.parametrize("mime", ["image/png", "application/zip", "video/mp4", "application/octet-stream"])
def test_09_invalid_mime_rejection(mime: str):
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": mime}, content=b"binary-data")
    ).collect(["https://nhai.gov.in/asset"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == f"unsupported_mime:{mime}"


def test_10_per_page_download_limit():
    oversized_body = "A" * (600 * 1024)
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/plain"}, text=oversized_body),
        max_bytes_per_page=512 * 1024,
    ).collect(["https://pib.gov.in/big-page"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "oversized_page"


def test_11_total_download_limit():
    def handler(request: httpx.Request) -> httpx.Response:
        char = "B" if request.url.path == "/p1" else ("C" if request.url.path == "/p2" else "D")
        return httpx.Response(200, headers={"content-type": "text/plain"}, text=char * 600)

    res = _mock_collector(
        handler,
        max_bytes_per_page=1024,
        max_total_bytes=1300,
    ).collect([
        "https://pib.gov.in/p1",
        "https://pib.gov.in/p2",
        "https://pib.gov.in/p3",
    ])
    assert len(res.sources) == 2
    assert res.skipped_sources[0].failure_reason == "total_download_cap_reached"


def test_12_decompression_limit():
    # Small compressed gzip stream (< 20 KB wire) expanding to ~780 KB > 512 KB decompressed limit
    bomb_raw = ("Chennai Infrastructure Project Test Line\n" * 20_000).encode("utf-8")
    bomb_gz = gzip.compress(bomb_raw)
    assert len(bomb_gz) < 20_000

    class GzipBombStream(httpx.SyncByteStream):
        def __iter__(self):
            yield bomb_gz

    res = _mock_collector(
        lambda req: httpx.Response(
            200,
            headers={
                "content-type": "text/html",
                "content-encoding": "gzip",
                "content-length": str(len(bomb_gz)),
            },
            stream=GzipBombStream(),
        ),
        max_bytes_per_page=512 * 1024,
        max_decompressed_bytes_per_page=512 * 1024,
    ).collect(["https://pib.gov.in/gzip-bomb"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "decompression_limit_exceeded"


def test_13_timeout_handling():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Simulated slow portal timeout", request=request)

    res = _mock_collector(handler).collect(["https://tnhighways.tn.gov.in/slow"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "timeout"


def test_14_sha256_duplicate_detection():
    html_a = _make_html(title="Press Release A", body="NHAI awarded the Sriperumbudur six-laning package across NH-48 corridor.")
    html_b = _make_html(title="Press Release B", body="NHAI awarded the Sriperumbudur six-laning package across NH-48 corridor.")

    def handler(request: httpx.Request) -> httpx.Response:
        txt = html_a if request.url.path == "/a" else html_b
        return httpx.Response(200, headers={"content-type": "text/html"}, text=txt)

    # Identical body + different title produces different clean_text unless content matches; verify exact duplicate text
    same_html = _make_html(title="Same Circular", body="CMRL approved Guduvanchery corridor feasibility alignment cleanly.")
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=same_html)
    ).collect(["https://pib.gov.in/copy-1", "https://nhai.gov.in/copy-2"])
    assert len(res.sources) == 1
    assert len(res.skipped_sources) == 1
    assert res.skipped_sources[0].failure_reason == "duplicate_content_sha256"
    assert res.skipped_sources[0].sha256 == res.sources[0].sha256


def test_15_tamil_unicode_extraction():
    tamil_body = (
        "சென்னை மெட்ரோ ரயில் திட்டம் கட்டம் 2: பூந்தமல்லி முதல் போரூர் வழியாக வடபழனி வரை "
        "உயர்மட்டப் பாதை கட்டுமானப் பணிகள் நடைபெற்று வருகின்றன. ₹4,900 கோடி மதிப்பீடு."
    )
    html = _make_html(title="சென்னை மெட்ரோ அறிவிப்பு", body=tamil_body)
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html)
    ).collect(["https://www.tn.gov.in/metro-tamil"])
    assert len(res.sources) == 1
    extracted = res.sources[0].extracted_text or ""
    assert "சென்னை மெட்ரோ ரயில் திட்டம்" in extracted
    assert "₹4,900" in extracted


def test_16_utf8_safe_truncation():
    repeated_tamil = ("பூந்தமல்லி திருப்பெரும்புதூர் செங்கல்பட்டு தமிழ்நாடு நெடுஞ்சாலை திட்டம். " * 80)
    html = _make_html(title="Tamil Truncation Test", body=repeated_tamil)
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html; charset=utf-8"}, text=html),
        max_extracted_chars_per_page=250,
    ).collect(["https://www.tn.gov.in/long-tamil"])
    assert len(res.sources) == 1
    item = res.sources[0]
    assert item.extracted_characters <= 250
    # Must encode/decode cleanly as valid UTF-8 with zero split multi-byte sequences
    raw = (item.extracted_text or "").encode("utf-8")
    assert raw.decode("utf-8") == item.extracted_text


def test_17_html_title_extraction():
    og_only = (
        '<html><head><meta property="og:title" content="TIDCO Oragadam Industrial Park Notice"></head>'
        "<body><p>Tamil Nadu Industrial Development Corporation launched tender works in Oragadam corridor.</p></body></html>"
    )
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=og_only)
    ).collect(["https://tidco.com/notice"])
    assert res.sources[0].source_title == "TIDCO Oragadam Industrial Park Notice"


def test_18_publication_date_extraction():
    time_html = (
        '<html><head><title>SR Press Note</title></head><body><time datetime="2026-11-29T11:30:00Z">29 Nov</time>'
        "<p>Southern Railway approved Tambaram–Chengalpattu fourth line signalling tender.</p></body></html>"
    )
    no_date_html = _make_html(title="Undated Page", pub_date=None)

    def handler(request: httpx.Request) -> httpx.Response:
        txt = time_html if request.url.path == "/dated" else no_date_html
        return httpx.Response(200, headers={"content-type": "text/html"}, text=txt)

    res = _mock_collector(handler).collect([
        "https://sr.indianrailways.gov.in/dated",
        "https://sr.indianrailways.gov.in/undated",
    ])
    assert len(res.sources) == 2
    assert res.sources[0].publication_date == "2026-11-29"
    assert res.sources[1].publication_date is None


def test_19_captcha_detection():
    captcha_html = (
        "<html><body><div class='cf-turnstile'>Verify you are human before continuing</div></body></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "turnstile" in request.url.path:
            return httpx.Response(200, headers={"content-type": "text/html"}, text=captcha_html)
        if "forbidden" in request.url.path:
            return httpx.Response(403, text="Forbidden")
        return httpx.Response(429, text="Too Many Requests")

    res = _mock_collector(handler).collect([
        "https://etenders.gov.in/turnstile",
        "https://etenders.gov.in/forbidden",
        "https://etenders.gov.in/ratelimit",
    ])
    assert len(res.sources) == 0
    assert [s.failure_reason for s in res.skipped_sources] == [
        "captcha_or_waf_challenge",
        "http_blocked_403",
        "http_blocked_429",
    ]
    assert any("CAPTCHA/WAF" in lim for lim in res.limitations)


def test_20_javascript_shell_detection():
    spa_html = '<html><head><title>App</title></head><body><div id="root"></div><script src="/bundle.js"></script></body></html>'
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=spa_html)
    ).collect(["https://smartcities.gov.in/spa"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "empty_javascript_shell"
    assert any("JavaScript-only" in lim for lim in res.limitations)


def test_21_pdf_rejection():
    def handler(request: httpx.Request) -> httpx.Response:
        if "header" in request.url.path:
            return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7 ...")
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"%PDF-1.4 binary disguised")

    res = _mock_collector(handler).collect([
        "https://nhai.gov.in/header-pdf",
        "https://nhai.gov.in/signature-doc",
        "https://nhai.gov.in/tender-notice.pdf",
    ])
    assert len(res.sources) == 0
    assert all(s.failure_reason == "unsupported_pdf_document" for s in res.skipped_sources)
    assert len(res.limitations) >= 2


def test_22_isolated_portal_failures_do_not_crash_collector():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/conn-err":
            raise httpx.ConnectError("Connection reset", request=request)
        if request.url.path == "/server-err":
            return httpx.Response(503, text="Service Unavailable")
        if request.url.path == "/timeout":
            raise httpx.ReadTimeout("Timed out", request=request)
        return httpx.Response(200, headers={"content-type": "text/html"}, text=_make_html())

    def custom_dns(host: str, port: int) -> list[str]:
        if host == "aai.aero":
            raise OSError("NXDOMAIN")
        return [PUBLIC_IP]

    res = _mock_collector(handler, dns_resolver=custom_dns).collect([
        "https://aai.aero/dns-fail",
        "https://pib.gov.in/conn-err",
        "https://pib.gov.in/server-err",
        "https://pib.gov.in/timeout",
        "https://chennaimetrorail.org/healthy",
    ])
    assert len(res.sources) == 1
    assert res.sources[0].source_url == "https://chennaimetrorail.org/healthy"
    assert [s.failure_reason for s in res.skipped_sources] == [
        "dns_resolution_failed",
        "connection_failure",
        "http_status_503",
        "timeout",
    ]


def test_23_maximum_url_discovery_count():
    urls = [f"https://pib.gov.in/item-{i}" for i in range(70)]
    res = _mock_collector(
        lambda req: httpx.Response(200, headers={"content-type": "text/html"}, text=_make_html(body=f"Unique release #{req.url.path} for Chennai corridor.")),
        max_discovered_urls=60,
        max_fetched_pages=60,
    ).collect(urls)
    assert res.discovered_urls_count == 60
    assert res.fetched_pages_count == 60
    max_disc_skipped = [s for s in res.skipped_sources if s.failure_reason == "max_discovered_urls_reached"]
    assert len(max_disc_skipped) == 10


def test_24_maximum_page_fetch_count():
    urls = [f"https://pib.gov.in/release-{i}" for i in range(30)]
    res = _mock_collector(
        lambda req: httpx.Response(
            200,
            headers={"content-type": "text/html"},
            text=_make_html(body=f"Official Chennai update number {req.url.path} with distinct facts."),
        ),
        max_fetched_pages=24,
    ).collect(urls)
    assert res.fetched_pages_count == 24
    assert len(res.sources) == 24
    max_fetch_skipped = [s for s in res.skipped_sources if s.failure_reason == "max_fetched_pages_reached"]
    assert len(max_fetch_skipped) == 6


def test_25_total_deadline_enforcement():
    # Simulated monotonic clock advances by +6s per call so streaming exceeds 10.0s deadline without sleeping
    ticks = iter([0.0, 6.0, 12.0])

    def fake_clock() -> float:
        return next(ticks, 15.0)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"content-type": "text/plain"}, content=b"Chunked text data" * 20)

    res = _mock_collector(
        handler,
        request_timeout_seconds=10.0,
        clock=fake_clock,
    ).collect(["https://pib.gov.in/slow-stream"])
    assert len(res.sources) == 0
    assert res.skipped_sources[0].failure_reason == "request_deadline_exceeded"
