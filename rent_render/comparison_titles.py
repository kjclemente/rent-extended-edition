"""Typeset static comparison cards and edition labels using FFmpeg's FreeType renderer."""

import os
from pathlib import Path

from rent_shared.ffmpeg import ffmpeg

WIDTH = 1920
HEIGHT = 1080
HEADING = (56, "semibold", 255)
LABEL = (32, "medium", 221)
OPENING = (("RENT (2005)", 72, "semibold", 255), ("Extended Edition", *HEADING),
           ("Deleted Scene Integration", 42, "regular", 204))
ENDING_OPENING = (OPENING[0], ("Alternate Ending Comparison", *HEADING))
OMISSION = (("Mid-scene footage omitted", 32, "regular", 204),)
OPENING_GAPS = (36, 48)


def arial():
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for directory in (fonts, Path("/Library/Fonts"), Path("/System/Library/Fonts/Supplemental"),
                      Path("/usr/share/fonts/truetype/msttcorefonts")):
        for filename in ("arial.ttf", "Arial.ttf"):
            path = directory / filename
            if path.is_file():
                return "fontfile='" + path.as_posix().replace(":", r"\:") + "'"
    return "font='Arial'"


def line_pixels(text, size, weight, gray):
    # Measure the ink itself so the line spacing and right margin exclude glyph bearings.
    # Simulate intermediate Arial weights at 4x so only the regular face is required.
    height = size + 24
    stroke = {"regular": 0, "medium": 1, "semibold": 2}[weight]
    ink = f"borderw={stroke}:bordercolor=white:"
    text = text.replace(":", r"\:")
    graph = (f"color=black:s={WIDTH * 4}x{height * 4},format=gray,"
             f"drawtext={arial()}:fontsize={size * 4}:{ink}fontcolor=white:"
             f"text='{text}':expansion=none:x=(w-tw)/2:y=(h-th)/2,"
             f"scale={WIDTH}:{height}:flags=area,format=gray")
    mask = ffmpeg("-f", "lavfi", "-i", graph, "-frames:v", 1, "-f", "rawvideo", "-")
    rows = [mask[i:i + WIDTH] for i in range(0, len(mask), WIDTH)]
    visible = [i for i, row in enumerate(rows) if row.strip(b"\0")]
    if not visible:
        raise ValueError("Could not render comparison text. Check the Arial font installation.")
    rows = rows[visible[0]:visible[-1] + 1]
    left = WIDTH - max(len(row.lstrip(b"\0")) for row in rows)
    right = max(len(row.rstrip(b"\0")) for row in rows)
    if left == 0 or right == WIDTH:
        raise ValueError("Comparison text is too wide for the picture.")
    levels = bytes(round(i * gray / 255) for i in range(256))
    return [row[left:right].translate(levels) for row in rows]


def write_title(path, lines, *, bar=None):
    """Create a single grayscale image. Labels occupy only the lower letterbox bar."""
    height = HEIGHT if bar is None else bar
    images = [line_pixels(*line) for line in lines]
    gaps = OPENING_GAPS[:len(images) - 1]
    y = (height - sum(map(len, images)) - sum(gaps)) // 2
    if y < 0:
        raise ValueError("The theatrical letterbox bar is too small for the edition label.")
    image = bytearray(WIDTH * height)
    for rows, gap in zip(images, (*gaps, 0), strict=True):
        width = len(rows[0])
        x = (WIDTH - width) // 2 if bar is None else WIDTH - 48 - width
        for row in rows:
            pos = y * WIDTH + x
            image[pos:pos + width] = row
            y += 1
        y += gap
    path.write_bytes(f"P5\n{WIDTH} {height}\n255\n".encode() + image)
    return path
