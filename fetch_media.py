"""Download a TikTok video without watermark and upload it to the 'media' GitHub release."""
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import requests

REPO = os.getenv("GITHUB_REPOSITORY", "")
GH_TOKEN = os.getenv("GH_TOKEN", "")
RELEASE_TAG = os.getenv("MEDIA_RELEASE_TAG", "media")
MEDIA_ASSET_KEEP = int((os.getenv("MEDIA_ASSET_KEEP") or "20").strip())
MAX_BYTES = 200_000_000
WORK = Path("work")

def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def resolve_url(url: str) -> str:
    if "vm.tiktok.com" in url or "vt.tiktok.com" in url:
        try:
            r = requests.get(url, allow_redirects=True, timeout=20,
                             headers={"User-Agent": "Mozilla/5.0"})
            return r.url
        except Exception as e:
            log(f"short-url resolve failed: {e}")
    return url

def fetch_no_watermark_url(tiktok_url: str) -> str:
    enc = requests.utils.quote(tiktok_url, safe="")
    apis = [
        f"https://www.tikwm.com/api/?url={enc}",
        f"https://tikwm.com/api/?url={enc}",
    ]
    for api in apis:
        try:
            r = requests.get(api, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
            r.raise_for_status()
            data = r.json()
            play = (data.get("data") or {}).get("play") or ""
            if play:
                url = play if play.startswith("http") else "https://www.tikwm.com" + play
                if not url.startswith("https://"):
                    raise RuntimeError("non-https url returned")
                log(f"provider tikwm ok")
                return url
        except Exception as e:
            log(f"api failed {api}: {e}")
    try:
        r = requests.get(f"https://api.tiklydown.eu.org/api/download?url={enc}",
                         timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        video = (((r.json() or {}).get("video") or {}).get("noWatermark")) or ""
        if video:
            log("provider tiklydown ok")
            return video
    except Exception as e:
        log(f"tiklydown failed: {e}")
    raise RuntimeError("No no-watermark URL found")

def download(url: str) -> Path:
    WORK.mkdir(exist_ok=True)
    out = WORK / f"tiktok_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.mp4"
    total = 0
    with requests.get(url, stream=True, timeout=120,
                      headers={"User-Agent": "Mozilla/5.0"}) as r:
        r.raise_for_status()
        ct = (r.headers.get("Content-Type") or "").lower()
        if "text/" in ct or "json" in ct:
            raise RuntimeError(f"Download returned non-video content type: {ct}")
        with open(out, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if chunk:
                    total += len(chunk)
                    if total > MAX_BYTES:
                        f.close()
                        try:
                            out.unlink()
                        except Exception:
                            pass
                        raise RuntimeError(f"file exceeds {MAX_BYTES} bytes")
                    f.write(chunk)
    return out

def check_video(path: Path):
    if path.stat().st_size < 100_000:
        raise RuntimeError(f"file too small: {path.stat().st_size} bytes")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {out.stderr[:200]}")
    info = json.loads(out.stdout)
    streams = info.get("streams") or []
    v = [s for s in streams if s.get("codec_type") == "video"]
    if not v:
        raise RuntimeError("no video stream found")
    w = int(v[0].get("width") or 0)
    h = int(v[0].get("height") or 0)
    if w <= 0 or h <= 0:
        raise RuntimeError(f"invalid video dimensions {w}x{h}")
    dur = float((info.get("format") or {}).get("duration") or 0)
    if dur < 3.0:
        raise RuntimeError(f"video too short: {dur:.1f}s")
    log(f"Verified video: {dur:.1f}s {w}x{h}, {path.stat().st_size / 1e6:.1f} MB")

def prune_release_assets(env, keep=MEDIA_ASSET_KEEP):
    try:
        out = subprocess.run(
            ["gh", "release", "view", RELEASE_TAG, "--repo", REPO, "--json", "assets"],
            capture_output=True, text=True, env=env, check=True, timeout=120).stdout
        names = sorted(a["name"] for a in json.loads(out).get("assets", [])
                       if a.get("name", "").startswith("tiktok_"))
        for name in names[:-keep] if keep > 0 else []:
            subprocess.run(["gh", "release", "delete-asset", RELEASE_TAG, name,
                            "--repo", REPO, "--yes"], capture_output=True, text=True,
                           env=env, timeout=60)
            log(f"removed old media asset: {name}")
    except Exception as e:
        log(f"could not prune media assets: {str(e)[:150]}")

def upload_to_release(path: Path) -> str:
    if not GH_TOKEN or not REPO:
        raise RuntimeError("GH_TOKEN or GITHUB_REPOSITORY missing")
    env = dict(os.environ, GH_TOKEN=GH_TOKEN)
    view = subprocess.run(["gh", "release", "view", RELEASE_TAG, "--repo", REPO],
                          capture_output=True, text=True, env=env)
    if view.returncode != 0:
        subprocess.run([
            "gh", "release", "create", RELEASE_TAG, "--repo", REPO,
            "--title", "Media backgrounds",
            "--notes", "Background videos for Shorts Factory (auto-uploaded)"
        ], check=True, env=env)
    subprocess.run(["gh", "release", "upload", RELEASE_TAG, str(path),
                    "--repo", REPO, "--clobber"], check=True, env=env)
    prune_release_assets(env)
    url = f"https://github.com/{REPO}/releases/download/{RELEASE_TAG}/{path.name}"
    log(f"Uploaded: {url}")
    return url

def main():
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python fetch_media.py <tiktok_url>")
    raw_url = sys.argv[1].strip()
    if "tiktok.com" not in raw_url:
        raise SystemExit(f"Not a TikTok URL: {raw_url}")
    log(f"Input: {raw_url}")
    resolved = resolve_url(raw_url)
    log(f"Resolved: {resolved}")
    dl_url = fetch_no_watermark_url(resolved)
    log(f"No-watermark URL: {dl_url[:120]}...")
    file = download(dl_url)
    check_video(file)
    upload_to_release(file)

if __name__ == "__main__":
    main()
