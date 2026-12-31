# Content Guardian - WordPress & WooCommerce Anti-Scraping Suite + Exposure CLI

<p>
  <a href="https://github.com/gexiro-global/content-guardian-wp/actions/workflows/ci.yml"><img src="https://github.com/gexiro-global/content-guardian-wp/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://github.com/gexiro-global/content-guardian-wp/actions/workflows/codeql.yml"><img src="https://github.com/gexiro-global/content-guardian-wp/actions/workflows/codeql.yml/badge.svg" alt="CodeQL"></a>
  <a href="https://scorecard.dev/viewer/?uri=github.com/gexiro-global/content-guardian-wp"><img src="https://api.scorecard.dev/projects/github.com/gexiro-global/content-guardian-wp/badge" alt="OpenSSF Scorecard"></a>
  <a href="https://www.bestpractices.dev/projects/18533"><img src="https://www.bestpractices.dev/projects/18533/badge" alt="OpenSSF Best Practices"></a>
  <a href="https://github.com/gexiro-global/content-guardian-wp/releases/tag/v3.3.11"><img src="https://img.shields.io/badge/GitHub_Release-v3.3.11-10B981?style=flat-square&logo=github&logoColor=white" alt="GitHub Release v3.3.11"></a>
  <a href="https://wordpress.org/plugins/gexiro-content-protection/"><img src="https://img.shields.io/badge/WordPress.org-v3.3.11-21759B?style=flat-square&logo=wordpress&logoColor=white" alt="WordPress.org v3.3.11"></a>
  <img src="https://img.shields.io/badge/PHP-7.4%20--%208.4-777BB4?style=flat-square&logo=php&logoColor=white" alt="PHP 7.4 - 8.4">
  <img src="https://img.shields.io/badge/License-GPL--2.0--or--later-10B981?style=flat-square" alt="GPL-2.0-or-later">
</p>

[Security and trust evidence](docs/SECURITY-TRUST.md) documents the project's policies and automated checks. Self-reported [OpenSSF Best Practices (Passing)](https://www.bestpractices.dev/projects/18533) status is not a certification or proof that software is vulnerability-free.

**Content Guardian** (`gexiro-content-protection`) is a lightweight, zero-external-request WordPress & WooCommerce content protection plugin (`GPL-2.0-or-later`), paired here with a **zero-dependency Python 3 read-only CLI auditor** (`cli/wp_exposure_check.py`) to inspect public scraping leaks across:

1. `/wp-json/wp/v2/posts` (+ conditional `/?rest_route=/wp/v2/posts` fallback if `/wp-json/` returns 401/403/404)
2. `/wp-json/wc/store/v1/products` (+ conditional `/?rest_route=` fallback & exact stock-quantity leak heuristic across `add_to_cart.maximum` / `low_stock_remaining`)
3. `/feed/` (full-HTML `<content:encoded>` syndication feeds)
4. `/robots.txt` & `TDM-Reservation: 1` (`GPTBot`, `ClaudeBot`, `CCBot`, `Google-Extended`, `Bytespider`, `PerplexityBot`)


---

## Empirical Baseline (December 2026, 79 Verified WooCommerce Stores)

Passive read-only HTTP GET audit conducted `2026-12-11` across `79` live retail WooCommerce storefronts (`300` candidates probed across UK, US, DACH, and EU; `54,001` combined exposed catalog records):

| Exposure Metric (Read-Only HTTP GET) | Observed Result |
| :--- | :--- |
| Unauthenticated `/wp-json/wc/store/v1/products` returns HTTP `200` | `100.0%` (`79 / 79` stores) |
| Products exposed per store (median / mean / max) | `122` median / `683.6` mean / `8,782` max |
| Catalog prices exposed anonymously | `100.0%` (`79 / 79`) |
| Catalog prices and gallery image URLs exposed | `88.6%` (`70 / 79`) |
| Full `<content:encoded>` HTML articles on `/feed/` | `57.0%` (`45 / 79`) |
| Missing W3C `TDM-Reservation: 1` opt-out header | `100.0%` (`79 / 79`) |
| All 6 checked AI crawlers unblocked in `/robots.txt` | `88.6%` (`70 / 79`; `PerplexityBot` `100.0%`) |

*(WooCommerce includes a native `woocommerce_store_api_rate_limit_options` filter hook, but leaves it disabled by default. All merchant identities are excluded from public telemetry.)*

---

## Honest Threat Model: Browser JS vs. WordPress PHP vs. Cloudflare Edge

No single layer stops every scraper. An accurate operational boundary:

1. **Edge WAF / CDN (e.g., Cloudflare Free, Bot Fight, AI Labyrinth):** Stops volumetric datacenter bursts and known bot networks at the edge before PHP runs. Does not selectively filter WooCommerce Store API product payloads, truncate WordPress `/feed/` full HTML, safeguard Checkout Blocks `Ctrl+V`, or embed provenance watermarks in copy without custom rules.
2. **WordPress PHP Layer (`gexiro-content-protection` Free & Pro):** Free (`v3.3.11`, WordPress `7.2` tested) audits local exposure, sets opt-in `TDM-Reservation: 1` headers + 6-bot AI `robots.txt` rules, and keeps `<input>` / `<textarea>` / `<select>` / WooCommerce Checkout interactive. Pro enforces authenticated-only full REST/RSS/Store API payloads, scraper throttling, and invisible zero-width Unicode watermarking. It complements rather than replaces an edge CDN for massive network DDoS.
3. **Browser JS / CSS Copy Locks Alone:** Useful friction against casual human copy-paste only; automated `curl`, Python, and LLM crawlers bypass browser DOM scripts completely unless server API and crawler controls are paired underneath.
---

