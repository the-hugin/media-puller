# Media Puller

## Purpose

- Agent-first CLI for downloading public or explicitly authorized media.
- Keep platform authentication user-managed and outside Git.
- Store only media in the requested output directory; logs, manifests, sessions,
  and resumable state belong under the local state directory.

## Engineering rules

- Python 3.11+ and the standard library are the default runtime.
- External downloaders are optional backends and must be invoked with argument
  arrays, bounded timeouts, truthful exit handling, and redacted logs.
- Permanent HTTP 401/403 errors are never retried blindly.
- Downloads are written to `.part` files and promoted atomically after basic
  validation.
- Never print or commit cookies, Telegram sessions, passwords, tokens, signed
  URL query strings, or browser profile data.
- Keep one active Telegram consumer per tdl storage/namespace.
- Tests must not require network access or real user sessions.

## Verification

- `py -3 -m unittest discover -s tests -t . -v`
- `py -3 -m compileall -q src tests`
- `media-puller.ps1 doctor --json`
- `media-puller.ps1 probe <URL> --json`
