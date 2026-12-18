"""Resolve source-relative frame ranges to the files that contain them."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
import sys

from .clips import clip_settings, iter_clip_ranges, read_clip_boundaries
from .config import THEATRICAL_MOVIE_KEY, resolve_input_path


@dataclass(frozen=True)
class FrameSource:
    media_path: Path
    clips_directory: Path | None = None

    @property
    def uses_clips(self) -> bool:
        return self.clips_directory is not None

    def iter_ranges(self, start_frame: int, count: int) -> Iterator[tuple[Path, int, int]]:
        """Yield each file path, local start frame, and count in source order."""
        if self.clips_directory is None:
            yield self.media_path, start_frame, count
            return

        try:
            boundaries = read_clip_boundaries(self.clips_directory, self.media_path)
        except (OSError, ValueError) as error:
            print(f"Warning: {error} Using original video.", file=sys.stderr)
            yield self.media_path, start_frame, count
            return
        frame_count = boundaries[-1]
        if start_frame >= frame_count:
            raise ValueError(f"No video frames found at or after source frame {start_frame} in {self.media_path}.")

        end_frame = min(frame_count, start_frame + count)
        yield from iter_clip_ranges(self.clips_directory, boundaries, start_frame, end_frame)


def resolve_frame_source(config, config_path, source_key) -> FrameSource:
    """Choose the configured video source and apply clip settings for theatrical video."""
    media_path = resolve_input_path(config, config_path, source_key)
    if source_key == THEATRICAL_MOVIE_KEY:
        enabled, directory = clip_settings(config, config_path)
        if enabled and (directory.exists() or directory.is_symlink()):
            return FrameSource(media_path, directory)
    return FrameSource(media_path)
