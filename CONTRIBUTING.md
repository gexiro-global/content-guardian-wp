# Contributing

Contributions to the read-only Python CLI auditor (`cli/wp_exposure_check.py`), tests (`tests/`), and documentation are welcome via GitHub pull requests.

## Parity and Scope Rules

1. Keep `plugin/` strictly identical to the published WordPress.org SVN release (`v3.3.8`) unless a plugin release is explicitly in scope.
2. Keep `cli/wp_exposure_check.py` zero-dependency (Python 3.10+ standard library only) and fail-closed against SSRF, unsafe redirects, and ambient environment proxy leakage.
3. Add regression tests in `tests/` using offline stubs or synthetic responses; do not probe third-party sites from CI.

## Local Checks

```bash
ruff check cli tests
pytest -v
find plugin -type f -name '*.php' -print0 | xargs -0 -n1 php -l
```

Security vulnerabilities must be reported privately as described in [SECURITY.md](SECURITY.md).
