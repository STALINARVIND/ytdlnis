#!/usr/bin/env python3
"""Download the vlog when YouTube blocks the runner as a bot.

Tries public Invidious and Piped APIs, which proxy playback, then saves
source.mp4 plus a caption file under work/.
"""

from __future__ import annotations

import json
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

VIDEO_ID = "R0zbytysdzs"
OUT = Path("work")
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
)
PIPED = [
    "https://pipedapi.kavin.rocks",
    "https://pipedapi.leptons.xyz",
    "https://pipedapi.adminforge.de",
    "https://pipedapi.nosebs.ru",
    "https://api.piped.private.coffee",
    "https://pipedapi.reallyaweso.me",
]


def get(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return response.read()


def curl(url: str, dest: Path, timeout: int = 240) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    # HTTP/2 through the Invidious proxy dies mid-file. HTTP/1.1 + resume is reliable,
    # and a smaller 360p file finishes before the proxy drops the stream.
    subprocess.run(
        [
            "curl", "-L", "--fail", "--http1.1", "-C", "-",
            "--retry", "6", "--retry-all-errors", "--retry-delay", "2",
            "--speed-limit", "20000", "--speed-time", "25",
            "--max-time", str(timeout), "-sS", "-A", UA, "-o", str(dest), url,
        ],
        check=True,
    )


def duration(path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "csv=p=0", str(path),
        ],
        text=True,
        capture_output=True,
    )
    try:
        return float(proc.stdout.strip())
    except ValueError:
        return 0.0


def good_video(path: Path) -> bool:
    if not path.exists() or path.stat().st_size < 2_000_000:
        return False
    return duration(path) > 600


def invidious_bases() -> list[str]:
    bases: list[str] = []
    try:
        payload = json.loads(get("https://api.invidious.io/instances.json?sort_by=health", timeout=30))
        for _name, meta in payload:
            if meta.get("type") == "https" and meta.get("api") and not (meta.get("monitor") or {}).get("down"):
                bases.append(meta["uri"].rstrip("/"))
    except Exception as exc:
        print("instance list failed:", exc, flush=True)
    for extra in (
        "https://yt.chocolatemoo53.com",
        "https://inv.nadeko.net",
        "https://yewtu.be",
        "https://invidious.nerdvpn.de",
    ):
        if extra not in bases:
            bases.append(extra)
    return bases[:10]


def quality_rank(label: str) -> int:
    label = label or ""
    # Prefer a small progressive file. 720p60 is ~500MB and the proxy drops it.
    if "60" in label:
        return 9
    for pref, rank in (("360", 0), ("480", 1), ("240", 2), ("144", 3), ("720", 4), ("1080", 5)):
        if pref in label:
            return rank
    return 6


def save_caption(url: str, base: str) -> None:
    if url.startswith("/"):
        url = base + url
    print(" caption", url[:160], flush=True)
    dest = OUT / "source.kn.vtt"
    try:
        curl(url, dest, timeout=60)
    except Exception as exc:
        print(" caption download failed:", exc, flush=True)
        return
    text = dest.read_text(encoding="utf-8", errors="replace")
    if "WEBVTT" not in text[:200] and not text.strip().startswith("{"):
        print(" caption does not look like vtt/json, keeping anyway, head:", text[:120].replace("\n", " "), flush=True)
    else:
        print(" caption bytes", dest.stat().st_size, flush=True)


def summarize(streams: list[dict]) -> None:
    for stream in streams[:12]:
        url = stream.get("url") or ""
        host = url.split("/")[2] if url.startswith("http") else "?"
        print(
            "  fmt",
            stream.get("qualityLabel") or stream.get("quality") or stream.get("audioQuality"),
            stream.get("container") or stream.get("type"),
            "itag", stream.get("itag"),
            "host", host,
            flush=True,
        )


def save_captions(info: dict, base: str) -> None:
    caps = list(info.get("captions") or [])
    caps.sort(key=lambda c: 0 if str(c.get("languageCode", "")).startswith("kn") else 1 if str(c.get("languageCode", "")).startswith("en") else 2)
    print(" captions", [(c.get("languageCode"), c.get("label")) for c in caps[:6]], flush=True)
    if caps and caps[0].get("url"):
        save_caption(caps[0]["url"], base)


def merge(video: Path, audio: Path, dest: Path) -> None:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(video), "-i", str(audio),
            "-c", "copy", "-movflags", "+faststart", str(dest),
        ],
        check=True,
    )


