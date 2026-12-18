"""Dissolve into She Still Loves You and fade through black on return."""

from .audio import SAMPLES_PER_FRAME
from .audio_transitions import raised_cosine
from .edits import Dissolve, FadeThroughBlack, Insertion, frame_settings
from .video_transitions import SHORT_FADE_OUT


def street_gain(position):
    return raised_cosine(position) ** 1.5


def plan(config):
    reference, start, end = frame_settings(
        config, "she_still_loves_you", "theatrical_reference_frame", "start_frame", "end_frame"
    )
    cut = reference - 260
    resume = reference - 157
    if cut < 1:
        raise ValueError("The projector reference must leave room for the entrance.")
    # The whisper ends 379512 samples before the reference (01:58:25.700).
    whisper_stop = reference * SAMPLES_PER_FRAME - 379512
    return Insertion(
        cut, resume, start, end,
        entrance=Dissolve(72, street_gain, whisper_stop - cut * SAMPLES_PER_FRAME),
        exit=FadeThroughBlack(fade_out=SHORT_FADE_OUT, return_delay=6, return_fade=36),
    )
