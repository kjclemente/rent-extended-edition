"""Fade the laughter from Angel and Collins into the theatrical audio before the cut."""

from .audio import RATE, SAMPLES_PER_FRAME
from .edits import AudioHandoff, AudioPrelap, Insertion, frame_settings


def enabled(config):
    value = config.get("edits", {}).get("my_cat_fell", {}).get("enabled", True)
    if type(value) is not bool:
        raise ValueError("edits.my_cat_fell.enabled must be true or false.")
    return value


def plan(config):
    cut, start, end = frame_settings(config, "my_cat_fell", "theatrical_insert_frame", "start_frame", "end_frame")
    join = cut * SAMPLES_PER_FRAME
    ms = RATE // 1000
    return Insertion(
        cut, cut, start, end,
        entrance=AudioHandoff(join - 10 * ms, 20 * ms),
        # The theatrical track reaches full level 15 ms before the picture returns.
        exit=AudioPrelap(fade_out=14 * SAMPLES_PER_FRAME, lead=310 * ms, fade_in=295 * ms),
        focus_center=True,
    )
