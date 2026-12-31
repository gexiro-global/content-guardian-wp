import http.server
import json
import socket
import threading
import urllib.error
import urllib.request

import pytest

import wp_exposure_check as cli


class _FakeWordPressHandler(http.server.BaseHTTPRequestHandler):
    mode = "exposed"
    seen_paths = []
    other_origin = ""

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
        self.__class__.seen_paths.append(self.path)

        if self.path.startswith("/redir-file"):
            self.send_response(302)
            self.send_header("Location", "file:///etc/passwd")
            self.end_headers()
            return

        if self.path.startswith("/redir-imds"):
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
            return

        if self.path.startswith("/redir-same"):
            self.send_response(302)
            self.send_header("Location", "/robots.txt")
            self.end_headers()
            return

        if self.path.startswith("/redir-loop/"):
            step = int(self.path.rsplit("/", 1)[-1])
            self.send_response(302)
            self.send_header("Location", f"/redir-loop/{step + 1}")
            self.end_headers()
            return

        if self.mode == "rest_route_bypass":
            if self.path.startswith("/wp-json/"):
                self.send_response(403)
                self.end_headers()
                self.wfile.write(b"<h1>403 Forbidden by path WAF</h1>")
                return
            if self.path.startswith("/?rest_route=/wp/v2/posts"):
                payload = json.dumps(
                    [
                        {
                            "title": {"rendered": "Bypassed Post"},
                            "content": {"rendered": "y" * 300},
                        }
                    ]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("TDM-Reservation", "1")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path.startswith("/?rest_route=/wc/store/v1/products"):
                payload = json.dumps(
                    [
                        {
                            "id": 10,
                            "name": "Leather Bag",
                            "is_in_stock": True,
                            "add_to_cart": {"minimum": 1, "maximum": 7, "multiple_of": 1},
                            "low_stock_remaining": 3,
                            "stock_availability": {
                                "text": "Only 3 left in stock",
                                "class": "in-stock",
                            },
                        }
                    ]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path.startswith("/feed/"):
                self.send_response(403)
                self.end_headers()
                return
            if self.path.startswith("/robots.txt"):
                rules = "".join(f"User-agent: {bot}\nDisallow: /\n" for bot in cli.AI_BOTS)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(rules.encode("utf-8"))
                return

        if self.mode == "wp_no_woo":
            if self.path.startswith("/wp-json/wp/v2/posts"):
                payload = json.dumps(
                    [{"title": {"rendered": "OK"}, "content": {"rendered": "short"}}]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path.startswith("/wp-json/wc/store/v1/products"):
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"code":"rest_no_route","message":"No route found."}')
                return
            if self.path.startswith("/robots.txt"):
                rules = "".join(f"User-agent: {bot}\nDisallow: /\n" for bot in cli.AI_BOTS)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(rules.encode("utf-8"))
                return

        if self.mode == "pivot_origin":
            if self.path.startswith("/wp-json/wp/v2/posts") and self.other_origin:
                self.send_response(301)
                self.send_header("Location", f"{self.other_origin}/other-blocked")
                self.end_headers()
                return
            if self.path.startswith("/other-blocked"):
                self.send_response(403)
                self.end_headers()
                return
            if self.path.startswith("/?rest_route=/wp/v2/posts"):
                payload = json.dumps(
                    [{"title": {"rendered": "Anchored"}, "content": {"rendered": "z" * 300}}]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(payload)
                return

        if self.mode == "ssrf_on_fallback":
            if self.path.startswith("/wp-json/wp/v2/posts"):
                self.send_response(403)
                self.end_headers()
                return
            if self.path.startswith("/?rest_route=/wp/v2/posts"):
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return

        if self.mode == "html_fallback_tarpit":
            if self.path.startswith("/wp-json/wp/v2/posts"):
                self.send_response(404)
                self.end_headers()
                return
            if self.path.startswith("/?rest_route=/wp/v2/posts"):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"<html>" + (b"x" * 600000) + b"</html>")
                return

        if self.mode == "exposed":
            if self.path.startswith("/wp-json/wp/v2/posts"):
                payload = json.dumps(
                    [
                        {
                            "title": {"rendered": "<b>Hello World</b>"},
                            "content": {"rendered": "x" * 300},
                        }
                    ]
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-WP-Total", "7")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path.startswith("/wp-json/wc/store/v1/products"):
                payload = json.dumps([{"id": 1, "name": "Widget"}]).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("X-WP-Total", "12")
                self.end_headers()
                self.wfile.write(payload)
                return
            if self.path.startswith("/feed/"):
                body = (
                    "<rss><channel><item><content:encoded>full</content:encoded>"
                    "</item></channel></rss>"
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/robots.txt"):
                body = b"User-agent: *\nDisallow:\n"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)
                return

        if self.mode == "protected":
            if self.path.startswith("/wp-json/"):
                self.send_response(403)
                self.send_header("TDM-Reservation", "1")
                self.end_headers()
                self.wfile.write(b'{"code":"rest_forbidden"}')
                return
            if self.path.startswith("/feed/"):
                self.send_response(403)
                self.send_header("TDM-Reservation", "1")
                self.end_headers()
                return
            if self.path.startswith("/robots.txt"):
                rules = "".join(f"User-agent: {bot}\nDisallow: /\n" for bot in cli.AI_BOTS)
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(rules.encode("utf-8"))
                return

        self.send_response(404)
        self.end_headers()


@pytest.fixture()
def fake_server():
    class Handler(_FakeWordPressHandler):
        pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server, Handler
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "https://user:pass@example.com",
        "http://user@example.com",
        "https://example.com:99999",
    ],
)
def test_normalize_origin_rejects_invalid_or_credentials(raw):
    with pytest.raises(ValueError):
        cli.normalize_origin(raw)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/resource",
        "http://admin:secret@93.184.216.34/",
        "http://127.0.0.1/",
        "http://10.0.0.1/",
        "http://172.16.5.4/",
        "http://192.168.1.10/",
        "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/",
        "http://224.0.0.1/",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[fe80::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/",
    ],
)
def test_validate_url_blocks_schemes_credentials_and_non_public_ips(url):
    with pytest.raises(ValueError):
        cli.validate_url(url)


