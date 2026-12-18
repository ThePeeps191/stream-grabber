---
name: stream-grabber
description: Download videos from streaming, embed, and "sketchy" web pages into a local MP4 without getting hit by popups, fake download buttons, or malware. Use when the user provides a page URL (movie, show, episode, embed, or player link) and wants the video saved to disk, usually at the best/1080p quality, with optional subtitles. Covers safe browser recon, network/API discovery, stream URL extraction, yt-dlp/ffmpeg downloading, and verification.
---

# Stream Grabber

Get the video the page actually plays onto local disk, without touching the page's bait. Streaming pages are usually 90% ad noise and 10% real player: fake Download buttons, redirect popups, injected scripts, and "your player is outdated" installers. The real stream is almost always either sitting in the HTML, returned by a JSON API, or handed to a player library at runtime.

## Non-negotiable safety rules

1. **Never click buttons on the page.** No "Download", "Play", "Continue", "Allow notifications", or fake player overlays. If playback must be triggered, call `video.play()` from the console or click only the real `<video>` element.
2. **Never run anything the site offers.** No `.exe`, `.msi`, `.dmg`, `.apk`, "codec pack", "update", or browser extension.
3. **Always block the ad/scam domains** and auto-close popup pages. A typical page injects one or two third-party scripts (random `.cfd`, `.cyou`, `.top`, `.xyz` hosts) and opens popunders.
4. **Use a throwaway browser context:** fresh profile, `accept_downloads=False`, popups closed, dialogs dismissed, no extensions, no logged-in session.
5. **Fetch, don't browse.** Static HTML/JS bundles are safe to download and read. Network capture in a sandboxed browser is safe. Clicking around an ad-infested page is not.
6. **Do not bypass DRM.** Widevine/PlayReady/FairPlay streams are out of scope; if segments are encrypted with a license server, stop and tell the user.
7. **Keep the site's traffic local.** Send the page's own User-Agent/Referer to its own CDN; don't hammer it (use modest concurrency, `-N 8..16`).

## Workflow

### Step 0 — Preflight

Check what is available: `yt-dlp --version`, `ffmpeg -version`, `python -c "import playwright"`, `node --version`, `curl.exe`. Confirm the output folder with the user (default: current working directory). Pick a clear filename like `Title (Year) 1080p.mp4`.

### Step 1 — Try the zero-effort path first

```bash
yt-dlp --simulate --print "%(title)s | %(height)sp | %(ext)s" \
  --referer "https://SITE/" --user-agent "Mozilla/5.0 ... Chrome/143.0.0.0 Safari/537.36" "PAGE_URL"
```

Also grep the raw HTML for `<video`, `<iframe`, `.m3u8`, `.mpd`, `.mp4`, and JSON state blobs (`__NEXT_DATA__`, `window.__INITIAL_STATE__`, `application/ld+json`). Many pages hand you the embed or manifest immediately. Generic yt-dlp handles plain HLS/DASH; custom players don't.

### Step 2 — Static recon of the page code

Download the HTML and JS bundles to a temp dir with `curl.exe -sS -m 25 -A "<UA>"` (Windows `Invoke-WebRequest` can hang on these sites — prefer `curl.exe`). Then search the bundles:

```bash
rg -o "https?://[A-Za-z0-9._-]+" *.js | sort -u          # API/CDN hosts
rg -o "/api/[A-Za-z0-9/_.?=&:-]+" *.js | sort -u        # API routes
rg -o "(sources|stream|embed|manifest|m3u8|player|provider|seed|download)[A-Za-z0-9_/-]*" *.js | sort -u
```

Next.js pages: read `webpack-*.js` for `l.u = function(e)` (chunk filename map) and `_buildManifest.js` for page chunks; the player logic is usually a lazy chunk not loaded initially. Fetch that chunk directly.

Look for: a sources endpoint with query params (title, tmdbId/imdbId, season/episode, provider), how the player picks quality, and any request signing/seed logic. If the site encrypts API responses, prefer running **its own JS module** in Node with mocked dependencies over hand-porting the cipher (see `references/patterns.md`).

### Step 3 — Browser recon when static recon is not enough

Use the included probe:

