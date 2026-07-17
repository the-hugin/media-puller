# Agent Media Puller

[![CI](https://github.com/the-hugin/media-puller/actions/workflows/ci.yml/badge.svg)](https://github.com/the-hugin/media-puller/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![GitHub release](https://img.shields.io/github/v/release/the-hugin/media-puller)](https://github.com/the-hugin/media-puller/releases)

Agent-first CLI for bounded, resumable media acquisition from Telegram,
Instagram, Reddit, and explicit direct-media manifests.

Media Puller wraps established downloaders behind one predictable JSON
interface. It keeps authentication and job state outside media folders, applies
item/byte/time limits, stops on permanent access failures, and verifies the
result before reporting success.

> Use Media Puller only for public media or sources you are authorized to
> access. You are responsible for platform terms, copyright, privacy, and local
> law.

## Why Media Puller

- **Agent-ready contract** — versioned JSON envelopes, stable error codes, and
  truthful process exit codes.
- **Bounded execution** — item, byte, concurrency, and timeout controls.
- **Private local state** — sessions, logs, resume data, archives, and receipts
  stay outside the output directory and Git.
- **Integrity gates** — configured backend versions and SHA256 values are
  checked before execution.
- **Resume and auditability** — persistent jobs, progress inspection, resume,
  and atomic receipts.
- **Verified output** — media signatures, `ffprobe`, optional deep decode, and
  SHA256 inventories.
- **Media-only destinations** — metadata, captions, logs, and auth artifacts are
  kept out of download folders.

## Supported acquisition routes

| Source | Default backend | Coverage | Authentication model |
| --- | --- | --- | --- |
| Telegram | [`tdl`](https://github.com/iyear/tdl) | Public or joined chats, channels, and message links | User-managed Telegram Desktop session import |
| Instagram | [`Instaloader`](https://instaloader.github.io/) | Profile posts, reels, IGTV, profile image; optional stories/highlights | Anonymous first or an explicit user-managed session |
| Reddit | Managed-browser discovery + direct manifest | Posts, galleries, images, and muxed video/audio | Public discovery; no cookie export |
| Reddit, opt-in | [`gallery-dl`](https://github.com/mikf/gallery-dl) | Profile/post downloads where anonymous API access works | Anonymous source access |
| Direct media | Built-in manifest downloader | Public image/video URLs and explicit video+audio mux items | No private-network targets or embedded URL credentials |

`yt-dlp`, `aria2c`, and `streamlink` are detected by `doctor`. In v0.1 they are
not active acquisition adapters. The isolated runtime installs `yt-dlp` for
future extraction routes.

## Requirements

- Python 3.11 or newer.
- `ffmpeg` and `ffprobe` on `PATH` for video verification and muxing.
- `tdl` 0.20.3 for Telegram downloads.
- A regular Telegram Desktop installation for session import when Telegram
  authorization is required.

## Installation

Clone the repository and install the orchestration CLI:

```bash
git clone https://github.com/the-hugin/media-puller.git
cd media-puller
python -m pip install .
media-puller --version
```

Release assets also contain a wheel and source distribution with checksums.

### Isolated downloader runtime

The setup script installs pinned Python downloaders into a user-local virtual
environment and writes their paths to the private global config.

Windows with Telegram support:

```powershell
py -3 scripts\setup_runtime.py `
  --tdl-path D:\Tools\tdl\tdl.exe `
  --tdl-version 0.20.3
```

Linux or macOS without a configured `tdl` binary:

```bash
python scripts/setup_runtime.py
```

Default private locations:

| Platform | Config | State and runtime |
| --- | --- | --- |
| Windows | `%LOCALAPPDATA%\media-puller\config.json` | `%LOCALAPPDATA%\media-puller` |
| Linux/macOS | `~/.config/media-puller/config.json` | `~/.local/state/media-puller` |

Configuration precedence is:

1. `--config`
2. `MEDIA_PULLER_CONFIG`
3. global user config
4. ignored repository-local `.media-puller.local.json`

See [`config.example.json`](config.example.json) for the complete schema.

## Quick start

Inspect the local runtime and determine the route for a URL:

```bash
media-puller doctor --json
media-puller probe https://t.me/example --json
```

Preview the exact bounded command without creating a job or output directory:

```bash
media-puller pull https://t.me/example \
  --output ./downloads/telegram \
  --max-items 100 \
  --max-bytes 1073741824 \
  --timeout 3600 \
  --dry-run \
  --json
```

Run the pull, inspect progress, and verify the output:

```bash
media-puller pull https://t.me/example \
  --output ./downloads/telegram \
  --max-items 100 \
  --max-bytes 1073741824 \
  --timeout 3600 \
  --json

media-puller status <job-id> --json
media-puller verify ./downloads/telegram --deep --hashes --json
```

Resume an interrupted job:

```bash
media-puller resume <job-id> --json
```

On Windows, commands can also be run from the checkout through
`media-puller.ps1`:

```powershell
.\media-puller.ps1 doctor --json
```

## Telegram authorization

Run session import only when `probe` or `pull` returns `AUTH_REQUIRED`:

```bash
media-puller auth telegram --from-desktop
```

`tdl` may ask whether to log out the existing Telegram Desktop session. Keep
the desktop session logged in unless you intentionally want to replace it.
Passwords, 2FA values, cookies, and raw session material must remain outside
prompts, logs, receipts, and Git.

## Instagram notes

Instagram profile downloads use Instaloader. Anonymous requests may receive a
terminal `BLOCKED_403`; the CLI stops instead of retrying indefinitely. An
explicit user-managed Instaloader session can be supplied through `--login` and
`--sessionfile`.

Instaloader cannot enforce an exact item count for a complete profile pull, so
the Instagram adapter rejects `--max-items`. Use byte and time limits for that
route.

## Reddit and direct manifests

Reddit frequently blocks anonymous API clients. The default route is:

1. Discover visible public media in a managed browser.
2. Create a local manifest without exporting browser cookies.
3. Download the manifest with explicit limits.
4. Verify the output.

Minimal manifest:

```json
{
  "version": 1,
  "source": "https://www.reddit.com/user/example/",
  "items": [
    {
      "kind": "file",
      "filename": "post-001.jpg",
      "url": "https://i.redd.it/example.jpg",
      "sha256": "optional-64-character-sha256"
    },
    {
      "kind": "mux",
      "filename": "post-002.mp4",
      "video_url": "https://v.redd.it/example/DASH_1080.mp4",
      "audio_url": "https://v.redd.it/example/DASH_AUDIO_128.mp4"
    }
  ]
}
```

Run it with:

```bash
media-puller pull-manifest manifest.json \
  --output ./downloads/reddit \
  --max-items 100 \
  --max-bytes 1073741824 \
  --timeout 3600 \
  --json
```

Direct downloads are atomic, reject private-network destinations and embedded
URL credentials, validate media signatures, and use `ffmpeg` only for explicit
`mux` items. Short-lived or signed URLs belong in local state and should never
be committed.

## JSON contract

Every CLI response uses the same top-level envelope:

```json
{
  "schema_version": 1,
  "ok": true,
  "command": "doctor",
  "data": {}
}
```

Failures replace `data` with a structured `error` and return a non-zero process
exit code:

```json
{
  "schema_version": 1,
  "ok": false,
  "command": "pull",
  "error": {
    "code": "BLOCKED_403",
    "message": "Backend was blocked by the source.",
    "retryable": false
  }
}
```

Agents should branch on `schema_version`, process exit code, and `error.code`.
Human-readable error text is informational.

## State, receipts, and privacy

Each real pull creates a private job containing:

- job metadata and status in SQLite;
- a backend log with sensitive flags and URL queries redacted;
- backend-specific resume state;
- an atomic `receipt.json` on success or failure.

Receipts include source, backend, tool versions and hashes, limits, timings,
transfer counts, bytes, and verification summaries. Login values, session
paths, cookies, tokens, and signed URL queries are excluded.

The destination contains media files only.

## Agent and Codex integration

The repository includes a lightweight Codex Skill at
[`skills/media-puller`](skills/media-puller/SKILL.md). Keep this directory as
the single source of truth and connect it globally with a symlink or junction:

```powershell
New-Item -ItemType Junction `
  -Path "$HOME\.agents\skills\media-puller" `
  -Target "D:\path\to\media-puller\skills\media-puller"
```

The Skill makes agents follow the safe sequence:

```text
doctor -> probe -> dry-run -> pull/resume -> verify
```

An MCP server is intentionally outside v0.1. The local CLI plus Skill has lower
overhead and is easier to audit. MCP becomes useful for a remote multi-user
service or long-lived remote job streaming.

## Architecture

```mermaid
flowchart LR
    A["URL or manifest"] --> B["Probe and route"]
    B --> C["Bounded backend plan"]
    C --> D["tdl / Instaloader / gallery-dl / direct"]
    D --> E["Media verification"]
    E --> F["Media-only output"]
    C -.-> G["Private job state"]
    D -.-> G
    E -.-> G
    G --> H["Status, resume, receipt"]
```

## Safety boundaries

- Public or owner-authorized sources only.
- No automatic browser-cookie extraction.
- No passwords, tokens, cookies, 2FA values, or raw sessions in Git.
- Permanent 401/403 failures stop immediately.
- Configured binary SHA256 and version mismatches block execution.
- Direct manifests reject URL credentials, path traversal, duplicate Windows
  filenames, unsupported extensions, and private-network targets.
- Backend auto-update is outside the runtime setup flow; versions are pinned.
- Pushes, releases, dependency upgrades, and credential changes remain explicit
  operator actions.

## Known limitations

- Source platforms can change endpoints, rate limits, and access rules without
  notice.
- Anonymous Instagram and Reddit access may return 403 even for public pages.
- Managed-browser discovery reflects media visible to the current browser
  session; deleted, hidden, private, or unavailable historical posts cannot be
  guaranteed.
- Telegram access is limited to chats available to the imported user session.
- v0.1 is a local single-operator tool. It does not provide a daemon, queue
  server, web UI, or MCP transport.

## Development

```powershell
py -3 -m pip install -e . ruff==0.15.9 build==1.5.0
py -3 -m ruff check src tests scripts
py -3 -m compileall -q src tests scripts
py -3 -m unittest discover -v
py -3 -m build
py -3 scripts\write_checksums.py dist
```

The default test suite is offline. A public direct-media smoke test is opt-in:

```powershell
$env:MEDIA_PULLER_LIVE_MEDIA_URL = "https://public.example/media.jpg"
$env:MEDIA_PULLER_LIVE_FILENAME = "smoke.jpg"
py -3 -m unittest -v tests.test_live_smoke
```

GitHub Actions runs lint, compilation, unit tests, and the installed CLI smoke
on Windows and Linux. Tags matching `v*` build a wheel and source distribution,
write `SHA256SUMS`, validate the installed wheel, and create a GitHub Release.

## License

[MIT](LICENSE)
