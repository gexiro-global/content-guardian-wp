#!/usr/bin/env python3
"""
Content Guardian - Read-Only WordPress & WooCommerce Exposure CLI Auditor
Zero external dependencies (Python 3 stdlib only).

Checks four public read-only endpoints using HTTP GET:
  1. /wp-json/wp/v2/posts?per_page=3
  2. /wp-json/wc/store/v1/products?per_page=3
  3. /feed/
  4. /robots.txt (+ origin TDM-Reservation header)

Exit codes:
  0 = low exposure (no exposed JSON/RSS/AI bot surfaces detected)
  2 = one or more scraping surfaces are publicly exposed
  1 = invalid arguments or network failure
"""
import argparse
import ipaddress
import json
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

MAX_BYTES = 98304
MAX_REDIRECTS = 5
AI_BOTS = ("GPTBot", "ClaudeBot", "CCBot", "Google-Extended", "Bytespider", "PerplexityBot")
UA = "ContentGuardian-CLI/1.0 (+https://gexiro.com/en/tools/wordpress-exposure-check)"


def _is_restricted_ip(addr) -> bool:
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped is not None:
            return _is_restricted_ip(addr.ipv4_mapped)
        if addr.sixtofour is not None and _is_restricted_ip(addr.sixtofour):
            return True
        if addr.teredo is not None and any(_is_restricted_ip(part) for part in addr.teredo):
            return True
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
        or not addr.is_global
    )


