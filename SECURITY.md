# Security Policy

## Supported Versions

| Component | Version | Supported |
| :--- | :--- | :--- |
| WordPress plugin (`plugin/`) | `3.3.x` | Yes |
| Exposure check CLI (`cli/`) | `1.0` (`3.3.x` repo) | Yes |

## Reporting a Vulnerability

Please report security issues privately by emailing `security@gexiro.com` with:

- Affected component (`plugin/` or `cli/`) and version.
- Steps to reproduce or a minimal proof of concept.
- Expected impact.

Do not open public GitHub issues for unpatched vulnerabilities.

## Scope & Threat Model

- `plugin/` mirrors the published WordPress.org SVN release (`v3.3.11`) and runs only inside WordPress/WooCommerce installations.
- `cli/wp_exposure_check.py` is a read-only CLI auditor that issues HTTP GET requests against four public endpoints. By default, it disables ambient environment proxies (`ProxyHandler({})`) and rejects URLs containing credentials, non-`http`/`https` schemes, non-global/private/loopback/link-local/multicast/reserved IP targets (including DNS resolution and IPv4-mapped/6to4/Teredo IPv6 addresses), unsafe redirects, and more than 5 redirect hops. Pass `--allow-private` only when intentionally auditing local or RFC 1918 staging targets; even with `--allow-private`, redirects are scoped to the initial target host and cannot pivot to arbitrary private or metadata IPs. Validation relies on stdlib `urllib` pre-connect resolution without custom socket IP pinning against sub-second DNS rebinding.