def test_validate_url_blocks_dns_resolving_to_private_ip(monkeypatch):
    def fake_getaddrinfo(host, port, type=0):  # noqa: A002
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    monkeypatch.setattr(socket, "getaddrinfo", fake_getaddrinfo)
    with pytest.raises(ValueError, match="non-public IP"):
        cli.validate_url("https://rebind.example.invalid/")


def test_validate_url_allows_public_ip_and_private_opt_in():
    assert cli.validate_url("https://93.184.216.34/") == "https://93.184.216.34/"
    assert cli.validate_url("http://127.0.0.1:8080/", allow_private=True) == (
        "http://127.0.0.1:8080/"
    )


def test_redirect_handler_blocks_loopback_target_when_private_disallowed():
    handler = cli._SafeRedirectHandler(allow_private=False)
    req = urllib.request.Request("https://93.184.216.34/start")
    with pytest.raises(urllib.error.URLError, match="non-public"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/admin")


def test_fetch_blocks_file_redirect_and_excessive_hops(fake_server):
    server, _ = fake_server
    base = f"http://127.0.0.1:{server.server_port}"

    with pytest.raises(urllib.error.URLError, match="Unsupported URL scheme"):
        cli.fetch(f"{base}/redir-file", allow_private=True)

    with pytest.raises(urllib.error.URLError, match="Too many redirects"):
        cli.fetch(f"{base}/redir-loop/0", allow_private=True)

    with pytest.raises(urllib.error.URLError, match="non-public"):
        cli.fetch(f"{base}/redir-imds", allow_private=True)

    status, _, body = cli.fetch(f"{base}/redir-same", allow_private=True)
    assert status == 200
    assert "user-agent" in body.lower()


def test_fetch_ignores_ambient_proxy_and_rejects_malformed_idna(fake_server, monkeypatch):
    server, handler = fake_server
    handler.mode = "exposed"
    base = f"http://127.0.0.1:{server.server_port}"

    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    status, _, _ = cli.fetch(f"{base}/robots.txt", allow_private=True)
    assert status == 200

    with pytest.raises(ValueError, match="Could not resolve host"):
        cli.validate_url(f"https://{'a' * 70}.example/")


def test_cli_blocks_loopback_without_flag_and_audits_synthetic_sites(
    fake_server, monkeypatch, capsys
):
    server, handler = fake_server
    base = f"http://127.0.0.1:{server.server_port}"

    monkeypatch.setattr("sys.argv", ["wp_exposure_check.py", base])
    assert cli.main() == 1
    captured = capsys.readouterr()
    assert "non-public" in captured.err

    handler.mode = "exposed"
    monkeypatch.setattr("sys.argv", ["wp_exposure_check.py", base, "--allow-private", "--json"])
    assert cli.main() == 2
    exposed_report = json.loads(capsys.readouterr().out)
    assert exposed_report["exposed_surfaces"] == 4
    assert exposed_report["rest_posts"]["status"] == "EXPOSED"
    assert exposed_report["woo_store"]["status"] == "EXPOSED"
    assert exposed_report["rss_feed"]["status"] == "EXPOSED"
    assert exposed_report["ai_robots"]["status"] == "EXPOSED"
    assert exposed_report["tdm_reservation_header"] is False

    handler.mode = "protected"
    monkeypatch.setattr("sys.argv", ["wp_exposure_check.py", base, "--allow-private", "--json"])
    assert cli.main() == 0
    protected_report = json.loads(capsys.readouterr().out)
    assert protected_report["exposed_surfaces"] == 0
    assert protected_report["rest_posts"]["status"] == "PROTECTED"
    assert protected_report["woo_store"]["status"] == "PROTECTED"
    assert protected_report["rss_feed"]["status"] == "PROTECTED"
    assert protected_report["ai_robots"]["status"] == "PROTECTED"
    assert protected_report["tdm_reservation_header"] is True


def test_rest_route_fallback_bypass_and_no_route_gate(fake_server):
    server, handler = fake_server
    base = f"http://127.0.0.1:{server.server_port}"

    handler.mode = "rest_route_bypass"
    handler.seen_paths = []
    report = cli.audit_site(base, allow_private=True)
    assert report["rest_posts"]["status"] == "EXPOSED"
    assert report["rest_posts"]["rest_route_fallback_triggered"] is True
    assert report["rest_posts"]["endpoint_used"] == "/?rest_route=/wp/v2/posts"
    assert report["woo_store"]["status"] == "EXPOSED"
    assert report["woo_store"]["rest_route_fallback_triggered"] is True
    assert report["woo_store"]["endpoint_used"] == "/?rest_route=/wc/store/v1/products"
    assert report["woo_store"]["stock_exposure"]["level"] == "confirmed"
    assert report["woo_store"]["stock_exposure"]["low_stock_exposed"] is True
    assert report["woo_store"]["stock_exposure"]["text_stock_exposed"] is True
    assert report["tdm_reservation_header"] is True

    # Genuine WordPress 404 rest_no_route must skip the Store API fallback request.
    handler.mode = "wp_no_woo"
    handler.seen_paths = []
    no_woo = cli.audit_site(base, allow_private=True)
    assert no_woo["woo_store"]["status"] == "NOT_DETECTED"
    assert no_woo["woo_store"]["rest_route_fallback_triggered"] is False
    assert not any("?rest_route=/wc/store" in p for p in handler.seen_paths)


def test_fallback_origin_anchoring_ssrf_and_html_abort(fake_server):
    server, handler = fake_server
    base = f"http://127.0.0.1:{server.server_port}"

    class _OtherHandler(_FakeWordPressHandler):
        pass

    other_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _OtherHandler)
    other_thread = threading.Thread(target=other_srv.serve_forever, daemon=True)
    other_thread.start()
    try:
        handler.mode = "pivot_origin"
        handler.other_origin = f"http://127.0.0.1:{other_srv.server_port}"
        handler.seen_paths = []
        _OtherHandler.seen_paths = []
        report = cli.audit_site(base, allow_private=True)
        assert report["rest_posts"]["status"] == "EXPOSED"
        assert report["rest_posts"]["endpoint_used"] == "/?rest_route=/wp/v2/posts"
        assert not any("rest_route" in p for p in _OtherHandler.seen_paths)
    finally:
        other_srv.shutdown()
        other_srv.server_close()
        other_thread.join(timeout=2)

    handler.mode = "ssrf_on_fallback"
    with pytest.raises(urllib.error.URLError, match="non-public"):
        cli.audit_site(base, allow_private=True)

    handler.mode = "html_fallback_tarpit"
    html_report = cli.audit_site(base, allow_private=True)
    assert html_report["rest_posts"]["status"] == "NOT_DETECTED"
    assert html_report["rest_posts"]["rest_route_fallback_triggered"] is True