def validate_url(
    url: str,
    *,
    allow_private: bool = False,
    allowed_private_host: Optional[str] = None,
) -> str:
    parsed = urllib.parse.urlsplit(url)
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme or '<empty>'}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Credentials in URL are not allowed.")
    hostname = parsed.hostname
    if not hostname:
        raise ValueError(f"Invalid URL: {url}")
    port = parsed.port

    private_ok = allow_private and (
        allowed_private_host is None or hostname.lower() == allowed_private_host.lower()
    )

    if not private_ok:
        host_clean = hostname.split("%", 1)[0]
        try:
            literal_ip = ipaddress.ip_address(host_clean)
        except ValueError:
            literal_ip = None

        if literal_ip is not None:
            if _is_restricted_ip(literal_ip):
                raise ValueError(f"Refusing non-public target IP: {hostname}")
        else:
            lookup_port = port or (443 if scheme == "https" else 80)
            try:
                infos = socket.getaddrinfo(hostname, lookup_port, type=socket.SOCK_STREAM)
            except (socket.gaierror, UnicodeError) as exc:
                raise ValueError(f"Could not resolve host '{hostname}': {exc}") from exc
            if not infos:
                raise ValueError(f"Host '{hostname}' resolved to no addresses.")
            for info in infos:
                resolved_raw = info[4][0].split("%", 1)[0]
                resolved_ip = ipaddress.ip_address(resolved_raw)
                if _is_restricted_ip(resolved_ip):
                    raise ValueError(
                        f"Refusing target '{hostname}' resolving to non-public IP: {resolved_raw}"
                    )

    return url


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(
        self,
        *,
        allow_private: bool = False,
        allowed_private_host: Optional[str] = None,
    ) -> None:
        super().__init__()
        self.allow_private = allow_private
        self.allowed_private_host = allowed_private_host
        self.redirect_count = 0

    def _validate_redirect(self, fp, newurl: str) -> None:
        try:
            validate_url(
                newurl,
                allow_private=self.allow_private,
                allowed_private_host=self.allowed_private_host,
            )
        except ValueError as exc:
            if fp is not None:
                fp.close()
            raise urllib.error.URLError(str(exc)) from exc

    def http_error_302(self, req, fp, code, msg, headers):
        if "location" in headers:
            newurl = headers["location"]
        elif "uri" in headers:
            newurl = headers["uri"]
        else:
            return super().http_error_302(req, fp, code, msg, headers)

        target = urllib.parse.urljoin(req.full_url, newurl)
        self.redirect_count += 1
        if self.redirect_count > MAX_REDIRECTS:
            if fp is not None:
                fp.close()
            raise urllib.error.URLError(f"Too many redirects (max {MAX_REDIRECTS})")
        self._validate_redirect(fp, target)
        return super().http_error_302(req, fp, code, msg, headers)

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._validate_redirect(fp, newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def normalize_origin(raw: str) -> str:
    candidate = raw.strip()
    if not candidate:
        raise ValueError("Domain or URL must not be empty.")
    if not candidate.startswith(("http://", "https://")):
        candidate = "https://" + candidate
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid URL: {raw}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("Credentials in URL are not allowed.")
    _ = parsed.port
    return f"{parsed.scheme.lower()}://{parsed.netloc}"


def fetch(
    url: str,
    timeout: float = 6.0,
    *,
    allow_private: bool = False,
    allowed_private_host: Optional[str] = None,
):
    validated = validate_url(
        url,
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    effective_scope = allowed_private_host
    if allow_private and effective_scope is None:
        effective_scope = urllib.parse.urlsplit(validated).hostname
    req = urllib.request.Request(validated, method="GET", headers={"User-Agent": UA})
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _SafeRedirectHandler(
            allow_private=allow_private,
            allowed_private_host=effective_scope,
        ),
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(MAX_BYTES).decode("utf-8", errors="replace")
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, body
    except urllib.error.HTTPError as exc:
        body = exc.read(MAX_BYTES).decode("utf-8", errors="replace")
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        return exc.code, headers, body


def parse_ai_robots(robots_txt: str):
    groups = {}
    current = None
    for raw_line in robots_txt.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, val = (p.strip() for p in line.split(":", 1))
        low = field.lower()
        if low == "user-agent":
            current = val.lower()
            groups.setdefault(current, [])
        elif low == "disallow" and current is not None:
            groups[current].append(val)

    wildcard_blocked = "/" in groups.get("*", [])
    blocked, allowed = [], []
    for bot in AI_BOTS:
        rules = groups.get(bot.lower())
        is_blocked = ("/" in rules) if rules is not None else wildcard_blocked
        (blocked if is_blocked else allowed).append(bot)
    return blocked, allowed


def audit_site(target: str, *, allow_private: bool = False) -> dict:
    origin = normalize_origin(target)
    allowed_private_host = (
        urllib.parse.urlsplit(origin).hostname if allow_private else None
    )
    validate_url(
        origin,
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    exposed_surfaces = 0

    # 1. WordPress REST API posts
    status, headers, body = fetch(
        f"{origin}/wp-json/wp/v2/posts?per_page=3",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    rest = {
        "status": "NOT_DETECTED",
        "http_status": status,
        "total_posts": None,
        "sample_titles": [],
    }
    if status == 200 and body.lstrip().startswith("["):
        try:
            items = json.loads(body)
            if isinstance(items, list):
                total_hdr = headers.get("x-wp-total")
                rest["total_posts"] = (
                    int(total_hdr) if total_hdr and total_hdr.isdigit() else len(items)
                )
                has_full_body = any(
                    isinstance(i, dict)
                    and len(((i.get("content") or {}).get("rendered") or "")) > 240
                    for i in items
                )
                rest["sample_titles"] = [
                    re.sub(r"<[^>]+>", "", ((i.get("title") or {}).get("rendered") or "")).strip()[
                        :80
                    ]
                    for i in items[:2]
                    if isinstance(i, dict)
                ]
                rest["status"] = "EXPOSED" if (has_full_body and items) else "PROTECTED"
                if rest["status"] == "EXPOSED":
                    exposed_surfaces += 1
        except json.JSONDecodeError:
            pass
    elif status in (401, 403):
        rest["status"] = "PROTECTED"

    # 2. WooCommerce Store API
    w_status, w_headers, w_body = fetch(
        f"{origin}/wp-json/wc/store/v1/products?per_page=3",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    woo = {"status": "NOT_DETECTED", "http_status": w_status, "total_products": None}
    if w_status == 200 and w_body.lstrip().startswith("["):
        try:
            items = json.loads(w_body)
            if isinstance(items, list) and items:
                total_hdr = w_headers.get("x-wp-total")
                woo["total_products"] = (
                    int(total_hdr) if total_hdr and total_hdr.isdigit() else len(items)
                )
                woo["status"] = "EXPOSED"
                exposed_surfaces += 1
        except json.JSONDecodeError:
            pass
    elif w_status in (401, 403):
        woo["status"] = "PROTECTED"

    # 3. RSS Feed + TDM Header
    f_status, f_headers, f_body = fetch(
        f"{origin}/feed/",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    tdm_present = headers.get("tdm-reservation") == "1" or f_headers.get("tdm-reservation") == "1"
    rss = {"status": "NOT_DETECTED", "http_status": f_status}
    if f_status == 200 and ("<rss" in f_body or "<feed" in f_body):
        full_rss = "<content:encoded>" in f_body
        rss["status"] = "EXPOSED" if full_rss else "PROTECTED"
        if full_rss:
            exposed_surfaces += 1
    elif f_status in (401, 403, 429):
        rss["status"] = "PROTECTED"

    # 4. robots.txt AI Crawlers
    r_status, _, r_body = fetch(
        f"{origin}/robots.txt",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    robots_found = r_status == 200 and (
        "user-agent" in r_body.lower() or "sitemap" in r_body.lower()
    )
    blocked_bots, allowed_bots = parse_ai_robots(r_body) if robots_found else ([], list(AI_BOTS))
    ai_status = (
        "EXPOSED"
        if len(allowed_bots) == len(AI_BOTS)
        else ("PARTIAL" if allowed_bots else "PROTECTED")
    )
    if ai_status != "PROTECTED":
        exposed_surfaces += 1

    return {
        "origin": origin,
        "exposed_surfaces": exposed_surfaces,
        "tdm_reservation_header": tdm_present,
        "rest_posts": rest,
        "woo_store": woo,
        "rss_feed": rss,
        "ai_robots": {
            "status": ai_status,
            "robots_found": robots_found,
            "blocked": blocked_bots,
            "allowed": allowed_bots,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Content Guardian read-only WordPress/WooCommerce exposure check"
    )
    parser.add_argument("url", help="Target domain or https:// URL")
    parser.add_argument("--json", action="store_true", help="Output raw JSON report")
    parser.add_argument(
        "--allow-private",
        action="store_true",
        help="Allow private, loopback, or non-global target IP addresses",
    )
    args = parser.parse_args()

    try:
        report = audit_site(args.url, allow_private=args.allow_private)
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(
            f"Target: {report['origin']} | Exposed surfaces: "
            f"{report['exposed_surfaces']}/4 | "
            f"TDM-Reservation: {report['tdm_reservation_header']}"
        )
        rest_r = report["rest_posts"]
        woo_r = report["woo_store"]
        rss_r = report["rss_feed"]
        ai_r = report["ai_robots"]
        print(
            f"  REST /wp/v2/posts          : {rest_r['status']} "
            f"(HTTP {rest_r['http_status']}, total={rest_r['total_posts']})"
        )
        print(
            f"  WooCommerce Store API      : {woo_r['status']} "
            f"(HTTP {woo_r['http_status']}, total={woo_r['total_products']})"
        )
        print(f"  RSS /feed/                 : {rss_r['status']} (HTTP {rss_r['http_status']})")
        print(
            f"  AI Crawlers (/robots.txt)  : {ai_r['status']} (allowed={ai_r['allowed']})"
        )

    return 2 if report["exposed_surfaces"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
