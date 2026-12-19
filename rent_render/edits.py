"""Source-relative edit decisions shared by previews and movie assembly."""

from collections.abc import Callable
from dataclasses import dataclass

from rent_shared.config import source_frame_offset
from rent_shared.frame_timing import parse_timestamp_seconds

from .audio import RATE, SAMPLES_PER_FRAME
from .video_transitions import BLACK_FRAMES, FADE_IN, LONG_FADE_OUT, SHORT_FADE_OUT


@dataclass(frozen=True)
class AudioHandoff:
    """Equal-power entrance crossfade on the theatrical clock."""
    first_sample: int
    length: int

    @property
    def stop_sample(self):
        return self.first_sample + self.length


@dataclass(frozen=True)
class AudioPrelap:
    """Independent fades ending at or before the picture return, in samples."""
    fade_out: int
    lead: int
    fade_in: int


@dataclass(frozen=True)
class Dissolve:
    frames: int
    audio_gain: Callable[[float], float]
    outgoing_samples: int


@dataclass(frozen=True)
class FromBlack:
    """Hold black while theatrical audio finishes, then fade in the scene."""
    audio_end_sample: int


@dataclass(frozen=True)
class FadeThroughBlack:
    fade_out: int
    return_delay: int
    return_fade: int


@dataclass(frozen=True)
class CutToBlack:
    audio_resume_sample: int
    black_frames: int = BLACK_FRAMES