def try_invidious(base: str) -> bool:
    print(f"== invidious {base}", flush=True)
    info = None
    for suffix in ("?local=true", ""):
        try:
            info = json.loads(get(f"{base}/api/v1/videos/{VIDEO_ID}{suffix}", timeout=50))
            print(" payload", suffix or "direct", "keys", sorted(info.keys()), flush=True)
            if info.get("formatStreams") or info.get("adaptiveFormats"):
                break
        except Exception as exc:
            print(" payload failed", suffix, exc, flush=True)
    if not info:
        return False
    print(" title:", info.get("title"), "length:", info.get("lengthSeconds"), flush=True)
    combined = list(info.get("formatStreams") or [])
    adaptive = list(info.get("adaptiveFormats") or [])
    print(" combined", len(combined), "adaptive", len(adaptive), flush=True)
    summarize(combined + adaptive)
    dest = OUT / "source.mp4"
    if combined:
        combined.sort(key=lambda s: quality_rank(str(s.get("qualityLabel") or s.get("quality") or "")))
        url = combined[0].get("url")
        if not url:
            return False
        curl(url, dest)
    else:
        videos = [s for s in adaptive if s.get("url") and "audio" not in str(s.get("type", "")).lower() and s.get("qualityLabel")]
        audios = [s for s in adaptive if s.get("url") and ("audio" in str(s.get("type", "")).lower() or s.get("audioQuality"))]
        videos = [s for s in videos if "avc1" in str(s.get("type", "")).lower() or "mp4" in str(s.get("container", "")).lower() or "video/mp4" in str(s.get("type", "")).lower()] or videos
        videos.sort(key=lambda s: quality_rank(str(s.get("qualityLabel") or "")))
        audios.sort(key=lambda s: (
            0 if "MEDIUM" in str(s.get("audioQuality") or "") else 1,
            0 if "mp4" in str(s.get("type", "")).lower() or "m4a" in str(s.get("container", "")).lower() else 1,
        ))
        if not videos or not audios:
            print(" missing video or audio adaptive stream", flush=True)
            return False
        print(" picking", videos[0].get("qualityLabel"), audios[0].get("audioQuality") or audios[0].get("type"), flush=True)
        curl(videos[0]["url"], OUT / "video.mp4")
        curl(audios[0]["url"], OUT / "audio.m4a")
        merge(OUT / "video.mp4", OUT / "audio.m4a", dest)
    print(" downloaded", dest.stat().st_size, "duration", duration(dest), flush=True)
    if not good_video(dest):
        dest.unlink(missing_ok=True)
        return False
    save_captions(info, base)
    return True


def try_piped(base: str) -> bool:
    print(f"== piped {base}", flush=True)
    info = json.loads(get(f"{base}/streams/{VIDEO_ID}", timeout=50))
    print(" title:", info.get("title"), "duration:", info.get("duration"), flush=True)
    videos = [s for s in (info.get("videoStreams") or []) if not s.get("videoOnly") and s.get("url")]
    videos.sort(key=lambda s: quality_rank(str(s.get("quality") or "")))
    if videos:
        stream = videos[0]
        print(" muxed", stream.get("quality"), stream.get("mimeType"), flush=True)
        dest = OUT / "source.mp4"
        curl(stream["url"], dest)
        print(" downloaded", dest.stat().st_size, "duration", duration(dest), flush=True)
        if not good_video(dest):
            dest.unlink(missing_ok=True)
            return False
    else:
        video_only = [s for s in (info.get("videoStreams") or []) if s.get("url") and "mp4" in str(s.get("mimeType", "")).lower()]
        audio = [s for s in (info.get("audioStreams") or []) if s.get("url")]
        video_only.sort(key=lambda s: quality_rank(str(s.get("quality") or "")))
        audio.sort(key=lambda s: -int(s.get("bitrate") or 0))
        if not video_only or not audio:
            print(" no usable piped streams", flush=True)
            return False
        print(" adaptive", video_only[0].get("quality"), audio[0].get("mimeType"), flush=True)
        curl(video_only[0]["url"], OUT / "video.mp4")
        curl(audio[0]["url"], OUT / "audio.m4a")
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(OUT / "video.mp4"), "-i", str(OUT / "audio.m4a"),
                "-c", "copy", "-movflags", "+faststart", str(OUT / "source.mp4"),
            ],
            check=True,
        )
        if not good_video(OUT / "source.mp4"):
            return False
    subs = info.get("subtitles") or []
    subs.sort(key=lambda s: 0 if str(s.get("code", "")).startswith("kn") else 1 if str(s.get("code", "")).startswith("en") else 2)
    if subs and subs[0].get("url"):
        save_caption(subs[0]["url"], base)
    return True


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    errors = []
    for base in invidious_bases():
        try:
            if try_invidious(base):
                print("OK", base, flush=True)
                return
        except subprocess.CalledProcessError as exc:
            print(" FAIL", base, "download exit", exc.returncode, flush=True)
        except Exception as exc:
            print(" FAIL", base, type(exc).__name__, str(exc)[:180], flush=True)
    for base in PIPED:
        try:
            if try_piped(base):
                print("OK", base, flush=True)
                return
        except subprocess.CalledProcessError as exc:
            print(" FAIL", base, "download exit", exc.returncode, flush=True)
        except Exception as exc:
            print(" FAIL", base, type(exc).__name__, str(exc)[:180], flush=True)
    print("all mirrors failed", flush=True)
    sys.exit(1)


if __name__ == "__main__":
    main()
