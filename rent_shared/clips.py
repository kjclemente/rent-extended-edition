"""Configuration and zero-based frame ranges for prepared theatrical clips."""

from bisect import bisect_right
import json

from .config import preparation_settings
from .media_probe import file_signature, source_signature


CLIP_PATTERN = "clip-%06d.mkv"
CLIP_MANIFEST = "manifest.json"
DEFAULT_CLIP_DIRECTORY = "Theatrical Clips"
_MANIFEST_FIELDS = {"source", "clip_start_frames", "frame_count", "files"}


def clip_settings(config, config_path):
    return preparation_settings(config, config_path, "clips", DEFAULT_CLIP_DIRECTORY)


def read_clip_boundaries(directory, media_path):
    path = directory / CLIP_MANIFEST
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"Could not read clip manifest {path}. Prepare clips with split-clips.") from error
    if not isinstance(manifest, dict) or manifest.keys() != _MANIFEST_FIELDS:
        raise ValueError(f"Invalid clip manifest {path}. Prepare clips with split-clips.")
    if manifest["source"] != source_signature(media_path):
        raise ValueError(f"Clips in {directory} were prepared for a different or changed source. Prepare a new set with split-clips.")
    frame_count = manifest["frame_count"]
    if type(frame_count) is not int or frame_count < 1:
        raise ValueError(f"Invalid frame count in clip manifest {path}.")
    starts = manifest["clip_start_frames"]
    if (
        not isinstance(starts, list) or not starts
        or any(type(start) is not int for start in starts)
        or starts[0] != 0 or starts[-1] >= frame_count
        or any(first >= second for first, second in zip(starts, starts[1:]))
    ):
        raise ValueError(f"Invalid clip boundaries in manifest {path}. Prepare clips with split-clips.")
    files = manifest["files"]
    if not isinstance(files, list) or len(files) != len(starts):
        raise ValueError(f"Invalid clip file list in {path}.")
    for index, signature in enumerate(files):
        clip = directory / (CLIP_PATTERN % index)
        if not clip.is_file() or not clip.stat().st_size or file_signature(clip) != signature:
            raise ValueError(f"Missing, empty or changed clip: {clip}.")
    return [*starts, frame_count]


def iter_clip_ranges(directory, boundaries, start_frame, end_frame):
    """Yield each clip path, local start frame, and count for the requested range."""
    clip_index = bisect_right(boundaries, start_frame) - 1
    while start_frame < end_frame:
        local_start = start_frame - boundaries[clip_index]
        stop = min(end_frame, boundaries[clip_index + 1])
        yield directory / (CLIP_PATTERN % clip_index), local_start, stop - start_frame
        start_frame = stop
        clip_index += 1
