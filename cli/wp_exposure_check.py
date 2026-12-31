#!/usr/bin/env python3
"""
Content Guardian - Read-Only WordPress & WooCommerce Exposure CLI Auditor
Zero external dependencies (Python 3 stdlib only).

Checks four public read-only endpoints using HTTP GET:
  1. /wp-json/wp/v2/posts?per_page=3 (with conditional /?rest_route= fallback)
  2. /wp-json/wc/store/v1/products?per_page=5 (+ stock-quantity leak heuristic)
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
import math
import re
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

MAX_BYTES = 262144
MAX_REDIRECTS = 5
SCAN_DEADLINE_SECONDS = 20.0
FALLBACK_MIN_BUDGET_SECONDS = 1.5
AI_BOTS = ("GPTBot", "ClaudeBot", "CCBot", "Google-Extended", "Bytespider", "PerplexityBot")
ROUND_PURCHASE_CAPS = frozenset({1, 2, 3, 4, 5, 6, 10, 12, 15, 20, 24, 25, 30, 50, 100})
UA = "ContentGuardian-CLI/1.0 (+https://gexiro.com/en/tools/wordpress-exposure-check)"

_DELIVERY_RANGE_RE = re.compile(r"\d+\s*[-\u2013]\s*\d+")
_DELIVERY_UNIT_RE = re.compile(
    r"\b\d+\s*(?:days?|business\s+days?|hours?|weeks?|tage[n]?|werktag(?:e|en)?|"
    r"stunden|wochen|dni|godzin|jours?|semaines?|d[i\u00ed]as)\b",
    re.IGNORECASE,
)
_STOCK_TEXT_RE = re.compile(
    r"(?:^|\b)(?:only\s+|nur\s+noch\s+|tylko\s+|plus\s+que\s+|solo\s+|nog\s+maar\s+)?"
    r"(\d{1,6})\s*(?:left\s+in\s+stock|in\s+stock|available|remaining|vorr\u00e4tig|"
    r"auf\s+lager|verf\u00fcgbar|w\s+magazynie|dost\u0119pn\w*|en\s+stock|"
    r"disponibles?|op\s+voorraad)\b",
    re.IGNORECASE,
)
_STANDALONE_INT_RE = re.compile(r"(?<!\d)\d+(?!\d)")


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
    expect_json: bool = False,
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
            headers = {k.lower(): v for k, v in resp.headers.items()}
            if expect_json and headers.get("content-type", "").lower().startswith("text/html"):
                return resp.status, headers, ""
            body = resp.read(MAX_BYTES).decode("utf-8", errors="replace")
            return resp.status, headers, body
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()} if exc.headers else {}
        if expect_json and headers.get("content-type", "").lower().startswith("text/html"):
            exc.close()
            return exc.code, headers, ""
        body = exc.read(MAX_BYTES).decode("utf-8", errors="replace")
        return exc.code, headers, body


def _is_real_number(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_wp_rest_no_route(status: int, body: str) -> bool:
    if status != 404 or not body.lstrip().startswith("{"):
        return False
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return False
    return isinstance(data, dict) and data.get("code") == "rest_no_route"


def _should_try_rest_route_fallback(status: int, body: str) -> bool:
    return status in (401, 403, 404, 405, 410) and not _is_wp_rest_no_route(status, body)


def _parse_json_list(status: int, body: str) -> Optional[list]:
    if status != 200 or not body.lstrip().startswith("["):
        return None
    try:
        items = json.loads(body)
    except json.JSONDecodeError:
        return None
    return items if isinstance(items, list) else None


def analyze_wc_stock_exposure(items: list) -> dict:
    valid_products = [
        p
        for p in items
        if isinstance(p, dict)
        and isinstance(p.get("id"), int)
        and not isinstance(p.get("id"), bool)
        and any(isinstance(p.get(k), dict) for k in ("add_to_cart", "stock_availability", "prices"))
    ]

    low_stock_hits = 0
    text_stock_hits = 0
    finite_maxima: list = []
    unbounded_count = 0

    for p in valid_products:
        lsr = p.get("low_stock_remaining")
        if _is_real_number(lsr) and lsr >= 0:
            low_stock_hits += 1

        eligible_finite_max: Optional[float] = None
        atc = p.get("add_to_cart")
        if (
            p.get("is_in_stock") is True
            and p.get("is_on_backorder") is not True
            and p.get("type") not in ("external", "grouped")
            and isinstance(atc, dict)
        ):
            maximum = atc.get("maximum")
            if (
                _is_real_number(maximum)
                and maximum > 0
                and not (p.get("sold_individually") is True and maximum == 1)
            ):
                mult_val = atc.get("multiple_of")
                min_val = atc.get("minimum")
                step = mult_val if (_is_real_number(mult_val) and mult_val > 0) else 1
                min_q = min_val if (_is_real_number(min_val) and min_val > 0) else 1
                unbounded = max(min_q, math.floor(9999 / step) * step)
                if maximum < unbounded and maximum < 9999:
                    eligible_finite_max = maximum
                    finite_maxima.append(maximum)
                else:
                    unbounded_count += 1

        sa = p.get("stock_availability")
        if isinstance(sa, dict) and sa.get("class") in ("in-stock", "available-on-backorder", ""):
            raw_text = sa.get("text")
            if isinstance(raw_text, str) and raw_text.strip():
                cleaned = _DELIVERY_RANGE_RE.sub("", raw_text.strip())
                cleaned = _DELIVERY_UNIT_RE.sub("", cleaned)
                cross_match = False
                if eligible_finite_max is not None and eligible_finite_max == int(
                    eligible_finite_max
                ):
                    target_str = str(int(eligible_finite_max))
                    cross_match = target_str in _STANDALONE_INT_RE.findall(cleaned)
                if cross_match or _STOCK_TEXT_RE.search(cleaned):
                    text_stock_hits += 1

    distinct = sorted(set(finite_maxima))
    if (
        low_stock_hits > 0
        or text_stock_hits > 0
        or len(distinct) >= 2
        or (len(finite_maxima) >= 1 and unbounded_count >= 1)
    ):
        level = "confirmed"
    elif len(finite_maxima) >= 1 and len(distinct) == 1 and unbounded_count == 0:
        only_val = finite_maxima[0]
        is_round_cap = (
            only_val == int(only_val) and int(only_val) in ROUND_PURCHASE_CAPS and only_val != 1
        )
        if len(finite_maxima) >= 2 and is_round_cap:
            level = "possible_purchase_cap"
        else:
            level = "probable"
    else:
        level = "none"

    return {
        "level": level,
        "sampled_products": len(valid_products),
        "finite_max_count": len(finite_maxima),
        "distinct_finite_maxima": distinct,
        "low_stock_exposed": low_stock_hits > 0,
        "text_stock_exposed": text_stock_hits > 0,
    }


def _budget_timeout(deadline: float, cap: float = 6.0) -> float:
    return max(1.0, min(cap, deadline - time.monotonic()))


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


def _probe_with_rest_route_fallback(
    origin: str,
    primary_path: str,
    fallback_path: str,
    *,
    allow_private: bool,
    allowed_private_host: Optional[str],
    deadline: float,
):
    status, headers, body = fetch(
        f"{origin}{primary_path}",
        timeout=_budget_timeout(deadline),
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
        expect_json=True,
    )
    all_headers = [headers]
    endpoint_used = primary_path.split("?", 1)[0]
    fallback_triggered = False

    if (
        _should_try_rest_route_fallback(status, body)
        and (deadline - time.monotonic()) >= FALLBACK_MIN_BUDGET_SECONDS
    ):
        fallback_triggered = True
        # Anchor fallback strictly to initial validated origin, never post-redirect URLs.
        fb_status, fb_headers, fb_body = fetch(
            f"{origin}{fallback_path}",
            timeout=_budget_timeout(deadline),
            allow_private=allow_private,
            allowed_private_host=allowed_private_host,
            expect_json=True,
        )
        all_headers.append(fb_headers)
        fb_items = _parse_json_list(fb_status, fb_body)
        if fb_items is not None or (status not in (401, 403) and fb_status in (401, 403)):
            status, headers, body = fb_status, fb_headers, fb_body
            endpoint_used = fallback_path.split("&", 1)[0]

    return status, headers, body, all_headers, endpoint_used, fallback_triggered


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
    deadline = time.monotonic() + SCAN_DEADLINE_SECONDS
    exposed_surfaces = 0
    collected_headers = []

    # 1. WordPress REST API posts (+ conditional /?rest_route= fallback)
    status, headers, body, r_hdrs, r_endpoint, r_fallback = _probe_with_rest_route_fallback(
        origin,
        "/wp-json/wp/v2/posts?per_page=3",
        "/?rest_route=/wp/v2/posts&per_page=3",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
        deadline=deadline,
    )
    collected_headers.extend(r_hdrs)
    rest = {
        "status": "NOT_DETECTED",
        "http_status": status,
        "total_posts": None,
        "sample_titles": [],
        "endpoint_used": r_endpoint,
        "rest_route_fallback_triggered": r_fallback,
    }
    items = _parse_json_list(status, body)
    if items is not None:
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
            re.sub(r"<[^>]+>", "", ((i.get("title") or {}).get("rendered") or "")).strip()[:80]
            for i in items[:2]
            if isinstance(i, dict)
        ]
        rest["status"] = "EXPOSED" if (has_full_body and items) else "PROTECTED"
        if rest["status"] == "EXPOSED":
            exposed_surfaces += 1
    elif status in (401, 403):
        rest["status"] = "PROTECTED"

    # 2. WooCommerce Store API (+ conditional /?rest_route= fallback & stock leak heuristic)
    w_status, w_headers, w_body, w_hdrs, w_endpoint, w_fallback = _probe_with_rest_route_fallback(
        origin,
        "/wp-json/wc/store/v1/products?per_page=5",
        "/?rest_route=/wc/store/v1/products&per_page=5",
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
        deadline=deadline,
    )
    collected_headers.extend(w_hdrs)
    woo = {
        "status": "NOT_DETECTED",
        "http_status": w_status,
        "total_products": None,
        "endpoint_used": w_endpoint,
        "rest_route_fallback_triggered": w_fallback,
        "stock_exposure": analyze_wc_stock_exposure([]),
    }
    w_items = _parse_json_list(w_status, w_body)
    if w_items is not None and w_items:
        total_hdr = w_headers.get("x-wp-total")
        woo["total_products"] = (
            int(total_hdr) if total_hdr and total_hdr.isdigit() else len(w_items)
        )
        woo["status"] = "EXPOSED"
        woo["stock_exposure"] = analyze_wc_stock_exposure(w_items)
        exposed_surfaces += 1
    elif w_status in (401, 403):
        woo["status"] = "PROTECTED"

    # 3. RSS Feed + TDM Header
    f_status, f_headers, f_body = fetch(
        f"{origin}/feed/",
        timeout=_budget_timeout(deadline),
        allow_private=allow_private,
        allowed_private_host=allowed_private_host,
    )
    collected_headers.append(f_headers)
    tdm_present = any(h.get("tdm-reservation") == "1" for h in collected_headers)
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
        timeout=_budget_timeout(deadline),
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
            f"(HTTP {rest_r['http_status']}, total={rest_r['total_posts']}, "
            f"via={rest_r['endpoint_used']})"
        )
        stock_level = (woo_r.get("stock_exposure") or {}).get("level", "none")
        stock_note = (
            f", stock_exposure={stock_level}" if stock_level in ("confirmed", "probable") else ""
        )
        print(
            f"  WooCommerce Store API      : {woo_r['status']} "
            f"(HTTP {woo_r['http_status']}, total={woo_r['total_products']}, "
            f"via={woo_r['endpoint_used']}{stock_note})"
        )
        print(f"  RSS /feed/                 : {rss_r['status']} (HTTP {rss_r['http_status']})")
        print(
            f"  AI Crawlers (/robots.txt)  : {ai_r['status']} (allowed={ai_r['allowed']})"
        )

    return 2 if report["exposed_surfaces"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
