"""Probe and list audio tracks in media files."""

from rent_shared.config import CONFIG_PATH, THEATRICAL_MOVIE_KEY, load_config, resolve_input_path
from rent_shared.media_probe import audio_streams, probe_streams


def register_command(commands):
    parser = commands.add_parser("list-audio-tracks", help="List theatrical audio tracks.")
    parser.set_defaults(handler=run_list_audio_tracks)


def run_list_audio_tracks(args):
    config_path = CONFIG_PATH.absolute()
    config = load_config(config_path)
    movie_path = resolve_input_path(config, config_path, THEATRICAL_MOVIE_KEY)
    list_audio_tracks(movie_path)


def list_audio_tracks(movie_path):
    tracks = audio_streams(probe_streams(movie_path))
    if not tracks:
        raise ValueError(f"No audio tracks found in {movie_path}.")

    print(f"Audio tracks in {movie_path.name} (1-based):")
    for number, track in enumerate(tracks, start=1):
        tags = {key.lower(): value for key, value in track.get("tags", {}).items()}
        language = tags.get("language", "unknown")
        codec = track.get("codec_name", "unknown")
        channels = track.get("channels", "unknown")
        layout = track.get("channel_layout") or f"{channels} channel(s), layout unknown"
        title = f" | {tags['title']}" if tags.get("title") else ""
        print(f"  {number}. {language} | {codec} | {layout}{title}")
