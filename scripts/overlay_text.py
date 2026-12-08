"""Burn Kannada/English hooks with HarfBuzz shaping.

libass on the cutter image does not shape Kannada, so titles are drawn
here and overlaid as timed transparent frames.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from freetype import Face, FT_LOAD_RENDER
from PIL import Image, ImageDraw, ImageFilter
import uharfbuzz as hb

CANVAS_W = 1080
CANVAS_H = 1920
YELLOW = (255, 214, 0, 255)
WHITE = (255, 255, 255, 255)
BLACK = (0, 0, 0, 255)


def _font(fonts: Path, *parts: str) -> Path:
    hits = []
    for path in fonts.glob("*.ttf"):
        name = path.name.lower()
        if all(part in name for part in parts):
            hits.append(path)
    if not hits:
        raise SystemExit(f"missing font matching {parts} in {fonts}")
    hits.sort(key=lambda p: len(p.name))
    return hits[0]


def _is_kannada(ch: str) -> bool:
    o = ord(ch)
    return 0x0C80 <= o <= 0x0CFF


def script_runs(text: str) -> list[tuple[str, bool]]:
    runs: list[tuple[str, bool]] = []
    current = ""
    current_kn: bool | None = None
    for ch in text:
        if ch.isspace():
            current += ch
            continue
        kn = _is_kannada(ch)
        if current_kn is None:
            current_kn = kn
            current += ch
            continue
        if kn != current_kn:
            runs.append((current, current_kn))
            current = ch
            current_kn = kn
        else:
            current += ch
    if current and current_kn is not None:
        runs.append((current, current_kn))
    elif current:
        runs.append((current, False))
    return runs


def render_line(text: str, font_path: Path, px: int, fill: tuple[int, int, int, int]) -> tuple[Image.Image, int]:
    if not text:
        blank = Image.new("RGBA", (1, px), (0, 0, 0, 0))
        return blank, px
    face = Face(str(font_path))
    face.set_char_size(px * 64)
    font = hb.Font(hb.Face(hb.Blob.from_file_path(str(font_path))))
    font.scale = (px * 64, px * 64)
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf)
    glyphs = []
    pen = 0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        face.load_glyph(info.codepoint, FT_LOAD_RENDER)
        bmp = face.glyph.bitmap
        gimg = None
        if bmp.width and bmp.rows:
            pitch = bmp.pitch
            raw = bytes(bmp.buffer)
            if pitch < 0:
                pitch = -pitch
                raw = b"".join(raw[r * pitch:(r + 1) * pitch] for r in range(bmp.rows - 1, -1, -1))
            rows = [raw[r * pitch:r * pitch + bmp.width] for r in range(bmp.rows)]
            gimg = Image.frombytes("L", (bmp.width, bmp.rows), b"".join(rows))
        glyphs.append((gimg, (pen + pos.x_offset) / 64.0 + face.glyph.bitmap_left, face.glyph.bitmap_top))
        pen += pos.x_advance
    width = max(int(pen / 64) + 4, 1)
    ascent = max((top for _, _, top in glyphs), default=px)
    descent = max(((im.height - top) if im is not None else 0) for im, _, top in glyphs)
    height = max(ascent + descent + 4, 1)
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    for gimg, gx, top in glyphs:
        if gimg is None:
            continue
        colored = Image.new("RGBA", gimg.size, fill)
        colored.putalpha(gimg)
        img.alpha_composite(colored, (int(round(gx)) + 1, int(ascent - top) + 1))
    return img, ascent + 1


def render_mixed(text: str, kn_font: Path, en_font: Path, px: int, fill: tuple[int, int, int, int]) -> Image.Image:
    runs = script_runs(text.strip())
    if not runs:
        return Image.new("RGBA", (1, px), (0, 0, 0, 0))
    pieces = []
    for run, is_kn in runs:
        img, ascent = render_line(run, kn_font if is_kn else en_font, px, fill)
        pieces.append((img, ascent))
    if len(pieces) == 1:
        return pieces[0][0]
    max_ascent = max(ascent for _, ascent in pieces)
    max_descent = max(im.height - ascent for im, ascent in pieces)
    width = sum(im.width for im, _ in pieces)
    canvas = Image.new("RGBA", (max(width, 1), max(max_ascent + max_descent, 1)), (0, 0, 0, 0))
    x = 0
    for im, ascent in pieces:
        canvas.alpha_composite(im, (x, max_ascent - ascent))
        x += im.width
    return canvas


def wrap_text(text: str, kn_font: Path, en_font: Path, px: int, max_width: int) -> list[str]:
    text = " ".join(text.split())
    if not text:
        return []
    if render_mixed(text, kn_font, en_font, px, WHITE).width <= max_width or " " not in text:
        return [text]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        trial = word if not current else f"{current} {word}"
        if render_mixed(trial, kn_font, en_font, px, WHITE).width <= max_width:
            current = trial
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def stack_lines(lines: list[str], kn_font: Path, en_font: Path, px: int, fill, gap: int = 6) -> Image.Image:
    rendered = [render_mixed(line, kn_font, en_font, px, fill) for line in lines if line.strip()]
    if not rendered:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    width = max(im.width for im in rendered)
    height = sum(im.height for im in rendered) + gap * (len(rendered) - 1)
    block = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    y = 0
    for im in rendered:
        block.alpha_composite(im, ((width - im.width) // 2, y))
        y += im.height + gap
    return block


def add_stroke(img: Image.Image, radius: int, color=BLACK) -> Image.Image:
    if radius <= 0:
        return img
    pad = radius + 2
    alpha = Image.new("L", (img.width + pad * 2, img.height + pad * 2), 0)
    alpha.paste(img.getchannel("A"), (pad, pad))
    dilated = alpha
    for _ in range(radius):
        dilated = dilated.filter(ImageFilter.MaxFilter(3))
    stroke = Image.new("RGBA", dilated.size, color)
    stroke.putalpha(dilated)
    canvas = Image.new("RGBA", dilated.size, (0, 0, 0, 0))
    canvas.alpha_composite(stroke, (0, 0))
    canvas.alpha_composite(img, (pad, pad))
    return canvas


def with_pill(img: Image.Image, pad_x: int = 26, pad_y: int = 14, fill=(0, 0, 0, 184)) -> Image.Image:
    w = img.width + pad_x * 2
    h = img.height + pad_y * 2
    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).rounded_rectangle((0, 0, w - 1, h - 1), radius=min(28, h // 2), fill=fill)
    canvas.alpha_composite(img, (pad_x, pad_y))
    return canvas


def fit_width(img: Image.Image, max_w: int) -> Image.Image:
    if img.width <= max_w:
        return img
    scale = max_w / img.width
    return img.resize((max_w, max(1, int(img.height * scale))), Image.Resampling.LANCZOS)


def split_hook(text: str) -> list[str]:
    return [part.strip() for part in text.replace("\\N", "\n").splitlines() if part.strip()]


def compose_frame(hook_kn: Image.Image, hook_en: Image.Image, caption: Image.Image | None, credit: Image.Image) -> Image.Image:
    frame = Image.new("RGBA", (CANVAS_W, CANVAS_H), (0, 0, 0, 0))
    y = 64
    kn = fit_width(with_pill(hook_kn), 980)
    frame.alpha_composite(kn, ((CANVAS_W - kn.width) // 2, y))
    y += kn.height + 14
    en = fit_width(with_pill(hook_en, pad_x=20, pad_y=10, fill=(0, 0, 0, 168)), 980)
    frame.alpha_composite(en, ((CANVAS_W - en.width) // 2, y))
    if caption is not None and caption.width > 2:
        cap = fit_width(caption, 1000)
        # Sit on the lower third of the centered 16:9 picture, not over faces.
        cy = min(1210, 1236) - cap.height
        frame.alpha_composite(cap, ((CANVAS_W - cap.width) // 2, max(980, cy)))
    cred = fit_width(credit, 700)
    frame.alpha_composite(cred, ((CANVAS_W - cred.width) // 2, 1836))
    return frame


def build_frames(clip: dict, captions: list[dict], fonts: Path, tmp: Path) -> list[tuple[Path, float, float]]:
    kn_font = _font(fonts, "kannada", "bold")
    latin = [p for p in fonts.glob("*.ttf") if "kannada" not in p.name.lower() and "extrabold" in p.name.lower()]
    if not latin:
        latin = [p for p in fonts.glob("*.ttf") if "kannada" not in p.name.lower() and "bold" in p.name.lower()]
    if not latin:
        latin = [kn_font]
    en_font = latin[0]

    kn_lines = []
    for part in split_hook(clip["hook_kn"]):
        kn_lines.extend(wrap_text(part, kn_font, en_font, 62, 900))
    en_lines = []
    for part in split_hook(clip["hook_en"]):
        en_lines.extend(wrap_text(part, kn_font, en_font, 40, 900))
    hook_kn = add_stroke(stack_lines(kn_lines, kn_font, en_font, 62, YELLOW, gap=4), 5)
    hook_en = add_stroke(stack_lines(en_lines, kn_font, en_font, 40, WHITE, gap=2), 4)
    credit_img, _ascent = render_line("Simran Mahi", en_font, 30, (232, 232, 232, 255))
    credit = add_stroke(credit_img, 3)

    spans: list[tuple[float, float, str | None]] = []
    cursor = 0.0
    for cap in captions:
        start = max(0.0, min(30.0, cap["start"]))
        end = max(start, min(30.0, cap["end"]))
        if start > cursor + 0.05:
            spans.append((cursor, start, None))
        if end > start:
            spans.append((start, end, cap["text"]))
        cursor = max(cursor, end)
    if cursor < 29.95:
        spans.append((cursor, 30.0, None))
    if not spans:
        spans = [(0.0, 30.0, None)]

    frames = []
    for i, (start, end, text) in enumerate(spans):
        caption_img = None
        if text:
            lines = wrap_text(text, kn_font, en_font, 46, 960)
            caption_img = add_stroke(stack_lines(lines, kn_font, en_font, 46, WHITE, gap=4), 5)
        frame = compose_frame(hook_kn, hook_en, caption_img, credit)
        path = tmp / f"ov_{i:03d}.png"
        frame.save(path, "PNG")
        frames.append((path, start, end))
    return frames


def render_with_overlay(ffmpeg: str, src: Path, clip: dict, frames: list[tuple[Path, float, float]], out_path: Path) -> None:
    # One alpha track is much faster than looping a PNG per caption line.
    tmp = frames[0][0].parent
    concat = tmp / "overlay.ffconcat"
    lines = ["ffconcat version 1.0"]
    for path, start, end in frames:
        lines.append(f"file '{path.resolve().as_posix()}'")
        lines.append(f"duration {max(0.05, end - start):.3f}")
    lines.append(f"file '{frames[-1][0].resolve().as_posix()}'")
    concat.write_text("\n".join(lines) + "\n", encoding="utf-8")
    overlay = tmp / "overlay.mov"
    pack = subprocess.run(
        [
            ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
            "-c:v", "qtrle", "-pix_fmt", "argb", "-r", "8", str(overlay),
        ],
        text=True,
        capture_output=True,
    )
    if pack.returncode != 0:
        raise SystemExit(pack.stderr[-3000:])
    fc = (
        "[0:v]split=2[vbg][vfg];"
        "[vbg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "gblur=sigma=8,scale=1080:1920:flags=bilinear,eq=brightness=-0.08:saturation=1.15[bg];"
        "[vfg]scale=1080:-2:flags=bilinear[fg];"
        "[bg][fg]overlay=(W-w)/2:(H-h)/2-30:format=auto[base];"
        "[base][1:v]overlay=0:0:format=auto[v]"
    )
    cmd = [
        ffmpeg, "-y",
        "-ss", f"{clip['start']:.3f}",
        "-t", "30",
        "-i", str(src),
        "-i", str(overlay),
        "-filter_complex", fc,
        "-map", "[v]",
        "-map", "0:a:0?",
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-r", "30",
        "-c:a", "aac",
        "-b:a", "128k",
        "-ac", "2",
        "-ar", "44100",
        "-af", "volume=1.6,alimiter=limit=0.95,afade=t=out:st=29.7:d=0.3",
        "-movflags", "+faststart",
        "-t", "30",
        str(out_path),
    ]
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        raise SystemExit(proc.stderr[-4000:])
