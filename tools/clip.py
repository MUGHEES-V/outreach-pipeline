"""Draws media/clip.gif, the teaser at the top of the README.

    python tools/clip.py --out media/clip.gif [--mp4 clip.mp4]

The headlines are the clip's own words. Everything in monospace under them is quoted from a real
run: the script runs `python -m outreach demo`, keeps what it prints, and looks up each quote in the
block of output it names. If a quote is not there, the script stops instead of drawing it. The large
faint word behind each beat is the demo day, also looked up in the output. The demo's last line,
which names its temporary folder, is never read.

Needs Pillow and ffmpeg on the PATH. Neither is needed by the pipeline.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "python -m outreach demo"
NAME = "outreach-pipeline"
TAGLINE = "Kill it any time. No email goes out twice."
CREDIT = "Made-up campaign, no real email"
ACCENT = (255, 178, 36)


@dataclass
class Chip:
    block: str  # the start of the "== " heading of the output block that holds the quote
    text: str  # the quote: part of one line of that block
    marks: tuple[str, ...]  # parts of the quote drawn in the accent colour


@dataclass
class Beat:
    headline: str
    chips: tuple[Chip, ...]
    ghost: str = ""
    invert: bool = False
    length: float = 1.9


BEATS = [
    Beat("Kill it mid-send.",
         (Chip("== after the kill", "emails sent: 3 {'pitch': 3}   sent more than once: none",
               ("sent more than once: none",)),), "day 0", invert=True),
    Beat("It carries on.",
         (Chip("== day 0, after restarting", "emails sent: 5 {'pitch': 5}   sent more than once: none",
               ("emails sent: 5", "sent more than once: none")),), "day 0"),
    Beat("Reads the replies.",
         (Chip("== day 2", "pod-balcony=replied(interested)", ("replied(interested)",)),), "day 2"),
    Beat("Chases the quiet ones.",
         (Chip("== day 6", "pod-city=followed_up, pod-soil=followed_up", ("followed_up",)),
          Chip("== day 6", "{'pitch': 5, 'follow_up': 4}", ("'follow_up': 4",))), "day 6"),
    Beat("Hears a no.",
         (Chip("== day 8", "pod-green=replied(declined)", ("replied(declined)",)),), "day 8", invert=True),
    Beat("Wraps itself up.",
         (Chip("== day 14", "{'pitch': 5, 'follow_up': 4, 'wrap_up': 1}", ("'wrap_up': 1",)),
          Chip("== day 14", "campaign: wrapped", ("wrapped",))), "day 14"),
]
CARD = (Chip("== day 14", "sent more than once: none", ("none",)),)

INTRO, OUTRO = 1.2, 2.6  # the name card before the beats, and again after them; the loop joins the two
BG, FG, DIM, CHIP, DARK = (11, 13, 17), (240, 246, 252), (139, 148, 158), (24, 29, 37), (13, 15, 19)
DISPLAY = ["seguibl.ttf", "ariblk.ttf", "Arial Black.ttf", "/System/Library/Fonts/Supplemental/Arial Black.ttf",
           "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
TEXT = ["segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf", "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
MONO = ["consola.ttf", "CascadiaMono.ttf", "Menlo.ttc", "/System/Library/Fonts/Menlo.ttc", "DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"]
MONO_BOLD = ["consolab.ttf", "DejaVuSansMono-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"]


def record() -> list[str]:
    """Run the demo and check that every quote and day in the clip is in what it printed."""
    run = subprocess.run([sys.executable, "-m", "outreach", "demo"], cwd=ROOT, capture_output=True, text=True,
                         check=True)
    lines = run.stdout.split("\n")
    lines = lines[:next(i for i, line in enumerate(lines) if line.startswith("state folder:"))]
    if any(str(Path.home()) in line for line in lines):
        raise SystemExit("clip: the output names a local folder; it will not be drawn")
    blocks: dict[str, list[str]] = {}
    for line in lines:
        if line.startswith("== "):
            blocks[line] = []
        elif blocks:
            blocks[list(blocks)[-1]].append(line.strip())
    for chip in [c for beat in BEATS for c in beat.chips] + list(CARD):
        heads = [h for h in blocks if h.startswith(chip.block)]
        if len(heads) != 1 or not any(chip.text in line for line in blocks[heads[0]]):
            raise SystemExit(f"clip: {chip.text!r} is not in the output block {chip.block!r}")
        if not all(mark in chip.text for mark in chip.marks):
            raise SystemExit(f"clip: a mark is not part of {chip.text!r}")
    for beat in BEATS:
        if beat.ghost and not any(line.startswith(("== " + beat.ghost + ",", beat.ghost + ":")) for line in lines):
            raise SystemExit(f"clip: no output block for {beat.ghost!r}")
    return lines


@lru_cache(maxsize=None)
def font(chain: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for name in chain:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def ease(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return 1 - (1 - p) ** 4


def mix(a: tuple[int, ...], b: tuple[int, ...], k: float) -> tuple[int, ...]:
    return tuple(round(x + (y - x) * k) for x, y in zip(a, b))


@lru_cache(maxsize=None)
def word_mask(word: str, chain: tuple[str, ...], size: int) -> tuple[Image.Image, int]:
    f = font(chain, size)
    ascent, descent = f.getmetrics()
    lead = round(size * 0.08)
    mask = Image.new("L", (round(f.getlength(word)) + 2 * lead, ascent + descent))
    ImageDraw.Draw(mask).text((lead, ascent), word, font=f, fill=255, anchor="ls")
    return mask, lead


def land(img: Image.Image, word: str, chain: tuple[str, ...], size: int, x: float, top: float, colour,
         p: float) -> None:
    """Draw a word rising into its line from below the line's lower edge; p runs from 0 to 1."""
    if p <= 0:
        return
    mask, lead = word_mask(word, chain, size)
    drop = round((1 - ease(p)) * mask.height)
    if drop >= mask.height:
        return
    part = mask.crop((0, 0, mask.width, mask.height - drop))
    x0, y0 = round(x) - lead, round(top) + drop
    img.paste(colour, (x0, y0, x0 + part.width, y0 + part.height), part)


