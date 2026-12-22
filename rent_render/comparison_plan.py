"""Comparison ranges on the original and locally edited timelines. Stops are exclusive."""

from dataclasses import dataclass
import re

from rent_shared.ffmpeg import ffmpeg
from rent_shared.frame_timing import seconds_to_frame

from .edits import FadeThroughBlack, FromBlack, Window
from .smart_video import seek
from .video_transitions import BLACK_FRAMES, FRAME_CLOCK

CONTEXT = 96
OMISSION_FRAMES = 30


@dataclass(frozen=True)
class Comparison:
    window: Window
    theatrical: tuple[range, ...]
    extended: tuple[range, ...]


def credits_black_frames(movie, resume):
    """Count the near-zero tail of the theatrical fade just before the credits."""
    # The Blu-ray still has one level of compression noise after fading to black.
    count = min(resume, seconds_to_frame(15))
    levels = []
    for path, first, size in movie.iter_ranges(resume - count, count):
        args = ["-ss", seek(first)] if path == movie.media_path else []
        start = 0 if args else first
        data = ffmpeg(*args, "-i", path, "-map", "0:V:0",
                      "-vf", f"trim=start_frame={start}:end_frame={start + size},{FRAME_CLOCK},signalstats,"
                      "metadata=mode=print:key=lavfi.signalstats.YMAX:file=-", "-f", "null", "-")
        levels.extend(re.findall(rb"lavfi.signalstats.YMAX=(\d+)", data))
    if len(levels) != count:
        raise ValueError("Could not measure all frames before the theatrical credits.")
    for frames, level in enumerate(reversed(levels)):
        if int(level) > 17:
            return frames
    raise ValueError("Could not find the last picture before the theatrical credits.")


def excerpts(first, entrance_stop, exit_start, stop):
    if entrance_stop >= exit_start:
        return (range(first, stop),)
    return range(first, entrance_stop), range(exit_start, stop)


def comparison_plan(edit, *, ending_black=None, private=False):
    # Use the same source frame for both versions, including the middle of a dissolve.
    middle = edit.cut + edit.overlap // 2
    first = middle - CONTEXT
    # The fade filters produce an all-black endpoint in addition to each hold.
    fade_return = isinstance(edit.exit, FadeThroughBlack)
    stop = edit.resume + CONTEXT + int(fade_return)
    window = Window(edit, min(first, edit.first_edit_frame), max(stop, edit.resume + edit.required_follow))
    base = window.first_frame
    start = first - base
    resume = edit.resume - base
    end = resume + edit.added_frames
    if private:
        return Comparison(window, (range(start, resume + CONTEXT),), (range(start, end + CONTEXT),))

    entrance_stop = middle - base + CONTEXT
    if ending_black is not None:
        theatrical = excerpts(start, entrance_stop, resume - ending_black - CONTEXT, resume + CONTEXT)
    elif isinstance(edit.entrance, FromBlack):
        # The original black interval is the whole gap between the retained shots.
        theatrical = (range(start, resume + CONTEXT),)
        entrance_stop += BLACK_FRAMES + 1
    else:
        theatrical = (range(start, entrance_stop),)

    exit_black = BLACK_FRAMES + 1 if fade_return else getattr(edit.exit, "black_frames", 0)
    extended = excerpts(start, entrance_stop, end - exit_black - CONTEXT, end + CONTEXT + int(fade_return))
    return Comparison(window, theatrical, extended)