@dataclass(frozen=True)
class Insertion:
    """Replace theatrical [cut, resume) with the inclusive deleted range.

    The dissolve uses theatrical frames starting at cut. The return fades
    consume frames starting at resume without changing their source time.
    """
    cut: int
    resume: int
    start_frame: int
    end_frame: int
    entrance: Dissolve | FromBlack | AudioHandoff | None = None
    exit: FadeThroughBlack | CutToBlack | AudioPrelap | None = None
    antialiasing_reference: int | None = None
    focus_center: bool = False

    def __post_init__(self):
        if self.scene_frames < 1:
            raise ValueError("Deleted scene ends before it starts.")
        if isinstance(self.entrance, Dissolve) and self.entrance.frames < 1:
            raise ValueError("A dissolve needs a positive duration.")
        if isinstance(self.entrance, AudioHandoff):
            if self.entrance.length < 2 or self.deleted_audio_start_sample < 0 or self.entrance.first_sample < 0:
                raise ValueError("Audio handoff must fit both source tracks.")
            if self.entrance.first_sample > self.cut * SAMPLES_PER_FRAME:
                raise ValueError("Entrance audio handoff must start by the picture cut.")
            if self.entrance.stop_sample > (self.cut + self.scene_frames) * SAMPLES_PER_FRAME:
                raise ValueError("Scene is too short for the entrance audio handoff.")
        entrance_length = FADE_IN if isinstance(self.entrance, FromBlack) else self.overlap
        if isinstance(self.exit, AudioPrelap):
            if self.exit.fade_out < 2 or not 2 <= self.exit.fade_in <= self.exit.lead:
                raise ValueError("Invalid return audio fades.")
            available = (self.scene_frames - entrance_length) * SAMPLES_PER_FRAME
            if isinstance(self.entrance, AudioHandoff):
                available -= max(0, self.entrance.stop_sample - self.cut * SAMPLES_PER_FRAME)
            if max(self.exit.fade_out, self.exit.lead) > available:
                raise ValueError("Scene is too short for the return audio fades.")
        if self.resume < self.cut + self.overlap:
            raise ValueError("The theatrical return overlaps the entrance.")
        if self.scene_frames < entrance_length:
            raise ValueError("Scene is too short for the entrance.")
        if isinstance(self.exit, FadeThroughBlack):
            if self.exit.fade_out not in (SHORT_FADE_OUT, LONG_FADE_OUT):
                raise ValueError("Choose a 48- or 96-frame fade-out.")
            if self.exit.return_delay < 0 or self.exit.return_fade < 1:
                raise ValueError("Invalid return audio fade.")
            if self.scene_frames < entrance_length + self.exit.fade_out:
                raise ValueError("Scene is too short for the entrance and exit fades.")
        if self.scene_frames <= self.overlap:
            raise ValueError("Scene must extend past the entrance dissolve.")

    @property
    def first_edit_frame(self):
        """Earliest theatrical frame needed for either audio join or the picture cut."""
        first = self.cut
        if isinstance(self.entrance, AudioHandoff):
            first = min(first, self.entrance.first_sample // SAMPLES_PER_FRAME)
        if isinstance(self.exit, AudioPrelap):
            first = min(first, (self.resume * SAMPLES_PER_FRAME - self.exit.lead) // SAMPLES_PER_FRAME)
        return first

    @property
    def return_video_frames(self):
        """Returning frames that must be encoded before stream copying resumes."""
        return FADE_IN if isinstance(self.exit, FadeThroughBlack) else 0

    @property
    def required_follow(self):
        if isinstance(self.exit, FadeThroughBlack):
            return max(self.return_video_frames, self.exit.return_delay + self.exit.return_fade)
        entrance_end = self.entrance.stop_sample if isinstance(self.entrance, AudioHandoff) else 0
        return max(1, (entrance_end + SAMPLES_PER_FRAME - 1) // SAMPLES_PER_FRAME - self.resume)

    @property
    def scene_frames(self):
        return self.end_frame - self.start_frame + 1

    @property
    def deleted_audio_start_sample(self):
        if isinstance(self.entrance, AudioHandoff):
            return self.entrance.first_sample - (self.cut - self.start_frame) * SAMPLES_PER_FRAME
        return self.start_frame * SAMPLES_PER_FRAME

    @property
    def overlap(self):
        return self.entrance.frames if isinstance(self.entrance, Dissolve) else 0

    @property
    def added_frames(self):
        before = BLACK_FRAMES if isinstance(self.entrance, FromBlack) else 0
        after = BLACK_FRAMES if isinstance(self.exit, FadeThroughBlack) else 0
        if isinstance(self.exit, CutToBlack):
            after = self.exit.black_frames
        return self.scene_frames + before + after - (self.resume - self.cut)


@dataclass(frozen=True)
class Window:
    """An insertion and the surrounding theatrical range [first_frame, stop_frame)."""
    edit: Insertion
    first_frame: int
    stop_frame: int

    def __post_init__(self):
        if self.first_frame < 0 or self.lead < 1 or self.follow < 1:
            raise ValueError("Need theatrical context on both sides of the insertion.")
        if self.first_frame > self.edit.first_edit_frame:
            raise ValueError("The theatrical window must include the entire audio handoff.")
        if self.follow < self.edit.required_follow:
            raise ValueError("The theatrical range must include the entire return fade.")

    @property
    def lead(self):
        return self.edit.cut - self.first_frame

    @property
    def follow(self):
        return self.stop_frame - self.edit.resume

    @property
    def output_frames(self):
        return self.stop_frame - self.first_frame + self.edit.added_frames


def audio_sample(config, scene, key):
    timestamp = config["edits"][scene].get(key)
    if not isinstance(timestamp, str):
        raise ValueError(f"Set edits.{scene}.{key} to HH:MM:SS.sss.")
    sample = round(parse_timestamp_seconds(timestamp) * RATE)
    # Each source frame is exactly 2,002 samples at 48 kHz.
    return sample + source_frame_offset(config, "theatrical") * SAMPLES_PER_FRAME


def frame_settings(config, scene, *names):
    edits = config.get("edits")
    table = edits.get(scene) if isinstance(edits, dict) else None
    if not isinstance(table, dict):
        raise ValueError(f"Set [edits.{scene}] in the config.")
    frames = []
    for name in names:
        value = table.get(name)
        if type(value) is not int or value < 0:
            raise ValueError(f"edits.{scene}.{name} must be a nonnegative frame number.")
        source = "theatrical" if name.startswith("theatrical_") else "deleted"
        frame = value + source_frame_offset(config, source)
        if frame < 0:
            raise ValueError(f"offsets.{source}_frames moves edits.{scene}.{name} before frame zero.")
        frames.append(frame)
    return tuple(frames)
