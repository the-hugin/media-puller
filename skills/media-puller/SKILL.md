---
name: media-puller
description: Operate the agent-media-puller CLI for bounded media acquisition, resume, status, and verification from Telegram, Instagram, Reddit browser manifests, and public direct-media manifests. Use when an agent must download or verify public or owner-authorized media while keeping authentication, job state, logs, and receipts outside media output folders.
---

# Media Puller

Use the repository-owned CLI through this skill. The skill directory is
`<repo>/skills/media-puller`; the repository root is two directories above it.

## Workflow

1. Run `media-puller --version` and `media-puller doctor --json`.
2. Run `media-puller probe <url> --json` and follow its reported route.
3. Run `media-puller pull <url> --output <dir> --dry-run --json` before a backend pull.
4. Keep explicit `--max-items`, `--max-bytes`, and `--timeout` bounds when the user sets them.
5. Run the real pull only for public or owner-authorized sources.
6. Use `media-puller status <job-id> --json` or `resume <job-id> --json` for interrupted work.
7. Finish with `media-puller verify <output> --deep --hashes --json` when integrity matters.

On Windows, invoke `<repo>\media-puller.ps1`. On other platforms or in an
installed environment, invoke `media-puller`.

## Routing

- Telegram uses `tdl`; run interactive `auth telegram --from-desktop` only after
  `AUTH_REQUIRED`. Preserve the user's Telegram Desktop session.
- Instagram uses the configured isolated Instaloader runtime. Anonymous 403 is
  a terminal result for that attempt.
- Reddit defaults to managed-browser discovery plus `pull-manifest`. Use
  `gallery-dl` only with explicit `--backend gallery-dl` after coverage is suitable.
- Public direct URLs use `pull-manifest`; signed query strings stay in local state.

## Safety

- Prefer `--json`; treat `schema_version`, exit code, and structured error code as
  the agent contract.
- Never copy passwords, cookies, tokens, signed URLs, or raw sessions into prompts,
  logs, manifests committed to Git, or receipts.
- Do not retry permanent 401/403 failures blindly. Switch to managed-browser
  discovery without cookie export when `fallback` says `pull-manifest`.
- Keep the output directory media-only. Jobs, logs, auth, archives, and receipts
  belong under the configured local state directory.
- Do not install or upgrade dependencies unless the user authorized it. Use
  `scripts/setup_runtime.py` from the repository for a pinned isolated runtime.
- Do not push, publish, deploy, or change credentials without explicit approval.
