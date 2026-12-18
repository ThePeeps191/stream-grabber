#!/usr/bin/env python3
"""Safe network probe for streaming / embed pages.

Launches a disposable Chromium context, blocks ad hosts, closes popups,
refuses downloads, and records the interesting traffic: XHR/fetch APIs,
media requests, manifests (.m3u8/.mpd), and small JSON/text payloads.

Usage:
    python net_probe.py "https://site.example/movie/123" --out ./probe-out --headed
    python net_probe.py URL --block "ads.example,bad.cfd" --wait 30 --click-selector video

Requires: pip install playwright && playwright install chromium
"""
import argparse
import json
import os
import re
import sys
import threading
import time

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("playwright is not installed: pip install playwright && playwright install chromium")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36")

DEFAULT_BLOCK = [
    "doubleclick.net", "googlesyndication.com", "googleadservices.com",
    "adservice.google.com", "popads.net", "popcash.net", "propellerads.com",
    "onclickads.net", "adsterra.com", "exoclick.com", "juicyads.com",
    "mgid.com", "taboola.com", "outbrain.com", "revcontent.com",
]

MEDIA_EXT = re.compile(r"\.(m3u8|mpd|mp4|m4s|ts|webm|mkv|vtt|srt)(\?|$)", re.I)
MANIFEST_EXT = re.compile(r"\.(m3u8|mpd)(\?|$)", re.I)
INTERESTING_CT = ("application/json", "application/vnd.apple.mpegurl",
                  "application/dash+xml", "application/x-mpegurl", "text/vtt")
MAX_MANIFEST = 8 * 1024 * 1024
MAX_JSON = 512 * 1024


def now():
    return time.strftime("%H:%M:%S")