## Free Online Exposure Scanners (No Installation Required)

Test any public WordPress or WooCommerce site in 3 seconds across **English**, **Deutsch (DACH)**, and **Polski**:

| Specialized Diagnostic Tool | English | Deutsch | Polski |
| :--- | :--- | :--- | :--- |
| **Full 4-Surface Exposure Check** | [Open EN](https://gexiro.com/en/tools/wordpress-exposure-check) | [Open DE](https://gexiro.com/de/tools/wordpress-exposure-check) | [Open PL](https://gexiro.com/pl/tools/wordpress-exposure-check) |
| **WooCommerce Catalog Scraping Check** | [Open EN](https://gexiro.com/en/tools/woocommerce-scraping-check) | [Open DE](https://gexiro.com/de/tools/woocommerce-scraping-check) | [Open PL](https://gexiro.com/pl/tools/woocommerce-scraping-check) |
| **AI Crawler & robots.txt Opt-Out Check** | [Open EN](https://gexiro.com/en/tools/ai-crawler-robots-check) | [Open DE](https://gexiro.com/de/tools/ai-crawler-robots-check) | [Open PL](https://gexiro.com/pl/tools/ai-crawler-robots-check) |
| **WordPress RSS Feed Leak Check** | [Open EN](https://gexiro.com/en/tools/wordpress-rss-leak-check) | [Open DE](https://gexiro.com/de/tools/wordpress-rss-leak-check) | [Open PL](https://gexiro.com/pl/tools/wordpress-rss-leak-check) |

---

## Quick Start: Read-Only CLI Audit

Requires only Python 3.8+ standard library (zero `pip` packages):

```bash
python3 cli/wp_exposure_check.py https://your-wordpress-site.com
python3 cli/wp_exposure_check.py https://your-woocommerce-store.com --json
python3 cli/wp_exposure_check.py http://127.0.0.1:8080 --allow-private
```

Exit codes: `0` = low exposure, `2` = open scraping surfaces detected, `1` = input/network error.

---

## WordPress Plugin Installation (`v3.3.11`)

Recommended (includes compiled `.mo` translation binaries for DE, PL, ES, FR, IT, JA, NL, PT-BR):

1. Download the `v3.3.11` release build from [GitHub Releases (`v3.3.11`)](https://github.com/gexiro-global/content-guardian-wp/releases/tag/v3.3.11) or [content-guardian-free-latest.zip](https://gexiro.com/content-guardian/content-guardian-free-latest.zip?v=3.3.11) (also available via **Plugins -> Add New** -> [WordPress.org Directory](https://wordpress.org/plugins/gexiro-content-protection/)).
2. Activate and open **Gexiro Content Protection -> Dashboard** to view your zero-external-request **Site Exposure Self-Audit**.

*(The `plugin/` folder in this repository maintains `GPL-2.0-or-later` source parity with the published WordPress.org SVN `v3.3.11` release; compiled binary `.mo` catalogs are excluded from git text history and distributed in the WordPress.org ZIP and GitHub Release archive.)*

---

## Technical Hardening Guides

* [WordPress Security & Anti-Scraping Guides Hub](https://gexiro.com/en/guides) ([DE](https://gexiro.com/de/guides) · [PL](https://gexiro.com/pl/guides))
* [How to Block AI Crawlers & Content Scrapers in WordPress](https://gexiro.com/en/guides/block-ai-crawlers-wordpress)
* [How to Stop WordPress REST API Scraping (/wp-json/wp/v2/posts Leak)](https://gexiro.com/en/guides/wordpress-rest-api-posts-leak)
* [How to Protect WooCommerce Product Catalogs Without Breaking Checkout](https://gexiro.com/en/guides/protect-woocommerce-products-from-scraping)
* [How to Stop WordPress RSS Feed Autoblog Copying](https://gexiro.com/en/guides/stop-wordpress-rss-content-scraping)

---

## Free Edition vs. Content Guardian Pro

| Capability | Free Edition (`GPL-2.0-or-later`, `$0`) | Content Guardian Pro (`$29.25/yr` w/ `LAUNCH25`) |
| :--- | :--- | :--- |
| Right-click, selection & clipboard shield (form/checkout-safe) | Included | Included + Anti-clone DOM shield |
| Zero-external-request local REST / Woo / RSS Exposure Self-Audit | Diagnostic & passive probe counter | Full automated endpoint filtering |
| Anonymous `/wp-json/wp/v2/posts` & WooCommerce excerpt truncation | Audit only | Automatic (keeps Gutenberg & Checkout intact) |
| W3C `TDM-Reservation: 1` & AI crawler controls | Opt-in `TDM-Reservation: 1` header & virtual `robots.txt` rules for top 6 AI crawlers | Automatic HTTP + `X-Robots-Tag: noai, noimageai` + `/.well-known/tdmrep.json` + rate-limiting |
| Invisible Unicode provenance watermark & leak decoder | - | Included + scraper IP rate-limiting |

Upgrade & Live WP-Admin Sandbox: [gexiro.com/en/products/content-guardian-pro](https://gexiro.com/en/products/content-guardian-pro) (code **`LAUNCH25`** takes 25% off first year, `14-day` money-back guarantee).

---

Licensed under the [GNU General Public License v2.0 or later](LICENSE). Published by [Gexiro Global Enterprises Ltd](https://gexiro.com).
