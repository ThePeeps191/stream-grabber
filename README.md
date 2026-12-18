# Stream Grabber

An agent skill for downloading videos from streaming/embed pages — including ad-infested, popup-heavy "sketchy" sites — into a local MP4, without clicking bait or running anything from the site.

The core idea: **treat the page as data, not as a UI.** Read the HTML/JS, watch the network in a hardened throwaway browser, call the API the player calls, extract the manifest, download with yt-dlp/ffmpeg, verify.

## What's in here

| File | Purpose |
| --- | --- |
| `SKILL.md` | The skill itself (frontmatter + full workflow) |
| `scripts/net_probe.py` | Disposable Playwright probe: blocks ad hosts, closes popups, refuses downloads, captures API/media URLs, saves manifests |
| `references/safety.md` | Threat model and browser hardening checklist |
| `references/patterns.md` | Real-world patterns: API discovery, encrypted payloads, Cloudflare, SRT → offline player |

## Install as a skill

- **opencode / Claude-style skills:** copy this folder into your skills directory (e.g. `~/.config/opencode/skills/stream-grabber/` or `.opencode/skills/stream-grabber/`).
- **Agents that read repos directly:** point the agent at `SKILL.md` when a user gives a streaming page URL and asks for the video.

## Requirements

- `yt-dlp` and `ffmpeg`/`ffprobe` on `PATH`
- Python 3.9+ with `playwright` and a Chromium install (`playwright install chromium`)
- `curl` and `node` for static recon / running site modules

## Use responsibly

Only download content you have the right to download (your own uploads, public-domain or openly licensed material, authorized streams). The skill contains no DRM circumvention — encrypted DRM streams are out of scope.