```bash
python scripts/net_probe.py "PAGE_URL" --out ./probe-out --headed \
  --block "ads.example,Tracker.net" --wait 20 --click-selector "video"
```

What it does: launches a disposable Chromium context, aborts blocked hosts, closes popups, refuses downloads, captures XHR/fetch/media URLs and small JSON/API bodies, saves `.m3u8`/`.mpd` playlists, screenshots, and prints a summary.

Key findings from real runs:

- **Cloudflare may 403 `curl` and headless browsers on the API host while a headed browser succeeds.** Headed Chromium on the site's own origin passes where plain HTTP clients fail. If the UI is slow/stalling, don't fight it: open any fast page on the same origin and `page.evaluate(fetch(...))` the API directly, preserving origin/referer.
- **Wait for the API, not a fixed sleep.** Slow ad-heavy pages can take 30–90 s before they request sources. Event-based waits (file appears / response matches) beat timers.
- **If the player never starts**, check whether the app fetches sources on load. If it needs a click, call `document.querySelector('video').play()` or click the real video element only.
- **Signed URLs expire.** Manifests come with tokens (`?s=...`, expiry timestamps). Start downloading immediately after extraction.

### Step 4 — Extract the real stream URL

Common shapes, in order of likelihood:

1. **Plain JSON from an API** → manifest URLs for each quality (`1080p`, `720p`, ...). Pick the requested quality (default 1080p, keep original audio). HLS `.m3u8` is usual; DASH `.mpd` works with yt-dlp/ffmpeg too.
2. **Encrypted JSON** → decrypt with the page's own algorithm (harness approach in `references/patterns.md`), or with a real browser session calling the API.
3. **Player chunk contains direct URLs** → look for a `sources`/`file`/`src` field in the chunk or in the XHR response.
4. **Embed iframe(s)** → repeat steps 2–3 on the iframe URL with the parent page as `Referer`.
5. **Segment-level only** (`seg-1.m4s` …) → grab the manifest, not individual segments.

Check the returned quality labels instead of trusting filenames; a "1080p" HLS rendition can be 1915×832 (scope crop) and still be the best available.

### Step 5 — Download

```bash
yt-dlp --newline --no-playlist -N 16 --retries 10 --fragment-retries 20 \
  --referer "https://SITE/" --user-agent "<same UA>" \
  -o "/path/to/Title (Year) 1080p.mp4" "MANIFEST_URL"
```

- HLS with separate audio: `-f "bv*[height<=1080]+ba/b"` then `--merge-output-format mp4`.
- Verify with a short probe first (`yt-dlp -F URL`) if unsure what renditions exist.
- If yt-dlp's HLS downloader stalls, fall back to `ffmpeg -headers $'Referer: ...\r\nUser-Agent: ...\r\n' -i URL -c copy -bsf:a aac_adtstoasc out.mp4` (slower, single connection).
- Keep the temp `.part` files until the merge succeeds; delete `probe-out` only after verifying.

### Step 6 — Verify before declaring done

```bash
ffprobe -v error -select_streams v:0 \
  -show_entries stream=codec_name,width,height,r_frame_rate \
  -show_entries format=duration,bit_rate -of default=nw=1 FILE
ffmpeg -v error -sseof -10 -i FILE -f null -   # tail must decode, exit 0
```

Report path, size, duration, resolution, audio, and that the tail decodes. Sanity-check duration against the manifest/expected runtime.

## Optional: local HTML player with embedded subtitles

When the user has (or wants) an `.srt` and an HTML player next to the MP4, generate a single-file page that embeds the cues as JSON, renders them itself (no `<track>` CORS issues on `file://`), and supports CC toggle, subtitle delay, size, fullscreen, keyboard shortcuts, and saved position. See `references/patterns.md` → "SRT → offline player" for the parser rules (BOM, blank line between timing and text, `<font color>` → `<span style>`, stray zero-width characters, malformed tags).

## References

- `references/safety.md` — threat model for sketchy sites and exact browser hardening checklist
- `references/patterns.md` — API/decrypt reverse-engineering, Cloudflare notes, SRT/player generation
- `scripts/net_probe.py` — safe Playwright network probe
