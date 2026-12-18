"""Prepare a seekable PCM cache for the selected theatrical audio track."""

import sys

from rent_shared.config import CONFIG_PATH, inside_input_files
from rent_shared.audio_source import resolve_theatrical_audio


def register_command(commands):
    parser = commands.add_parser("cache-audio", help="Decode the theatrical audio track into a reusable PCM cache.")
    parser.set_defaults(handler=run_cache_audio)


def run_cache_audio(args):
    source = resolve_theatrical_audio(CONFIG_PATH, preparing=True)
    directory = source.cache_directory
    if inside_input_files(directory):
        raise ValueError("Choose an audio cache destination outside Input Files/.")
    if directory.exists() or directory.is_symlink():
        try:
            source.validate_cache()
        except (OSError, ValueError) as error:
            print(f"Warning: {error}. Existing destination left unchanged: {directory}", file=sys.stderr)
            return 1
        print(f"Skipping preparation. Audio cache already matches: {directory}")
        return
    print(f"Decoding {source.media_path.name}, audio track {source.track_number}, into {directory}...",
          file=sys.stderr, flush=True)
    count = source.prepare_cache()
    print(f"Cached {count:,} samples per channel in {directory}")
