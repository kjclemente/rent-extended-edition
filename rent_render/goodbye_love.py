"""Extended Goodbye Love, including the cemetery and original deleted audio."""

from .facial_antialiasing import reference_frame
from .audio import SAMPLES_PER_FRAME
from .edits import CutToBlack, FromBlack, Insertion, audio_sample, frame_settings
from .video_transitions import BLACK_FRAMES


EXIT_BLACK_FRAMES = 120  # Five nominal seconds at 24 frames per second.


def plan(config):
    last, resume, start, end = frame_settings(
        config, "goodbye_love", "theatrical_end_frame", "theatrical_resume_frame", "start_frame", "end_frame"
    )
    cut = last + 1
    tail = audio_sample(config, "goodbye_love", "theatrical_audio_end_timestamp")
    attack = audio_sample(config, "goodbye_love", "theatrical_audio_resume_timestamp")
    if not cut * SAMPLES_PER_FRAME <= tail < (cut + BLACK_FRAMES) * SAMPLES_PER_FRAME:
        raise ValueError("Goodbye Love theatrical audio must end during the first black screen.")
    if not (resume - EXIT_BLACK_FRAMES) * SAMPLES_PER_FRAME <= attack <= resume * SAMPLES_PER_FRAME:
        raise ValueError("Goodbye Love theatrical audio must resume during the second black screen.")
    if attack <= tail:
        raise ValueError("The theatrical return must follow the last retained audio sample.")
    reference = reference_frame(config, start, end)
    print("Goodbye Love facial anti-aliasing " + (
        "disabled" if reference is None else f"enabled relative to deleted frame {reference}"
    ))
    return Insertion(cut, resume, start, end, entrance=FromBlack(tail),
                     exit=CutToBlack(attack, EXIT_BLACK_FRAMES), antialiasing_reference=reference)
