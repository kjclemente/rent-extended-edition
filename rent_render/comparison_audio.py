"""Fade comparison excerpt boundaries without altering internal film transitions."""

from array import array
from tempfile import TemporaryFile

from .audio import CHANNELS, SAMPLES_PER_FRAME
from .audio_transitions import fade
from .comparison_plan import OMISSION_FRAMES
from .movie_audio import FRAME_BYTES, SAMPLE_BYTES
from .timeline import ANTI_CLICK, write_audio


OMISSION_FADE = 3 * SAMPLES_PER_FRAME


def copy_samples(source, soundtrack, count):
    """Stream the untouched interior in bounded chunks. Counts are per channel."""
    while count:
        chunk = min(count, 96 * SAMPLES_PER_FRAME)
        data = source.read(chunk * SAMPLE_BYTES)
        if len(data) != chunk * SAMPLE_BYTES:
            raise ValueError("Audio ends before the comparison excerpt.")
        soundtrack.write(data)
        count -= chunk


def write_fade(source, soundtrack, length, *, fade_in):
    data = array("d")
    try:
        data.fromfile(source, length * CHANNELS)
    except EOFError as error:
        raise ValueError("Audio ends before the comparison fade.") from error
    fade(data, CHANNELS, 0, length, fade_in=fade_in)
    data.tofile(soundtrack)


def write_excerpts(source, ranges, soundtrack):
    """Use one fade per edge. Only edges facing an omission get the longer fade."""
    for index, clip in enumerate(ranges):
        fade_in = OMISSION_FADE if index else ANTI_CLICK
        fade_out = ANTI_CLICK if index == len(ranges) - 1 else OMISSION_FADE
        interior = len(clip) * SAMPLES_PER_FRAME - fade_in - fade_out
        if interior < 0:
            raise ValueError("Comparison excerpt is too short for its fades.")
        if index:
            soundtrack.write(bytes(OMISSION_FRAMES * FRAME_BYTES))
        source.seek(clip.start * FRAME_BYTES)
        write_fade(source, soundtrack, fade_in, fade_in=True)
        copy_samples(source, soundtrack, interior)
        write_fade(source, soundtrack, fade_out, fade_in=False)


def write_edition_audio(audio, window, context, ranges, soundtrack, directory, *, extended):
    with TemporaryFile(dir=directory) as raw:
        if extended:
            # Include the early audio handoff, then trim on the picture clock.
            write_audio(audio, window, raw, context=context)
        else:
            context.tofile(raw)
        write_excerpts(raw, ranges, soundtrack)
