"""Validate configured media before rendering."""

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .config import (
    DELETED_SCENES_KEY,
    THEATRICAL_AUDIO_TRACK_KEY,
    THEATRICAL_MOVIE_KEY,
    load_config,
    resolve_input_path,
)
from .frame_timing import VIDEO_FRAME_RATE
from .media_probe import audio_streams, probe_streams, video_streams


@dataclass(frozen=True)
class ValidatedInputs:
    theatrical_movie: Path
    deleted_scenes: Path
    theatrical_audio_track: int
    theatrical_video: dict
    deleted_video: dict
    theatrical_audio: dict
    deleted_audio: dict


def validate_inputs(config_path, config=None):
    """Probe each input once and retain the selected streams for rendering."""
    config_path = config_path.absolute()
    if config is None:
        config = load_config(config_path)
    theatrical_movie = resolve_input_path(config, config_path, THEATRICAL_MOVIE_KEY)
    deleted_scenes = resolve_input_path(config, config_path, DELETED_SCENES_KEY)

    theatrical_streams = probe_streams(theatrical_movie)
    theatrical_video = _validate_video(theatrical_streams, THEATRICAL_MOVIE_KEY)
    theatrical_audio_track = config["inputs"].get(THEATRICAL_AUDIO_TRACK_KEY)
    theatrical_audio = select_theatrical_audio(audio_streams(theatrical_streams), theatrical_audio_track)

    deleted_streams = probe_streams(deleted_scenes)
    deleted_video = _validate_video(deleted_streams, DELETED_SCENES_KEY)
    deleted_audio = select_deleted_scenes_audio(audio_streams(deleted_streams))

    return ValidatedInputs(
        theatrical_movie=theatrical_movie,
        deleted_scenes=deleted_scenes,
        theatrical_audio_track=theatrical_audio_track,
        theatrical_video=theatrical_video,
        deleted_video=deleted_video,
        theatrical_audio=theatrical_audio,
        deleted_audio=deleted_audio,
    )


def _validate_video(streams, key):
    videos = video_streams(streams)
    if len(videos) != 1:
        raise ValueError(f"inputs.{key} must contain one playable video stream, found {len(videos)}.")

    video = videos[0]
    width, height = video.get("width"), video.get("height")
    field_order = video.get("field_order", "unknown")
    frame_rate = video.get("avg_frame_rate", "unknown")
    try:
        rate_matches = Fraction(frame_rate) == VIDEO_FRAME_RATE
    except (ValueError, ZeroDivisionError):
        rate_matches = False

    if (width, height) != (1920, 1080) or field_order != "progressive" or not rate_matches:
        raise ValueError(
            f"inputs.{key} must be 1920x1080 progressive at 24000/1001 fps. "
            f"FFprobe reported {width}x{height}, {field_order}, {frame_rate} fps."
        )
    return video


def select_theatrical_audio(tracks, track_number):
    """Return the configured theatrical audio stream after checking its layout."""
    key = f"inputs.{THEATRICAL_AUDIO_TRACK_KEY}"
    if type(track_number) is not int or track_number < 1:
        raise ValueError(f"{key} must be a 1-based integer audio track number.")
    if track_number > len(tracks):
        raise ValueError(
            f"{key} selects track {track_number}, but the theatrical movie has "
            f"{len(tracks)} audio track(s). Run list-audio-tracks to see them."
        )

    selected = tracks[track_number - 1]
    layout = selected.get("channel_layout", "unknown")
    channels = selected.get("channels")
    if channels != 6 or layout not in {None, "unknown", "5.1", "5.1(side)"}:
        raise ValueError(
            f"{key} must select a 5.1 track. "
            f"Track {track_number} has {channels} channel(s) and layout {layout}."
        )
    return selected


def select_deleted_scenes_audio(tracks):
    """Return the single stereo track from the deleted-scenes file."""
    source_name = f"inputs.{DELETED_SCENES_KEY}"
    if len(tracks) != 1:
        raise ValueError(f"{source_name} must contain one audio track, found {len(tracks)}.")

    track, = tracks
    if track.get("channels") != 2 or track.get("channel_layout") not in {None, "unknown", "stereo"}:
        raise ValueError(f"{source_name} must contain stereo audio.")
    return track
