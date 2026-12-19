"""Alternate Ending with an aligned audio lead-in and a hard cut to black."""

from .audio import RATE, SAMPLES_PER_FRAME
from .edits import AudioHandoff, CutToBlack, Insertion, audio_sample, frame_settings
from .video_transitions import BLACK_FRAMES


CROSSFADE_SAMPLES = RATE // 100  # 10 ms centered on the configured handoff


def plan(config):
    cut, resume, start, end = frame_settings(
        config, "alternate_ending", "theatrical_insert_frame", "theatrical_resume_frame",
        "video_start_frame", "video_end_frame",
    )
    center = audio_sample(config, "alternate_ending", "theatrical_audio_handoff_timestamp")
    credits = audio_sample(config, "alternate_ending", "theatrical_audio_resume_timestamp")
    if center + CROSSFADE_SAMPLES // 2 > cut * SAMPLES_PER_FRAME:
        raise ValueError("Audio handoff must finish before the picture cut.")
    if not (resume - BLACK_FRAMES) * SAMPLES_PER_FRAME <= credits <= resume * SAMPLES_PER_FRAME:
        raise ValueError("Credits audio must resume during the black screen or at the first credits frame.")
    if credits < center + CROSSFADE_SAMPLES // 2:
        raise ValueError("Credits audio must follow the alternate audio handoff.")
    return Insertion(
        cut, resume, start, end,
        entrance=AudioHandoff(center - CROSSFADE_SAMPLES // 2, CROSSFADE_SAMPLES),
        exit=CutToBlack(credits),
    )