class Look:
    """Sizes and fonts for one frame width; every length is given for 800 pixels and scaled."""

    def __init__(self, width: int):
        self.w, self.h = width, round(width * 9 / 16) // 2 * 2
        self.s = s = width / 800
        self.margin = round(48 * s)
        room = self.w - 2 * self.margin - round(40 * s)
        longest = max(len(c.text) for beat in BEATS for c in beat.chips + CARD)
        size = round(20 * s)
        while size > 8 and font(tuple(MONO), size).getlength("M" * longest) > room:
            size -= 1
        self.mono = font(tuple(MONO), size)
        self.adv = self.mono.getlength("M" * longest) / longest
        self.small_mono = font(tuple(MONO), round(13 * s))
        self.small = font(tuple(TEXT), round(12 * s))

    def headline_size(self, text: str, target: float, cap: float) -> int:
        probe = font(tuple(DISPLAY), 100).getlength(text)
        return max(12, round(min(cap * self.s, 100 * target * self.w / probe)))


def chip_image(look: Look, chip: Chip, m: float) -> Image.Image:
    """The chip at full width, its marks wiped in to the fraction m."""
    s, adv = look.s, look.adv
    bar, pad = max(2, round(3 * s)), round(14 * s)
    w, h = round(bar + 2 * pad + len(chip.text) * adv), round(look.mono.size * 1.9)
    img = Image.new("RGB", (w, h), CHIP)
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, bar - 1, h), fill=ACCENT)
    x0, mid = bar + pad, h / 2
    draw.text((x0, mid), chip.text, font=look.mono, fill=FG, anchor="lm")
    if m <= 0:
        return img
    for mark in chip.marks:
        a = chip.text.find(mark)
        while a >= 0:
            b, reach = a + len(mark), a + m * len(mark)
            left = x0 + a * adv
            draw.rectangle((left, round(h * 0.16), max(left, x0 + reach * adv - 1), round(h * 0.84)), fill=ACCENT)
            for k in range(a, b):
                if k + 0.5 <= reach:
                    draw.text((x0 + k * adv, mid), chip.text[k], font=look.mono, fill=DARK, anchor="lm")
            a = chip.text.find(mark, b)
    return img


def place_chips(img: Image.Image, look: Look, chips, top: float, u: float, start: float) -> None:
    y = top
    for j, chip in enumerate(chips):
        at = start + 0.22 * j
        full = chip_image(look, chip, ease((u - at - 0.3) / 0.25))
        shown = round(full.width * ease((u - at) / 0.22))
        if shown > 0:
            img.paste(full.crop((0, 0, shown, full.height)), (look.margin, round(y)))
        y += full.height + round(10 * look.s)


def chips_height(look: Look, chips) -> float:
    return len(chips) * round(look.mono.size * 1.9) + (len(chips) - 1) * round(10 * look.s)


def frame_chrome(img: Image.Image, look: Look, fg, dim, mark, name: bool) -> None:
    draw = ImageDraw.Draw(img)
    s, y = look.s, round(28 * look.s)
    draw.text((look.margin, y), "$", font=look.small_mono, fill=mark, anchor="lm")
    draw.text((look.margin + look.small_mono.getlength("$ "), y), SOURCE, font=look.small_mono, fill=dim,
              anchor="lm")
    if name:
        draw.text((look.w - look.margin, y), NAME, font=look.small, fill=dim, anchor="rm")
    draw.text((look.w - look.margin, look.h - round(24 * s)), CREDIT, font=look.small, fill=dim, anchor="rm")


