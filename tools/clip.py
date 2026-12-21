"""Draws media/clip.gif, the loop at the top of the README.

    python tools/clip.py --out media/clip.gif [--mp4 clip.mp4]

The text on screen is not typed by hand. The script runs `python -m outreach demo`, keeps what it
prints and draws it into terminal frames. The output appears one day at a time so that it can be
read; the demo itself prints it in well under a second. The clip stops before the demo's last line,
which names the temporary folder it used. Lines longer than the terminal are wrapped at a space.

Needs Pillow and ffmpeg on the PATH. Neither is needed by the pipeline.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
COMMAND = "python -m outreach demo"

COLS, ROWS = 96, 20
TITLE = "outreach-pipeline"
CREDIT = "Made-up campaign, no real email"
FINAL_PROMPT = False
END = 14.4
# when each block of the output appears: the kill, the restart, days 2, 6 and 8, day 14
BLOCK_AT = [1.4, 4.2, 6.8, 8.6, 10.2, 11.6]
CAPTIONS = [
    (0.2, 4.2, "Killed on purpose after the third email"),
    (4.2, 6.8, "Restarted: two more emails, none sent twice"),
    (6.8, 8.6, "Replies are read and labelled"),
    (8.6, 11.6, "Follow-ups go to those who have not answered"),
    (11.6, END, "Wrapped up, and no email was sent twice"),
]
# (start, end, text in the row, span): span "row" marks the whole row, "text" only the text itself.
# Only the lowest row that contains the text is marked.
HIGHLIGHTS = [
    (1.6, 4.2, "sent more than once: none", "text"),
    (4.4, 6.8, "sent more than once: none", "text"),
    (7.0, 8.6, "replied(interested)", "text"),
    (8.8, 10.2, "'follow_up': 4", "text"),
    (11.8, END, "campaign: wrapped", "text"),
    (11.8, END, "sent more than once: none", "text"),
]

BG, BAR, RULE = (13, 17, 23), (22, 27, 34), (48, 54, 61)
TEXT, BRIGHT, PROMPT, DIM = (201, 209, 217), (240, 246, 252), (63, 185, 80), (139, 148, 158)
MARK = (33, 62, 99)
DARK = (17, 20, 24)
MONO = ["consola.ttf", "C:/Windows/Fonts/consola.ttf", "CascadiaMono.ttf", "Menlo.ttc",
        "/System/Library/Fonts/Menlo.ttc", "DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]


@dataclass
class Step:
    command: str
    output: list[str]
    typing_at: float
    output_at: float
    groups: list[tuple[float, int]] = field(default_factory=list)  # (time, lines shown from then on)


def record() -> list[Step]:
    """Run the demo and split its output into the blocks that appear one after another."""
    run = subprocess.run([sys.executable, "-m", "outreach", "demo"], cwd=ROOT, capture_output=True, text=True,
                         check=True)
    lines = run.stdout.rstrip("\n").split("\n")
    cut = next(i for i, line in enumerate(lines) if line.startswith("state folder:"))
    lines = lines[:cut]
    while lines and lines[-1] == "":
        lines.pop()
    if any(str(Path.home()) in line for line in lines):
        raise SystemExit("clip: the output names a local folder; it will not be drawn")
    heads = [i for i, line in enumerate(lines) if line.startswith("== ")]
    if len(heads) != len(BLOCK_AT):
        raise SystemExit(f"clip: expected {len(BLOCK_AT)} blocks in the demo output, found {len(heads)}")
    ends = heads[1:] + [len(lines)]
    groups = [(at, end) for at, end in zip(BLOCK_AT, ends)]
    return [Step(COMMAND, lines, 0.5, BLOCK_AT[0], groups)]


def ramp(t: float, start: float, length: float = 0.2) -> float:
    return min(1.0, max(0.0, (t - start) / length))


def mono_font(width: int) -> tuple[ImageFont.FreeTypeFont, float]:
    room = width - 2 * round(14 * width / 800)
    for name in MONO:
        try:
            font = ImageFont.truetype(name, 20)
        except OSError:
            continue
        size = 20 * room / font.getlength("M" * COLS)
        font = ImageFont.truetype(name, size)
        while font.getlength("M" * COLS) > room:  # hinting can round each character's width up
            size -= 0.25
            font = ImageFont.truetype(name, size)
        return font, font.getlength("M" * COLS) / COLS
    raise SystemExit("clip: no monospace font found; add one to MONO")


def visible(step: Step, t: float) -> int:
    groups = step.groups or [(step.output_at, len(step.output))]
    shown = 0
    for at, upto in groups:
        if t >= at:
            shown = min(upto, shown + int((t - at) * 90) + 1) if upto > shown else shown
    return shown


def screen(steps: list[Step], t: float) -> tuple[list[tuple[str, str]], bool]:
    """The lines on screen at time t as (text, kind), and whether the last line shows a cursor."""
    lines: list[tuple[str, str]] = []
    for step in steps:
        if t < step.typing_at:
            break
        rate = max(40.0, len(step.command) / 0.8)
        lines.append((step.command[: int((t - step.typing_at) * rate)], "command"))
        if t < step.output_at:
            return lines, True
        shown = visible(step, t)
        lines += [(line, "output") for line in step.output[:shown]]
        if shown < len(step.output):
            return lines, False
    if FINAL_PROMPT or not lines:
        lines.append(("", "command"))
        return lines, True
    return lines, False


def wrap(lines: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Break lines longer than COLS at the last space that fits; the rest keeps the line's indent."""
    rows = []
    for text, kind in lines:
        room = COLS - 2 if kind == "command" else COLS
        indent = " " * (len(text) - len(text.lstrip(" ")))
        first = True
        while len(text) > room:
            cut = text.rfind(" ", len(indent) + 1, room + 1)
            cut = room if cut <= len(indent) else cut
            rows.append((text[:cut].rstrip(), kind if first else "output"))
            text, first = indent + text[cut:].lstrip(" "), False
        rows.append((text, kind if first else "output"))
    return rows


