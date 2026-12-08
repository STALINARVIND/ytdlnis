#!/usr/bin/env python3
"""Cut 30-second vertical viral clips from a downloaded vlog + captions.

Expects a work directory containing source video (source.mp4 or any video)
and YouTube json3/vtt subtitles. Writes clips, posters, and a caption sheet.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from overlay_text import build_frames, render_with_overlay

CLIP_SECONDS = 30.0
MAX_CLIPS = 6
CANVAS_W = 1080
CANVAS_H = 1920

# Scroll-stopping hooks. Kannada is the on-screen headline; English is the
# second line so the joke lands even on mute.
TOPICS = [
    {
        "id": "mom-laughed-at-trolls",
        "title": "Mom laughed at the trolls",
        "hook_kn": "ಟ್ರೋಲ್ ನೋಡಿ\\Nಮೊದಲು ನಕ್ಕವರು ಅಮ್ಮ",
        "hook_en": "Mom saw the trolls and LAUGHED",
        "caption": "Which mom laughs first at her own daughter's trolls? This one. 😭",
        "keywords": ["ಟ್ರೋಲ್", "ನಗಾಡ", "troll", "ಲಾಫ್"],
    },
    {
        "id": "forgive-us",
        "title": "Please forgive us",
        "hook_kn": "ವಲ್ಗರ್ ಆಯ್ತು\\Nಕ್ಷಮಿಸಿ ಬಿಡಿ ನಮ್ಮ",
        "hook_en": "Mom said it. Then: please forgive us",
        "caption": "One word. Immediate apology. Mom is not letting this stay in the vlog.",
        "keywords": ["ವಲ್ಗರ್", "ಕ್ಷಮಿಸಿ", "vulgar", "ದಮ್ಮಯ್ಯ", "ತಮ್ಮಯ್ಯ"],
    },
    {
        "id": "called-poor",
        "title": "Saved money, called poor",
        "hook_kn": "ಉಳಿಸಿದ್ರೆ ಸಾಕು\\Nಬಡವರು ಅಂತಾಳೆ",
        "hook_en": "Saved money? Instantly called POOR",
        "caption": "Background music: gareeb gareebo. Save once and the label sticks.",
        "keywords": ["ಗರೀಬ", "ಬಡವ", "ಬಡೂರ", "gareeb", "garib"],
    },
    {
        "id": "ring-budget",
        "title": "₹50,000 ring still not enough",
        "hook_kn": "ರಿಂಗ್ ಗೆ 50 ಸಾವಿರ\\Nಇನ್ನೂ ಗರೀಬ್ ಅಂತ",
        "hook_en": "₹50,000 ring. Still called poor",
        "caption": "Ring budget arranged. Ask for 20k more and the poor-people soundtrack starts.",
        "keywords": ["ರಿಂಗ್", "ಉಂಗುರ", "ಫಿಂಗರ್", "50,000", "50000", "20,000"],
    },
    {
        "id": "gold-shopping",
        "title": "Why gold shopping",
        "hook_kn": "ಚಿನ್ನ ಶಾಪಿಂಗ್ ಯಾಕೆ\\Nಅಮ್ಮ ರಿಯಾಕ್ಷನ್ ನೋಡಿ",
        "hook_en": "Gold shopping? Watch mom's face",
        "caption": "The gold-shopping episode. Mom's reaction is the whole video.",
        "keywords": ["ಚಿನ್ನ", "ಬಂಗಾರ", "ಗೋಲ್ಡ್", "gold", "ಆಭರಣ", "ನೆಕ್ಲೇಸ್", "necklace", "ಜ್ಯುವೆಲ್ಲರಿ", "jewellery", "jewelry", "ಬಳೆ"],
    },
    {
        "id": "groom-investigation",
        "title": "A to Z groom investigation",
        "hook_kn": "ಹುಡುಗ ಹುಡುಕೋದು\\NA to Z ಇನ್ವೆಸ್ಟಿಗೇಶನ್",
        "hook_en": "Finding a groom = full investigation",
        "caption": "Three or four boys shortlisted. Background check is not a joke in this house.",
        "keywords": ["ಇನ್ವೆಸ್ಟಿಗೇ", "investigation", "ಹುಡುಗನ", "ಫೈನಲೈಸ್", "ಮದುವೆ"],
    },
    {
        "id": "new-car-scratch",
        "title": "New car already scratched",
        "hook_kn": "ಹೊಸ ಕಾರು PPF\\Nಆಗೋಯ್ತು ಸ್ಕ್ರಾಚ್",
        "hook_en": "New car. PPF done. Already scratched",
        "caption": "PPF barely settled and the side is gone. She is done with life.",
        "keywords": ["ಪಿಪಿಎಫ್", "ppf", "ಸ್ಕ್ರಾಚ್", "scratch", "done with life", "ಒನ್ ವೇ", "one way"],
    },
    {
        "id": "speaker-phone",
        "title": "Mom put the call on speaker",
        "hook_kn": "ಬಿಹೇವ್ ಮಾಡಿ ಅಂದೆ\\Nಸ್ಪೀಕರ್ ಹಾಕಿದಳು",
        "hook_en": "Told mom to behave. She hit SPEAKER",
        "caption": "Fancy place. One instruction. Mom puts Siri on speaker anyway.",
        "keywords": ["ಸ್ಪೀಕರ್", "speaker", "ಸಿರಿ", "siri", "ಬಿಹೇವ್"],
    },
    {
        "id": "booter",
        "title": "Better became Booter",
        "hook_kn": "Better ಅಂದೆ\\NBooter ಆಯ್ತು",
        "hook_en": "She said BETTER. They heard BOOTER",
        "caption": "Camera shy, English confident, pronunciation not invited.",
        "keywords": ["ಬೂಟರ್", "booter", "ಬೆಟರ್"],
    },
    {
        "id": "barbie-8000",
        "title": "₹8,000 Barbie, mom said no",
        "hook_kn": "8000 ಬಾರ್ಬಿ\\Nಅಮ್ಮ ನೋ ನೋ",
        "hook_en": "₹8,000 for a Barbie. Mom said NO",
        "caption": "Lavender Barbie. Video proof she said she'd buy it. Mom already knows the edit.",
        "keywords": ["ಬಾರ್ಬಿ", "barbie", "8000", "ಲ್ಯಾವೆಂಡರ್"],
    },
    {
        "id": "no-privacy",
        "title": "No privacy, hid in the car",
        "hook_kn": "ಮನೆಯಲ್ಲಿ ಪ್ರೈವಸಿ ಇಲ್ಲ\\Nಕಾರಲ್ಲಿ ಕೂತ್ಳು",
        "hook_en": "No privacy at home. She hid in the CAR",
        "caption": "Nephew screaming, room empty, so the car is the new bedroom.",
        "keywords": ["ಪ್ರೈವಸಿ", "ಪ್ರೈವಸೀ", "privacy", "ಮ್ಯಾಟ್ರೆಸ್"],
    },
    {
        "id": "cut-this",
        "title": "Mom said cut this",
        "hook_kn": "ಕಟ್ ಮಾಡಿ ಇದು\\Nಚಾನ್ಸೇ ಇಲ್ಲ",
        "hook_en": "Mom: cut this. Daughter: no chance",
        "caption": "The one line mom wanted deleted is obviously staying in.",
        "keywords": ["ಕಟ್ ಮಾಡಿ", "ಚಾನ್ಸೇ ಇಲ್ಲ", "no way"],
    },
    {
        "id": "ramya-not-salman",
        "title": "Not Salman, Ramya is enough",
        "hook_kn": "ಸಲ್ಮಾನ್ ಬೇಡ\\Nರಮ್ಯ ಸಾಕು",
        "hook_en": "Not Salman Khan. Ramya is enough",
        "caption": "Dream collab is not a Khan. Mom wants one meeting with Ramya.",
        "keywords": ["ಸಲ್ಮಾನ್", "salman", "ರಮ್ಯ", "ದಿವ್ಯ", "ಸ್ಪಂದನ"],
    },
    {
        "id": "dont-go-to-work",
        "title": "Mom said stop working",
        "hook_kn": "ಕೆಲಸಕ್ಕೆ ಹೋಗ್ಬೇಡ\\Nಅಮ್ಮನಿಗೆ ನೋವು",
        "hook_en": "Don't go to work. Mom is in pain",
        "caption": "Salon, eyebrows, haircut — mom would rather she stay home.",
        "keywords": ["ಸಲೂನ್", "salon", "ಐಬ್ರೋ", "ವೀಕ್", "ಕೆಲಸಕ್ಕೆ ಹೋಗ್ಬೇಡ"],
    },
]


def ffmpeg_bin() -> str:
    env = os.environ.get("FFMPEG")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    sys.exit("ffmpeg not found")


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd[:8]), "...", flush=True)
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f"command failed ({proc.returncode}): {cmd[0]}")


def ass_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("\n", "\\N")
    )


def ass_time(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def parse_json3(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    events = data.get("events", data if isinstance(data, list) else [])
    words: list[dict] = []
    for ev in events:
        segs = ev.get("segs")
        if not segs:
            continue
        base = ev.get("tStartMs", 0)
        dur = ev.get("dDurationMs", 0)
        for i, seg in enumerate(segs):
            raw = seg.get("utf8", "").replace("\n", " ").strip()
            if not raw:
                continue
            start = base + int(seg.get("tOffsetMs", 0))
            if i + 1 < len(segs) and "tOffsetMs" in segs[i + 1]:
                end = base + int(segs[i + 1]["tOffsetMs"])
            elif dur:
                end = base + dur
            else:
                end = start + 600
            if end <= start:
                end = start + 400
            words.append({"start": start / 1000.0, "end": end / 1000.0, "text": raw})
    return words


def parse_vtt(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8", errors="replace")
    words: list[dict] = []
    stamp = re.compile(
        r"(\d+):(\d{2}):(\d{2}\.\d+)\s+-->\s+(\d+):(\d{2}):(\d{2}\.\d+)"
    )
    blocks = re.split(r"\n\s*\n", text)
    for block in blocks:
        m = stamp.search(block)
        if not m:
            continue
        def to_s(h, mi, s):
            return int(h) * 3600 + int(mi) * 60 + float(s)
        start = to_s(m.group(1), m.group(2), m.group(3))
        end = to_s(m.group(4), m.group(5), m.group(6))
        lines = []
        for line in block.splitlines():
            if "-->" in line or line.startswith("WEBVTT") or line.startswith("NOTE") or line.strip().isdigit():
                continue
            clean = re.sub(r"<[^>]+>", "", line).strip()
            if clean:
                lines.append(clean)
        cue = " ".join(lines).strip()
        if cue:
            words.append({"start": start, "end": end, "text": cue})
    # Drop rolling duplicates: keep the longest cue that starts at the same time.
    best: dict[float, dict] = {}
    for w in words:
        key = round(w["start"], 2)
        prev = best.get(key)
        if prev is None or len(w["text"]) > len(prev["text"]):
            best[key] = w
    return [best[k] for k in sorted(best)]


def load_words(work: Path, prefer: str) -> tuple[list[dict], str]:
    files = list(work.glob("*.json3")) + list(work.glob("*.vtt"))
    if not files:
        raise SystemExit(f"no subtitles in {work}")

    def rank(p: Path) -> tuple:
        name = p.name.lower()
        lang = 0 if prefer in name else 1 if "en" in name else 2
        kind = 0 if p.suffix == ".json3" else 1
        return (lang, kind, len(name))

    files.sort(key=rank)
    path = files[0]
    words = parse_json3(path) if path.suffix == ".json3" else parse_vtt(path)
    if not words:
        raise SystemExit(f"empty subtitles: {path}")
    return words, path.name


def video_duration(ffmpeg: str, src: Path) -> float:
    probe = Path(ffmpeg).with_name("ffprobe")
    if probe.exists():
        proc = subprocess.run(
            [str(probe), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(src)],
            text=True,
            capture_output=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())
    proc = subprocess.run(
        [ffmpeg, "-i", str(src)],
        text=True,
        capture_output=True,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", proc.stderr)
    if not m:
        raise SystemExit("could not read video duration")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def find_video(work: Path) -> Path:
    for ext in (".mp4", ".mkv", ".webm", ".mov"):
        hits = [p for p in work.glob(f"*{ext}") if "clip" not in p.name.lower()]
        if hits:
            hits.sort(key=lambda p: p.stat().st_size, reverse=True)
            return hits[0]
    raise SystemExit(f"no source video in {work}")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def window_text(words: list[dict], start: float, end: float) -> str:
    parts = [w["text"] for w in words if w["start"] < end and w["end"] > start]
    return norm(" ".join(parts))


def score_window(words: list[dict], start: float, end: float, keywords: list[str]) -> tuple[float, float | None]:
    text = window_text(words, start, end)
    if not text:
        return -1.0, None
    hits = 0
    first = None
    for w in words:
        if w["start"] < start or w["start"] >= end:
            continue
        blob = w["text"].lower()
        if any(k.lower() in blob for k in keywords):
            hits += 1
            if first is None:
                first = w["start"] - start
    if hits == 0:
        return -1.0, None
    word_count = len(text.split())
    if word_count < 8:
        return -1.0, None
    timing = 0.0
    if first is not None:
        if 5 <= first <= 14:
            timing = 6
        elif 2 <= first <= 18:
            timing = 3
        elif first > 24:
            timing = -3
    laugh = 2 if any(x in text for x in ("ನಗ", "ಕಿರುಚ", "ಹಾಹಾ", "lol", "haha")) else 0
    money = 2 if re.search(r"\d", text) else 0
    density = min(word_count / 25.0, 4)
    return hits * 4 + timing + laugh + money + density, first


def candidate_windows(words: list[dict], topic: dict, video_dur: float) -> list[dict]:
    if video_dur < CLIP_SECONDS + 0.5:
        return []
    hits = []
    keys = topic["keywords"]
    for w in words:
        blob = w["text"].lower()
        if any(k.lower() in blob for k in keys):
            hits.append(w["start"])
    if not hits:
        return []
    leads = (10, 8, 12, 6, 15, 4, 18)
    seen = set()
    windows = []
    max_start = max(0.0, video_dur - CLIP_SECONDS)
    for hit in hits:
        for lead in leads:
            start = max(0.0, min(max_start, hit - lead))
            start = snap_start(words, start, max_start)
            key = round(start, 1)
            if key in seen:
                continue
            seen.add(key)
            score, first = score_window(words, start, start + CLIP_SECONDS, keys)
            if score < 8:
                continue
            windows.append(
                {
                    "topic": topic["id"],
                    "title": topic["title"],
                    "hook_kn": topic["hook_kn"],
                    "hook_en": topic["hook_en"],
                    "caption": topic["caption"],
                    "start": start,
                    "end": start + CLIP_SECONDS,
                    "score": round(score, 2),
                    "first_hit": None if first is None else round(first, 2),
                    "sample": window_text(words, start, start + CLIP_SECONDS)[:280],
                }
            )
    windows.sort(key=lambda w: -w["score"])
    return windows[:12]


def snap_start(words: list[dict], start: float, max_start: float) -> float:
    boundary = start
    for w in words:
        if start - 1.4 <= w["start"] <= start + 0.35:
            boundary = w["start"]
            break
    for w in words:
        if w["start"] < boundary < w["end"] - 0.08:
            boundary = w["start"]
            break
    return max(0.0, min(boundary, max_start))


def pick_clips(words: list[dict], video_dur: float) -> list[dict]:
    pools = []
    for topic in TOPICS:
        pools.extend(candidate_windows(words, topic, video_dur))
    pools.sort(key=lambda w: -w["score"])
    chosen: list[dict] = []
    used: set[str] = set()
    for w in pools:
        if w["topic"] in used:
            continue
        if any(abs(w["start"] - c["start"]) < 32 for c in chosen):
            continue
        chosen.append(w)
        used.add(w["topic"])
        if len(chosen) >= MAX_CLIPS:
            break
    return chosen


def group_captions(words: list[dict], start: float, end: float) -> list[dict]:
    chunk: list[dict] = []
    captions: list[dict] = []

    def flush() -> None:
        if not chunk:
            return
        text = " ".join(w["text"] for w in chunk).strip()
        text = re.sub(r"\s+", " ", text)
        if text:
            captions.append({"start": chunk[0]["start"], "end": chunk[-1]["end"], "text": text})
        chunk.clear()

    for w in words:
        if w["end"] <= start or w["start"] >= end:
            continue
        if chunk:
            gap = w["start"] - chunk[-1]["end"]
            length = len(" ".join(x["text"] for x in chunk)) + 1 + len(w["text"])
            span = w["end"] - chunk[0]["start"]
            if gap > 0.45 or length > 24 or span > 2.2:
                flush()
        chunk.append(w)
    flush()
    # Clamp to the clip and drop tiny leftovers.
    out = []
    for c in captions:
        cs = max(c["start"], start)
        ce = min(max(c["end"], cs + 0.35), end)
        if ce - cs < 0.2:
            continue
        out.append({"start": cs - start, "end": ce - start, "text": c["text"]})
    return out


def write_ass(path: Path, clip: dict, captions: list[dict]) -> None:
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {CANVAS_W}
PlayResY: {CANVAS_H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: HookKn,Noto Sans Kannada,68,&H0000F0FF,&H000000FF,&H00000000,&HA0000000,-1,0,0,0,100,100,0,0,3,18,0,8,70,70,78,1
Style: HookEn,Noto Sans,40,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,3,12,0,8,90,90,250,1
Style: Cap,Noto Sans Kannada,52,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,7,0,2,64,64,700,1
Style: Credit,Noto Sans,28,&H00E8E8E8,&H000000FF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,3,0,2,40,40,48,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    lines.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(CLIP_SECONDS)},HookKn,,0,0,0,,{clip['hook_kn']}\n"
    )
    lines.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(CLIP_SECONDS)},HookEn,,0,0,0,,{ass_escape(clip['hook_en'])}\n"
    )
    lines.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(CLIP_SECONDS)},Credit,,0,0,0,,Simran Mahi\n"
    )
    for cap in captions:
        lines.append(
            f"Dialogue: 0,{ass_time(cap['start'])},{ass_time(cap['end'])},Cap,,0,0,0,,{ass_escape(cap['text'])}\n"
        )
    path.write_text("".join(lines), encoding="utf-8")


def render(ffmpeg: str, src: Path, clip: dict, ass_path: Path, fonts: Path, out_path: Path) -> None:
    fc = (
        "[0:v]split=2[vbg][vfg];"
        "[vbg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "gblur=sigma=10,scale=1080:1920:flags=bilinear,eq=brightness=-0.08:saturation=1.15[bg];"
        "[vfg]scale=1080:-2:flags=lanczos[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2-30:format=auto[base];"
        f"[base]ass={ass_path.name}:fontsdir={fonts}[v]"
    )
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{clip['start']:.3f}",
        "-t", f"{CLIP_SECONDS:.3f}",
        "-i", str(src),
        "-filter_complex", fc,
        "-map", "[v]",
        "-map", "0:a:0?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "160k",
        "-ac", "2",
        "-ar", "48000",
        "-af", "loudnorm=I=-14:TP=-1.5:LRA=11,afade=t=in:st=0:d=0.04,afade=t=out:st=29.7:d=0.3",
        "-movflags", "+faststart",
        str(out_path),
    ]
    # Absolute paths have no filtergraph special characters, so they stay unquoted.
    ass_abs = ass_path.resolve().as_posix().replace(":", "\\:")
    fonts_abs = fonts.resolve().as_posix().replace(":", "\\:")
    fc = (
        "[0:v]split=2[vbg][vfg];"
        "[vbg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "gblur=sigma=10,scale=1080:1920:flags=bilinear,eq=brightness=-0.08:saturation=1.15[bg];"
        "[vfg]scale=1080:-2:flags=lanczos[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2-30:format=auto[base];"
        f"[base]ass={ass_abs}:fontsdir={fonts_abs}[v]"
    )
    cmd[cmd.index("-filter_complex") + 1] = fc
    run(cmd)


def poster(ffmpeg: str, clip_path: Path, out_path: Path) -> None:
    run([
        ffmpeg, "-y", "-ss", "4", "-i", str(clip_path),
        "-frames:v", "1", "-q:v", "3", str(out_path),
    ])


def sheet(ffmpeg: str, clip_path: Path, out_path: Path) -> None:
    run([
        ffmpeg, "-y", "-i", str(clip_path),
        "-vf", "fps=1/5,scale=270:-2,tile=6x1",
        "-frames:v", "1", "-q:v", "4", str(out_path),
    ])


def write_sheet(path: Path, clips: list[dict], src_name: str) -> None:
    lines = [
        "# 30-second viral clips",
        "",
        "Source: [Social Media Trolls Nodi Mummy Reaction | Simran Mahi](https://youtu.be/R0zbytysdzs)",
        "",
        "Vertical 9:16, 30.0 seconds, hook on screen, Kannada captions, loudness set for Reels/Shorts.",
        "Credit stays on the clip. These are edits of Simran Mahi's vlog — post with credit, or keep them as drafts.",
        "",
    ]
    ordered = sorted(clips, key=lambda c: c["start"])
    lines.append("Watch order in the vlog: " + " → ".join(c["file"] for c in ordered))
    lines.append("")
    for c in clips:
        m, s = divmod(int(c["start"]), 60)
        lines += [
            f"## {c['file']}",
            "",
            f"- Moment: {c['title']}",
            f"- Vlog time: {m}:{s:02d} – {m + (0 if s < 30 else 1)}:{(s + 30) % 60:02d}",
            f"- On-screen hook: {c['hook_en']}",
            f"- Score: {c['score']}",
            "",
            "**Post caption**",
            "",
            c["caption"],
            "",
            "#SimranMahi #KannadaVlogs #MummyReaction #GoldShopping #KannadaReels",
            "",
            f"Sample of what is said: {c['sample']}",
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")


def write_timeline(path: Path, words: list[dict]) -> None:
    lines = []
    bucket = []
    bucket_t = None
    for w in words:
        if bucket_t is None:
            bucket_t = w["start"]
        if w["start"] - bucket_t > 8 and bucket:
            mm, ss = divmod(int(bucket_t), 60)
            lines.append(f"{mm:02d}:{ss:02d}  " + " ".join(bucket))
            bucket = [w["text"]]
            bucket_t = w["start"]
        else:
            bucket.append(w["text"])
    if bucket and bucket_t is not None:
        mm, ss = divmod(int(bucket_t), 60)
        lines.append(f"{mm:02d}:{ss:02d}  " + " ".join(bucket))
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit("usage: make_viral_clips.py WORK_DIR OUT_DIR FONTS_DIR")
    work = Path(sys.argv[1])
    out = Path(sys.argv[2])
    fonts = Path(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    ffmpeg = ffmpeg_bin()
    src = find_video(work)
    words, sub_name = load_words(work, "kn")
    dur = video_duration(ffmpeg, src)
    print(f"source={src.name} duration={dur:.1f}s subs={sub_name} cues={len(words)}", flush=True)
    write_timeline(out / "timeline.txt", words)
    clips = pick_clips(words, dur)
    if not clips:
        raise SystemExit("no viral windows scored high enough")
    clips.sort(key=lambda c: -c["score"])
    rendered = []
    for i, clip in enumerate(clips, start=1):
        slug = clip["topic"]
        mm, ss = divmod(int(clip["start"]), 60)
        stem = f"{i:02d}_{mm:02d}m{ss:02d}s_{slug}"
        mp4 = out / f"{stem}.mp4"
        tmp = out / f".tmp-{stem}"
        if tmp.exists():
            shutil.rmtree(tmp)
        tmp.mkdir()
        frames = build_frames(clip, group_captions(words, clip["start"], clip["end"]), fonts, tmp)
        print(f"rendering {stem} start={clip['start']:.2f} score={clip['score']} overlays={len(frames)}", flush=True)
        render_with_overlay(ffmpeg, src, clip, frames, mp4)
        poster(ffmpeg, mp4, out / f"{stem}.jpg")
        sheet(ffmpeg, mp4, out / f"{stem}-sheet.jpg")
        clip["file"] = mp4.name
        rendered.append(clip)
        shutil.rmtree(tmp, ignore_errors=True)
    (out / "selection.json").write_text(json.dumps(rendered, ensure_ascii=False, indent=2), encoding="utf-8")
    write_sheet(out / "CLIPS.md", rendered, src.name)
    print(f"wrote {len(rendered)} clips to {out}", flush=True)


if __name__ == "__main__":
    main()