def _prod(
    pid,
    *,
    maximum=9999,
    minimum=1,
    multiple_of=1,
    in_stock=True,
    backorder=False,
    sold_individually=False,
    low_stock=None,
    stock_text="In stock",
    stock_class="in-stock",
    ptype="simple",
):
    return {
        "id": pid,
        "type": ptype,
        "is_in_stock": in_stock,
        "is_on_backorder": backorder,
        "sold_individually": sold_individually,
        "low_stock_remaining": low_stock,
        "stock_availability": {"text": stock_text, "class": stock_class},
        "add_to_cart": {
            "minimum": minimum,
            "maximum": maximum,
            "multiple_of": multiple_of,
        },
    }


@pytest.mark.parametrize(
    ("products", "expected_level", "low_exp", "text_exp"),
    [
        ([_prod(1, maximum=9999, multiple_of=1)], "none", False, False),
        ([_prod(2, maximum=9995, multiple_of=5, minimum=5)], "none", False, False),
        ([_prod(3, maximum=1, sold_individually=True)], "none", False, False),
        ([_prod(4, maximum=1, in_stock=False, stock_class="out-of-stock")], "none", False, False),
        (
            [_prod(5, maximum=5, backorder=True, stock_text="Available on backorder")],
            "none",
            False,
            False,
        ),
        (
            [
                {
                    "id": 6,
                    "is_in_stock": True,
                    "low_stock_remaining": False,
                    "add_to_cart": {"minimum": 1, "maximum": True, "multiple_of": 1},
                }
            ],
            "none",
            False,
            False,
        ),
        ([_prod(7, maximum=9999, stock_text="In stock - delivery 2-3 Tage")], "none", False, False),
        (
            [_prod(8, maximum=10), _prod(9, maximum=10), _prod(10, maximum=10)],
            "possible_purchase_cap",
            False,
            False,
        ),
        ([_prod(11, maximum=7)], "probable", False, False),
        ([_prod(12, maximum=13), _prod(13, maximum=13)], "probable", False, False),
        ([_prod(14, maximum=7), _prod(15, maximum=14)], "confirmed", False, False),
        ([_prod(16, maximum=7), _prod(17, maximum=9999)], "confirmed", False, False),
        ([_prod(18, maximum=9999, low_stock=2)], "confirmed", True, False),
        ([_prod(19, maximum=9999, stock_text="Nur noch 4 auf Lager")], "confirmed", False, True),
        ([_prod(20, maximum=9999, stock_text="7 in stock")], "confirmed", False, True),
        ([_prod(21, maximum=4, stock_text="\u6b8b4\u500b")], "confirmed", False, True),
    ],
)
def test_stock_exposure_heuristic_matrix(products, expected_level, low_exp, text_exp):
    res = cli.analyze_wc_stock_exposure(products)
    assert res["level"] == expected_level
    assert res["low_stock_exposed"] is low_exp
    assert res["text_stock_exposed"] is text_exp
