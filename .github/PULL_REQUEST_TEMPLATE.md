## Summary

Describe the change and why it is needed.

## Verification

- [ ] `ruff check cli tests fuzz`
- [ ] `pytest -v`
- [ ] WordPress PHP syntax checks pass (`php -l`) and `plugin/` matches the WordPress.org release tag unless intentionally releasing a new plugin version.

## Security Boundary

- [ ] Exposure CLI checks remain read-only against authorized or synthetic targets.
- [ ] No secret or private identifier appears in the diff.
