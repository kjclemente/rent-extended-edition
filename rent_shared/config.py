"""Load shared project configuration and resolve media paths."""

import os
from pathlib import Path
import tomllib


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = PROJECT_ROOT / "config.toml"
THEATRICAL_MOVIE_KEY = "theatrical_movie"
DELETED_SCENES_KEY = "deleted_scenes"
THEATRICAL_AUDIO_TRACK_KEY = "theatrical_audio_track"


_CONFIG_OPTIONS = {
    "inputs": {THEATRICAL_MOVIE_KEY, DELETED_SCENES_KEY, THEATRICAL_AUDIO_TRACK_KEY},
    "clips": {"enabled"},
    "audio_cache": {"enabled"},
    "movie": {"include_compatibility_track"},
    "video": {"theatrical_letterbox_height", "deleted_letterbox_height"},
    "deleted_video": {
        "goodbye_love": {"enable_facial_antialiasing", "antialiasing_reference_frame"},
    },
    "deleted_audio": {"cutoff_hz"},
    "offsets": {"theatrical_frames", "deleted_frames"},
    "edits": {
        "my_cat_fell": {"enabled", "theatrical_insert_frame", "start_frame", "end_frame"},
        "halloween": {"theatrical_insert_frame", "start_frame", "end_frame"},
        "goodbye_love": {
            "theatrical_end_frame", "theatrical_resume_frame",
            "theatrical_audio_end_timestamp", "theatrical_audio_resume_timestamp",
            "start_frame", "end_frame",
        },
        "she_still_loves_you": {"theatrical_reference_frame", "start_frame", "end_frame"},
        "alternate_ending": {
            "theatrical_insert_frame", "theatrical_resume_frame",
            "theatrical_audio_handoff_timestamp", "theatrical_audio_resume_timestamp",
            "video_start_frame", "video_end_frame",
        },
    },
}


def inside_input_files(path):
    """Protect the project's source directory, including paths through links."""
    inputs = PROJECT_ROOT / "Input Files"
    return path.resolve().is_relative_to(inputs.resolve())


def numbered_path(path):
    """Keep the original name when free, otherwise try (2), (3), ..."""
    candidate = path
    number = 1
    while candidate.exists() or candidate.is_symlink():
        number += 1
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
    return candidate


def publish_file(staging, destination):
    """Publish from a temporary directory on the destination drive without overwriting."""
    if os.name == "nt":
        # Windows rename refuses existing files and works on drives without hard links.
        staging.rename(destination)
    else:
        destination.hardlink_to(staging)


def load_config(config_path):
    try:
        with config_path.open("rb") as config_file:
            config = tomllib.load(config_file)
    except FileNotFoundError as error:
        raise ValueError(f"Config file not found: {config_path}") from error
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise ValueError(f"Invalid TOML in {config_path}: {error}") from error
    _validate_config_options(config, _CONFIG_OPTIONS)
    return config


def _validate_config_options(table, allowed, section=""):
    if not isinstance(table, dict):
        raise ValueError(f"[{section}] must be a TOML table.")
    prefix = f"{section}." if section else ""
    unknown = table.keys() - allowed
    if unknown:
        keys = ", ".join(prefix + key for key in sorted(unknown))
        raise ValueError(f"Unknown config options: {keys}.")
    if isinstance(allowed, dict):
        for key, value in table.items():
            _validate_config_options(value, allowed[key], prefix + key)


def resolve_input_path(config, config_path, key):
    inputs = config.get("inputs")
    value = inputs.get(key) if isinstance(inputs, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Set inputs.{key} to a file path in {config_path}.")

    path = config_path.absolute().parent / "Input Files" / value
    if not path.is_file():
        raise ValueError(f"File not found for inputs.{key}: {path}")
    return path


def preparation_settings(config, config_path, section, default_directory):
    settings = config.get(section, {})
    if not isinstance(settings, dict) or settings.keys() - {"enabled"}:
        raise ValueError(f"Use only enabled in [{section}] in {config_path}.")
    enabled = settings.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError(f"Set {section}.enabled to true or false in {config_path}.")
    return enabled, config_path.absolute().parent / default_directory


def source_frame_offset(config, source):
    offsets = config.get("offsets", {})
    if not isinstance(offsets, dict) or offsets.keys() - {"theatrical_frames", "deleted_frames"}:
        raise ValueError("Use only theatrical_frames and deleted_frames in [offsets].")
    name = f"{source}_frames"
    value = offsets.get(name, 0)
    if type(value) is not int:
        raise ValueError(f"offsets.{name} must be a whole number of frames.")
    return value


def deleted_audio_cutoff_hz(config, sample_rate):
    settings = config.get("deleted_audio", {})
    if not isinstance(settings, dict):
        raise ValueError("[deleted_audio] must be a TOML table.")

    cutoff = settings.get("cutoff_hz", 0)
    if type(cutoff) is not int or cutoff < 0 or cutoff * 2 >= sample_rate:
        raise ValueError(
            f"deleted_audio.cutoff_hz must be a whole number from 0 through {(sample_rate - 1) // 2}. "
            "Use 0 to disable the cutoff."
        )
    return cutoff
