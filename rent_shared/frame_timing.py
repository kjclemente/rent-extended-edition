"""Convert source frame numbers and elapsed times at the project frame rate."""

from fractions import Fraction
import re


VIDEO_FRAME_RATE = Fraction(24000, 1001)


def frame_to_seconds(frame: int | Fraction) -> Fraction:
    """Return the exact elapsed time for a source frame coordinate."""
    return frame / VIDEO_FRAME_RATE


def seconds_to_frame(seconds: int | Fraction) -> int:
    """Return the nearest zero-based source frame for an elapsed time."""
    return round(seconds * VIDEO_FRAME_RATE)


def parse_frame_reference(value: str) -> int:
    """Read a zero-based frame number or a source-relative timestamp."""
    if re.fullmatch(r"[0-9]+", value):
        return int(value)
    try:
        return seconds_to_frame(parse_timestamp_seconds(value))
    except ValueError as error:
        raise ValueError("Enter a zero-based frame number or an HH:MM:SS[.sss] timestamp.") from error


def parse_timestamp_seconds(value: str) -> Fraction:
    """Parse an elapsed timestamp without rounding it to a frame."""
    timestamp = re.fullmatch(r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9](?:\.[0-9]+)?)", value)
    if timestamp is None:
        raise ValueError("Enter an HH:MM:SS[.sss] timestamp.")
    hours, minutes, seconds = timestamp.groups()
    return int(hours) * 3600 + int(minutes) * 60 + Fraction(seconds)


def frame_to_timestamp(frame: int) -> str:
    """Format a nonnegative source frame as HH:MM:SS.sss for display."""
    return format_timestamp(frame_to_seconds(frame))


def format_timestamp(elapsed: Fraction, decimal_places: int = 3) -> str:
    """Format elapsed time as hours, minutes, seconds, and fractional seconds."""
    scale = 10 ** decimal_places
    ticks = round(elapsed * scale)
    sign = "-" if ticks < 0 else ""
    seconds, fraction = divmod(abs(ticks), scale)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{sign}{hours:02d}:{minutes:02d}:{seconds:02d}.{fraction:0{decimal_places}d}"