def frame(t: float, steps: list[Step], width: int, fonts) -> Image.Image:
    mono, adv, caption_font, small_font = fonts
    s = width / 800
    bar, pad, line_h = round(26 * s), round(14 * s), round(mono.size * 1.32)
    area = bar + 2 * pad + ROWS * line_h
    height = area + round(58 * s)
    height += height % 2
    img = Image.new("RGB", (width, height), DARK)
    draw = ImageDraw.Draw(img, "RGBA")
    draw.rectangle((0, 0, width, area), fill=BG)
    draw.rectangle((0, 0, width, bar), fill=BAR)
    draw.line((0, bar, width, bar), fill=RULE)
    draw.line((0, area, width, area), fill=RULE)
    draw.text((width / 2, bar / 2), TITLE, font=small_font, fill=DIM, anchor="mm")
    lines, cursor = screen(steps, t)
    rows = wrap(lines)[-ROWS:]
    top = bar + pad
    for start, end, needle, span in HIGHLIGHTS:
        alpha = min(ramp(t, start), 1 - ramp(t, end - 0.2)) if end < END else ramp(t, start)
        hits = [r for r, (text, kind) in enumerate(rows) if kind == "output" and needle in text]
        if alpha <= 0 or not hits:
            continue
        r = hits[-1]
        text = rows[r][0]
        a, b = (text.index(needle), text.index(needle) + len(needle)) if span == "text" else (0, len(text))
        box = (pad + a * adv - 3 * s, top + r * line_h, pad + b * adv + 3 * s, top + (r + 1) * line_h - 1)
        draw.rectangle(box, fill=MARK + (round(255 * alpha),))
    for r, (text, kind) in enumerate(rows):
        y = top + r * line_h + line_h / 2
        if kind == "command":
            draw.text((pad, y), "$", font=mono, fill=PROMPT, anchor="lm")
            draw.text((pad + 2 * adv, y), text, font=mono, fill=BRIGHT, anchor="lm")
        else:
            draw.text((pad, y), text, font=mono, fill=TEXT, anchor="lm")
    if cursor and rows:
        r = len(rows) - 1
        col = len(rows[r][0]) + (2 if rows[r][1] == "command" else 0)
        y0 = top + r * line_h + round(line_h * 0.12)
        draw.rectangle((pad + col * adv, y0, pad + (col + 1) * adv - 1, y0 + round(line_h * 0.76)), fill=TEXT)
    mid = area + (height - area) / 2
    for start, end, text in CAPTIONS:
        alpha = min(ramp(t, start), 1 - ramp(t, end - 0.2)) if end < END else ramp(t, start)
        if alpha > 0:
            draw.text((round(18 * s), mid), text, font=caption_font, fill=(242, 242, 242, round(255 * alpha)),
                      anchor="lm")
    draw.text((width - round(14 * s), mid), CREDIT, font=small_font, fill=(150, 156, 163), anchor="rm")
    return img


def encode(steps: list[Step], width: int, fps: int, args: list[str]) -> int:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("clip: ffmpeg is not on the PATH")
    mono, adv = mono_font(width)
    s = width / 800
    fonts = (mono, adv, ImageFont.load_default(size=round(21 * s)), ImageFont.load_default(size=round(12 * s)))
    first = frame(0, steps, width, fonts)
    n = round(END * fps)
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{first.width}x{first.height}",
           "-framerate", str(fps), "-i", "-"] + args
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for i in range(n):
            proc.stdin.write(frame(i / fps, steps, width, fonts).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise SystemExit("clip: ffmpeg failed")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="the GIF")
    ap.add_argument("--mp4", help="also write an MP4 at 1280 pixels wide")
    args = ap.parse_args()
    steps = record()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = encode(steps, 800, 12, ["-vf", "split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=none"
                                ":diff_mode=rectangle", "-loop", "0", str(out)])
    print(out, out.stat().st_size, "bytes,", n, "frames")
    if args.mp4:
        n = encode(steps, 1280, 24, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "slow",
                                     "-movflags", "+faststart", "-an", args.mp4])
        print(args.mp4, Path(args.mp4).stat().st_size, "bytes,", n, "frames")


if __name__ == "__main__":
    main()
