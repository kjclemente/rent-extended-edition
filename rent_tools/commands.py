"""Register the commands exposed by the Rent tools CLI."""

from . import (
    audio_tracks,
    cache_audio,
    convert_time,
    inspect_audio,
    inspect_fade,
    inspect_tones,
    split_clips,
    validate_inputs,
)


def register_commands(subparsers):
    audio_tracks.register_command(subparsers)
    cache_audio.register_command(subparsers)
    convert_time.register_command(subparsers)
    inspect_audio.register_command(subparsers)
    inspect_fade.register_command(subparsers)
    inspect_tones.register_command(subparsers)
    split_clips.register_command(subparsers)
    validate_inputs.register_command(subparsers)
