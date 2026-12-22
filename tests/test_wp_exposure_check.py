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

    def log_message(self, format, *args):  # noqa: A002
        return

    def do_GET(self):  # noqa: N802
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