def draw_beat(img: Image.Image, look: Look, index: int, u: float) -> None:
    beat = BEATS[index]
    bg, fg = (ACCENT, DARK) if beat.invert else (BG, FG)
    dim = mix(bg, fg, 0.55)
    img.paste(bg, (0, 0, look.w, look.h))
    draw = ImageDraw.Draw(img)
    if beat.ghost:
        ghost = font(tuple(MONO_BOLD), round(look.h * 0.46))
        drift = 0.05 * look.w * u / beat.length
        draw.text((look.w + round(look.margin * 0.3) - drift, look.h - round(36 * look.s)), beat.ghost, font=ghost,
                  fill=mix(bg, fg, 0.07), anchor="rs")
    size = look.headline_size(beat.headline, 0.76, 104)
    f = font(tuple(DISPLAY), size)
    ascent, descent = f.getmetrics()
    gap = round(24 * look.s)
    total = ascent + descent + gap + chips_height(look, beat.chips)
    top = round(56 * look.s) + (look.h - round(106 * look.s) - total) / 2
    words = beat.headline.split(" ")
    for i, word in enumerate(words):
        x = look.margin + f.getlength(" ".join(words[:i]) + (" " if i else ""))
        land(img, word, tuple(DISPLAY), size, x, top, fg, (u - 0.04 - 0.1 * i) / 0.26)
    place_chips(img, look, beat.chips, top + ascent + descent + gap, u, 0.18 + 0.1 * len(words))
    frame_chrome(img, look, fg, dim, fg if beat.invert else ACCENT, True)
    # one tick per beat along the bottom; the current one fills as the beat plays
    n, x0, span, th = len(BEATS), look.margin, round(150 * look.s), max(2, round(3 * look.s))
    gap_t = round(6 * look.s)
    tw = (span - (n - 1) * gap_t) / n
    y = look.h - round(24 * look.s) - th // 2
    for k in range(n):
        a = x0 + k * (tw + gap_t)
        draw.rectangle((a, y, a + tw, y + th), fill=mix(bg, fg, 0.55 if k < index else 0.18))
        if k == index:
            draw.rectangle((a, y, a + tw * min(1.0, u / beat.length), y + th), fill=fg if beat.invert else ACCENT)


def draw_card(img: Image.Image, look: Look, u: float) -> None:
    img.paste(BG, (0, 0, look.w, look.h))
    draw = ImageDraw.Draw(img)
    size = look.headline_size(NAME, 0.7, 84)
    f = font(tuple(DISPLAY), size)
    ascent, descent = f.getmetrics()
    tag = font(tuple(TEXT), round(22 * look.s))
    gap = round(18 * look.s)
    total = ascent + descent + gap + round(tag.size * 1.4) + gap + chips_height(look, CARD)
    top = round(56 * look.s) + (look.h - round(106 * look.s) - total) / 2
    rule = ease(u / 0.3)
    if rule > 0:
        y = top - round(14 * look.s)
        draw.rectangle((look.margin, y, look.margin + rule * 44 * look.s, y + max(2, round(4 * look.s))), fill=ACCENT)
    land(img, NAME, tuple(DISPLAY), size, look.margin, top, FG, (u - 0.05) / 0.3)
    y = top + ascent + descent + gap
    land(img, TAGLINE, tuple(TEXT), tag.size, look.margin, y, mix(BG, FG, 0.78), (u - 0.3) / 0.3)
    place_chips(img, look, CARD, y + round(tag.size * 1.4) + gap, u, 0.6)
    frame_chrome(img, look, FG, DIM, ACCENT, False)


def timeline() -> tuple[list[float], float]:
    starts, t = [], INTRO
    for beat in BEATS:
        starts.append(t)
        t += beat.length
    return starts, t + OUTRO


def frame(t: float, look: Look) -> Image.Image:
    img = Image.new("RGB", (look.w, look.h), BG)
    starts, end = timeline()
    if t < INTRO:
        draw_card(img, look, 99.0)  # the first frame is the finished card, so the still looks complete
    elif t >= end - OUTRO:
        draw_card(img, look, t - (end - OUTRO))
    else:
        i = max(k for k, start in enumerate(starts) if t >= start)
        draw_beat(img, look, i, t - starts[i])
    return img


def encode(width: int, fps: int, args: list[str]) -> int:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("clip: ffmpeg is not on the PATH")
    look = Look(width)
    n = round(timeline()[1] * fps)
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{look.w}x{look.h}",
           "-framerate", str(fps), "-i", "-"] + args
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for i in range(n):
            proc.stdin.write(frame(i / fps, look).tobytes())
        proc.stdin.close()
        if proc.wait():
            raise SystemExit("clip: ffmpeg failed")
    return n


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", required=True, help="the GIF")
    ap.add_argument("--mp4", help="also write an MP4 at 1280 pixels wide")
    args = ap.parse_args()
    record()
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    n = encode(800, 20, ["-vf", "split[a][b];[a]palettegen=stats_mode=full[p];[b][p]paletteuse=dither=none"
                         ":diff_mode=rectangle", "-loop", "0", str(out)])
    print(out, out.stat().st_size, "bytes,", n, "frames")
    if args.mp4:
        n = encode(1280, 30, ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "slow",
                              "-movflags", "+faststart", "-an", args.mp4])
        print(args.mp4, Path(args.mp4).stat().st_size, "bytes,", n, "frames")


if __name__ == "__main__":
    main()
