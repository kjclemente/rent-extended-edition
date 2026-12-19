"""Keep the last footstep from My Cat Fell over the returning theatrical shot."""

from .audio import RATE, SAMPLES_PER_FRAME
from .edits import AudioHandoff, Insertion, frame_settings


def plan(config):
    cut, start, end = frame_settings(config, "my_cat_fell", "theatrical_insert_frame", "start_frame", "end_frame")
    join = cut * SAMPLES_PER_FRAME
    ms = RATE // 1000
    return Insertion(
        cut, cut, start, end,
        entrance=AudioHandoff(join - 10 * ms, 20 * ms),
        exit=AudioHandoff(join + 220 * ms, 450 * ms),
    )
