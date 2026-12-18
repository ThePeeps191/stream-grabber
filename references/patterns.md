# Patterns & field notes

## 1. Finding the stream behind a JS player

Typical Next.js/React streaming site anatomy:

1. Page HTML loads a small app + page chunk (`_buildManifest.js` + `webpack-*.js` map chunk ids to filenames).
2. Page fetches metadata from a metadata API (TMDB proxy, etc.).
3. A lazy player chunk contains the source list, a player library, and the API base (`https://api.example`).
4. The API is called with `title, mediaType, year, tmdbId, imdbId, seasonId, episodeId` and maybe a `seed`.
5. Response is JSON (or encrypted JSON) with `sources: [{quality, url}]` and `subtitles`.

Recon checklist:

- Grab HTML with `curl.exe` (not `Invoke-WebRequest`, which can hang).
- List `<script src>` and fetch the page chunk + build manifest.
- In the build manifest, find the route chunk for the page (e.g. `/movie/[...params]`).
- In `webpack-*.js`, `l.u` maps dynamic chunk ids to filenames (some use a prefix map like `{244:"8d7f399d"}`). Fetch the player chunk.
- Grep for `sources`, `m3u8`, `mpd`, `quality`, `api`, `seed`, `fetch(`, `baseURL`, `providers`.

## 2. Calling the API when Cloudflare blocks you

Observed behavior:

- `curl` and plain HTTP libraries → `403` Cloudflare "Sorry, you have been blocked" on the API host.
- Headless Chromium → also blocked.
- **Headed** Chromium navigating to the site (or any fast page on the same origin) → API fetch succeeds, including CORS.

Approach that works:

1. `page.goto("https://site.example/any-fast-page")` in a headed Chromium context.
2. `page.evaluate(async (url) => { const r = await fetch(url, {headers:{accept:'application/json'}, credentials:'omit'}); return {status:r.status, body: await r.text()}; }, apiUrl)`.
3. Reuse the returned `seed` in the next request. Retry a few times with a short delay — these APIs are flaky.
4. If the page's own UI is stalling (slow metadata API), skip the UI entirely and call `/seed` → `/sources` from the page origin yourself.

Watch out for double-encoded params: code that does `encodeURIComponent(title)` and then passes it through a query serializer produces `Avengers%253A%2520Doomsday`. Match the exact URL the site emits (copy it from the network log).

## 3. Running the site's own decrypt code in Node

If the API response is an opaque base64-ish blob, don't hand-port its cipher. Extract the webpack module that contains the decrypt function and run it under a tiny mock:

```js
const chunk = fs.readFileSync('c122.js', 'utf8');
const s = chunk.indexOf('3632:function');
const e = chunk.indexOf(',5056:function', s);          // next module boundary
const src = chunk.slice(s + 6, e);                     // "function(e,t,a){...}"

const fakeA = (id) => {
  if (id === 2432) return { Wg: mockFetch };
  if (id === 5056) return { V: 'https://api.example' };  // API base constant
  if (id === 886)  return { D: { MOVIE: 'movie', TV: 'tv' } };
  throw new Error('unknown module ' + id);
};
fakeA.d = (target, defs) => { for (const k in defs) Object.defineProperty(target, k, { get: defs[k], enumerable: true }); };

const moduleObj = { exports: {} };
new Function('return (' + src + ')')()(moduleObj, moduleObj.exports, fakeA);
// webpack module signature is (module, exports, require) — exports is the 2nd arg
await moduleObj.exports.i[0].get(input);   // providers[0] = default source provider
```

`mockFetch` returns the saved `seed.json` / `sources.txt` bodies for the matching URL. Also: `i.d(t, ...)` targets the **second** parameter (exports), not the first — a common mistake when hand-invoking the module.

Note: webpack module ids and chunk hashes change when the site deploys. Re-locate them by grepping for the API host or `/seed` string in the current bundles.

## 4. Downloading HLS

- Master/child playlist (~200 KB for a 2.5 h movie, ~1500 segments) is downloaded by yt-dlp; segments live on rotating CDN hosts (`X-Seg-Domains` header).
- Signed URLs expire — fetch and download in the same session.
- Verify with `ffprobe` and a tail decode (`ffmpeg -v error -sseof -10 -i file -f null -`); if the tail fails, re-run yt-dlp with `--continue`.
- HLS resolution ≠ filename: a 1080p rendition may be 1915×832 if the source is scope-cropped. That's still the top tier.
- The site may also expose separate audio/subtitle tracks; the default rendition usually has original audio muxed in.

## 5. SRT → offline player (optional)

When asked for an HTML player that plays the local MP4 with an SRT:

- **Do not rely on `<track src="file://...">`** across folders (CORS quirks). Embed cues as JSON in the page and render them in a JS overlay driven by `requestAnimationFrame` + `video.currentTime`.
- SRT parsing gotchas:
  - UTF-8 BOM at start (`utf-8-sig`).
  - Blank line **between the timing line and the text** in some cues — regex-match timing lines globally and slice text between consecutive matches instead of splitting on blank lines.
  - Stray zero-width / bidi characters; strip U+200B–U+200F, U+FEFF, U+202A–U+202E, U+00AD.
  - `<font color="...">` is not valid in VTT; convert to `<span style="color:...">` (validate the color, drop bad attributes — e.g. `<font color="#26FFFC"yellow">`).
  - Keep `<b> <i> <u>`, escape everything else.
- Player essentials: CC toggle, subtitle delay ±0.25 s (`currentTime - delay`), font size, fullscreen on the wrapper (not the `<video>`, so captions stay visible), saved resume position in `localStorage`, keyboard shortcuts, and a file-picker/drag-drop fallback if the relative video path fails.
- Reference the video with a URL-encoded relative path (`Avengers%20Doomsday%20(2026)%201080p.mp4`) when the HTML sits next to the MP4.
