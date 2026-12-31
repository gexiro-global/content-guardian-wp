# Threat model

`content-guardian-wp` has two distinct trust boundaries:

1. **WordPress & WooCommerce plugin (`plugin/`):** Preserves bit-for-bit parity with the published WordPress.org SVN `v3.3.11` release (`GPL-2.0-or-later`). Browser-side JS/CSS protections deter casual copy/paste scraping, while unauthenticated server-side HTTP endpoints (`/wp-json/wp/v2/posts`, `/wp-json/wc/store/v1/products`, `/feed/`, `/robots.txt`) remain readable unless restricted at WordPress PHP, Nginx/OpenLiteSpeed, or edge WAF layers.
2. **Read-only CLI auditor (`cli/wp_exposure_check.py`):** Processes operator-supplied target URLs and untrusted HTTP responses (including HTTP redirects and headers). Primary risks include SSRF toward loopback, link-local metadata (`169.254.169.254`), or RFC 1918 networks, ambient proxy inheritance (`HTTP_PROXY`/`HTTPS_PROXY`), redirect pivoting, malformed IDNA hostnames, and response size exhaustion.

Mitigations in `cli/wp_exposure_check.py`: standard-library-only execution, explicit `ProxyHandler({})`, strict `http`/`https` scheme enforcement without embedded credentials, rejection of private/reserved/IPv4-mapped/6to4/Teredo DNS resolution targets by default, initial-host redirect pinning under `--allow-private`, a 5-hop redirect cap, bounded response reads, and offline pytest unit coverage. Out of scope: sub-second DNS rebinding TOCTOU between pre-connect resolution in `urllib` and OS socket connect.
