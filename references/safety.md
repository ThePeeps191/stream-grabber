# Safety: surviving sketchy streaming pages

## Threat model

| Threat | Example | Defense |
| --- | --- | --- |
| Fake download button | "Download 1080p" opens a new tab to an installer | Never click page buttons; get the URL from the API/manifest |
| Popunder / popup ad | New tab to a "your PC is infected" page | `context.on("page")` → close immediately; `accept_downloads=False` |
| Injected third-party script | Random-host `<script src="https://x.<tld>/.../x.js">` | `ctx.route` abort for that host and other ad hosts |
| Drive-by download | Auto `Content-Disposition: attachment` | `accept_downloads=False`, route aborts, fresh context |
| "Update your player" installer | `.exe` / `.msi` / `.dmg` / `.apk` download | Never execute anything from the site |
| Notification / permission spam | `alert`, `confirm`, notification prompt | Dismiss dialogs, deny permissions (default in fresh context) |
| Session/cookie theft | Logged-in browser profile exposed | Fresh non-persistent context, never reuse the user's real profile |
| Crypto miner / heavy JS | CPU spikes on the page | Headless or short-lived headed session; kill browser when done |

## Hardening checklist for the browser probe

- Launch a fresh `chromium.launch(...)` + `browser.new_context(...)` per job; never attach to the user's profile.
- `accept_downloads=False` on the context.
- `ctx.on("page", ...)` → close any new page that is not the one you opened.
- `page.on("dialog", d => d.dismiss())`.
- `ctx.route("**/*", ...)` → `r.abort()` for blocklisted hosts; `r.continue_()` otherwise.
- Block the obvious injected-script hosts you find in the HTML (`<script src="...">` with random `.cfd`/`.cyou`/`.top`/`.xyz` domains) but **do not block the site's own API or the video CDN**.
- Prefer `page.evaluate(fetch(...))` for API calls over clicking UI.
- Only trigger playback with `document.querySelector('video').play()` or a click on the `<video>` element itself.
- Write captured data to a temp dir (`sources.txt`, `seed.json`, manifests); never write into the user's project folder.
- Close the browser in a `finally` block.

## Red flags on a page

- `<script>` from a domain unrelated to the site, injected right before `</head>` or `</body>`.
- Elements with high `z-index` covering the video, or "Play" buttons that are actually `<a href="...">`.
- Buttons whose text says Download/Play but whose target is a different host or an `.exe`.
- "Please disable your adblocker" overlays.
- `window.open` calls on click/mousemove.
- The page asks you to copy-paste a command, install a certificate, or run a "codec".

## What is out of scope

- Paying/entering credentials anywhere.
- Bypassing login or paywalls on legitimate services.
- DRM (Widevine / PlayReady / FairPlay) — if the manifest is encrypted and needs a license request, stop.
- Anything requiring you to disable OS security, run binaries, or install extensions.
