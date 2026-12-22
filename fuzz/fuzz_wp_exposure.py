"""Fuzzing harness for offline URL, IP, and robots.txt parsing."""

from __future__ import annotations

import ipaddress
import sys
import urllib.parse

from wp_exposure_check import _is_restricted_ip, normalize_origin, parse_ai_robots, validate_url


def fuzz_one_input(data: bytes) -> None:
    """Exercise URL normalization, robots.txt parsing, and offline IP validation."""
    text = data.decode("utf-8", errors="replace")
    parse_ai_robots(text)
    try:
        normalize_origin(text)
    except ValueError:
        pass

    candidate = text.strip().strip("[]").split("%", 1)[0]
    try:
        addr = ipaddress.ip_address(candidate)
    except ValueError:
        addr = None

    if addr is not None:
        _is_restricted_ip(addr)
        host = f"[{addr}]" if addr.version == 6 else str(addr)
        try:
            validate_url(f"https://{host}/wp-json/")
        except ValueError:
            pass

    parsed = urllib.parse.urlsplit(text)
    if (
        parsed.scheme.lower() not in ("http", "https")
        or parsed.username is not None
        or parsed.password is not None
        or not parsed.hostname
    ):
        try:
            validate_url(text)
        except ValueError:
            pass


def main() -> None:  # pragma: no cover
    import atheris

    atheris.Setup(sys.argv, fuzz_one_input)
    atheris.Fuzz()


if __name__ == "__main__":  # pragma: no cover
    main()