def main():
    ap = argparse.ArgumentParser(description="Safe network probe for streaming pages")
    ap.add_argument("url")
    ap.add_argument("--out", default="./probe-out")
    ap.add_argument("--headed", action="store_true", help="run headed (often needed to pass Cloudflare)")
    ap.add_argument("--block", default="", help="comma-separated extra hosts/domains to abort")
    ap.add_argument("--no-default-block", action="store_true")
    ap.add_argument("--wait", type=int, default=25, help="seconds to observe after load")
    ap.add_argument("--timeout", type=int, default=60000, help="navigation timeout ms")
    ap.add_argument("--click-selector", default="", help="click this selector once (e.g. 'video')")
    ap.add_argument("--allow-any-host", action="store_true", help="do not block third-party scripts (not recommended)")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    block = set(DEFAULT_BLOCK) if not args.no_default_block else set()
    block |= {h.strip().lower() for h in args.block.split(",") if h.strip()}

    summary = {"url": args.url, "started": time.strftime("%Y-%m-%d %H:%M:%S"),
               "blocked_hosts": sorted(block), "blocked_requests": [], "popups_closed": [],
               "api": [], "manifests": [], "media": [], "other": [], "console_errors": [],
               "video_elements": [], "screenshot": None}
    lock = threading.Lock()
    seen_urls = set()

    def note(kind, *parts):
        print(f"[{now()}] {kind} " + " ".join(str(p) for p in parts), flush=True)

    def record(bucket, item):
        with lock:
            summary[bucket].append(item)

    def slug(i, kind="item"):
        return f"{kind}_{i:03d}"

    def on_route(route):
        u = route.request.url
        host = ""
        try:
            host = u.split("/")[2].lower()
        except Exception:
            pass
        if any(b in host or b in u.lower() for b in block):
            record("blocked_requests", u[:500])
            note("BLOCK", u[:140])
            return route.abort()
        return route.continue_()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=not args.headed, args=["--no-first-run"])
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1280, "height": 720},
                                  accept_downloads=False)
        page = ctx.new_page()
        page.set_default_timeout(args.timeout)

        def on_new_page(pg):
            with lock:
                summary["popups_closed"].append(pg.url)
            note("POPUP-CLOSED", pg.url[:140])
            try:
                pg.close()
            except Exception:
                pass
        ctx.on("page", on_new_page)

        ctx.route("**/*", on_route)
        page.on("dialog", lambda d: (note("DIALOG", d.message[:120]), d.dismiss()))
        page.on("download", lambda d: (note("DOWNLOAD-REFUSED", d.url[:140]), d.cancel()))

        def on_response(r):
            try:
                u = r.url
                if u in seen_urls:
                    return
                seen_urls.add(u)
                rt = r.request.resource_type
                ct = ((r.headers or {}).get("content-type") or "").lower()
                host = u.split("/")[2].lower() if "://" in u else ""
                is_api = (rt in ("xhr", "fetch") or "json" in ct or "/api/" in u
                          or any(k in u.lower() for k in ("/seed", "/sources", "/config", "/playlist", "manifest")))
                is_manifest = bool(MANIFEST_EXT.search(u)) or "mpegurl" in ct or "dash+xml" in ct
                is_media = rt == "media" or bool(MEDIA_EXT.search(u))

                if is_manifest:
                    item = {"url": u, "status": r.status, "type": rt, "content_type": ct}
                    try:
                        body = r.text()
                        item["bytes"] = len(body)
                        fn = slug(len(summary["manifests"]) + 1, "manifest")
                        item["file"] = fn
                        if len(body) <= MAX_MANIFEST:
                            with open(os.path.join(args.out, fn), "w", encoding="utf-8", errors="replace") as f:
                                f.write(body)
                        item["preview"] = body[:400].replace("\n", "\\n")
                    except Exception as e:
                        item["error"] = str(e)[:100]
                    record("manifests", item)
                    note("MANIFEST", r.status, u[:200])
                    return

                if is_media:
                    item = {"url": u[:500], "status": r.status, "type": rt, "content_type": ct, "host": host}
                    record("media", item)
                    if len(summary["media"]) <= 80:
                        note("MEDIA", r.status, rt, u[:180])
                    return

                if is_api:
                    item = {"url": u[:800], "status": r.status, "method": r.request.method,
                            "type": rt, "content_type": ct, "host": host}
                    if "json" in ct or rt in ("xhr", "fetch"):
                        try:
                            body = r.text()
                            item["bytes"] = len(body)
                            if len(body) <= MAX_JSON:
                                fn = slug(len(summary["api"]) + 1, "api") + ".txt"
                                item["file"] = fn
                                with open(os.path.join(args.out, fn), "w", encoding="utf-8", errors="replace") as f:
                                    f.write(body)
                                item["preview"] = body[:300].replace("\n", "\\n")
                            else:
                                item["preview"] = body[:200].replace("\n", "\\n")
                        except Exception as e:
                            item["error"] = str(e)[:100]
                    record("api", item)
                    note("API", r.status, u[:200])
                    return

                if rt in ("script", "document", "stylesheet", "other") and host:
                    record("other", {"url": u[:300], "status": r.status, "type": rt, "host": host})
            except Exception:
                pass

        page.on("response", on_response)
        page.on("console", lambda m: record("console_errors", m.text[:200]) if m.type == "error" else None)
        page.on("pageerror", lambda e: record("console_errors", str(e)[:200]))

        note("GOTO", args.url)
        try:
            page.goto(args.url, wait_until="domcontentloaded", timeout=args.timeout)
        except Exception as e:
            note("GOTO-ERR", str(e)[:160])
        note("LOADED", page.url, "|", page.title())

        if args.click_selector:
            try:
                page.wait_for_selector(args.click_selector, timeout=min(args.timeout, 20000))
                page.click(args.click_selector, timeout=5000)
                note("CLICKED", args.click_selector)
            except Exception as e:
                note("CLICK-ERR", str(e)[:120])

        deadline = time.time() + args.wait
        while time.time() < deadline:
            time.sleep(0.5)

        try:
            shot = os.path.join(args.out, "screenshot.png")
            page.screenshot(path=shot)
            summary["screenshot"] = shot
        except Exception:
            pass

        try:
            summary["video_elements"] = page.evaluate("""() => {
                const out = [];
                for (const v of document.querySelectorAll('video, iframe')) {
                    out.push({tag: v.tagName, src: v.currentSrc || v.src || '',
                              width: v.videoWidth || 0, height: v.videoHeight || 0,
                              readyState: v.readyState});
                }
                return out;
            }""")
        except Exception:
            pass

        try:
            browser.close()
        except Exception:
            pass

    summary["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    summary["counts"] = {k: len(summary[k]) for k in
                         ("blocked_requests", "popups_closed", "api", "manifests", "media", "console_errors")}
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)

    print("\n=== SUMMARY ===")
    print(json.dumps(summary["counts"], indent=2))
    if summary["manifests"]:
        print("\nManifests:")
        for m in summary["manifests"]:
            print(" ", m.get("status"), m["url"][:240])
    if summary["api"]:
        print("\nAPIs:")
        for a in summary["api"][:25]:
            print(" ", a.get("status"), a["url"][:240])
    print("\nSaved to", os.path.abspath(args.out), "(summary.json, manifest_*.txt, api_*.txt, screenshot.png)")


if __name__ == "__main__":
    main()
