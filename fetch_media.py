"""Download a TikTok video without watermark and upload it to the 'media' GitHub release."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

REPO = os.getenv("GITHUB_REPOSITORY", "")
GH_TOKEN = os.getenv("GH_TOKEN", "")
RELEASE_TAG = os.getenv("MEDIA_RELEASE_TAG", "media")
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
                return play if play.startswith("http") else "https://www.tikwm.com" + play
        except Exception as e:
            log(f"api failed {api}: {e}")
    try:
        r = requests.get(f"https://api.tiklydown.eu.org/api/download?url={enc}",
                         timeout=30, headers={"User-Agent": "Mozilla/5.0"})
        r.raise_for_status()
        video = (((r.json() or {}).get("video") or {}).get("noWatermark")) or ""
        if video:
            return video
    except Exception as e:
        log(f"tiklydown failed: {e}")
    raise RuntimeError("No no-watermark URL found")

def download(url: str) -> Path:
    WORK.mkdir(exist_ok=True)
    out = WORK / f"tiktok_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
    with requests.get(url, stream=True, timeout=120,
                      headers={"User-Agent": "Mozilla/5.0"}) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if chunk:
                    f.write(chunk)
    return out

def check_video(path: Path):
    if path.stat().st_size < 100_000:
        raise RuntimeError(f"file too small: {path.stat().st_size} bytes")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {out.stderr[:200]}")
    dur = float(json.loads(out.stdout)["format"]["duration"])
    if dur < 3.0:
        raise RuntimeError(f"video too short: {dur:.1f}s")
    log(f"Verified video: {dur:.1f}s, {path.stat().st_size / 1e6:.1f} MB")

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
