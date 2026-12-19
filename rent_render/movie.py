"""Plan, render and verify the complete extended edition."""

from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory

from rent_shared.config import load_config, publish_file
from rent_shared.frame_timing import VIDEO_FRAME_RATE, frame_to_timestamp
from rent_shared.input_validation import validate_inputs
from rent_shared.media_probe import audio_streams, count_video_packets, probe_streams, run_ffprobe, video_streams

from . import alternate_ending, goodbye_love, halloween, my_cat_fell, she_still_loves_you
from .audio import RATE, SAMPLES_PER_FRAME, resolve_audio
from .edits import Window
from .letterbox import letterbox_filter
from .movie_audio import render_audio
from .scene_media import destination
from .smart_video import render_picture, smart_plan, source_frame_count


SCENES = {
    "my-cat-fell": my_cat_fell.plan,
    "halloween": halloween.plan,
    "goodbye-love": goodbye_love.plan,
    "she-still-loves-you": she_still_loves_you.plan,
    "alternate-ending": alternate_ending.plan,
}


def movie_scenes(config):
    """Keep explicit previews available even when a scene is omitted from the movie."""
    scenes = SCENES.copy()
    if not my_cat_fell.enabled(config):
        del scenes["my-cat-fell"]
    return scenes


def movie_windows(config, frames, deleted_frames):
    """Keep only the context required for each transition, leaving gaps untouched."""
    windows = []
    for name, plan in movie_scenes(config).items():
        edit = plan(config)
        first = min(edit.cut - 1, edit.first_edit_frame)
        window = Window(edit, first, edit.resume + edit.required_follow)
        if window.stop_frame > frames or edit.end_frame >= deleted_frames:
            raise ValueError(f"{name} extends beyond the source video.")
        if windows and first < windows[-1].stop_frame:
            raise ValueError(f"{name} overlaps the previous theatrical edit or is out of order.")
        if windows and edit.start_frame <= windows[-1].edit.end_frame:
            raise ValueError(f"{name} overlaps the previous deleted scene or is out of order.")
        windows.append(window)
    return windows


def compatibility_track_enabled(config):
    settings = config.get("movie", {})
    if not isinstance(settings, dict):
        raise ValueError("[movie] must be a TOML table.")
    enabled = settings.get("include_compatibility_track", True)
    if type(enabled) is not bool:
        raise ValueError("movie.include_compatibility_track must be true or false.")
    return enabled


def verify_movie(path, frames, layout, compatibility=True):
    streams = probe_streams(path)
    video, = video_streams(streams)
    tracks = audio_streams(streams)
    if len(tracks) != (2 if compatibility else 1):
        raise ValueError("Unexpected number of movie audio tracks.")
    audio = tracks[0]
    if video.get("codec_name") != "h264" or Fraction(video["avg_frame_rate"]) != VIDEO_FRAME_RATE:
        raise ValueError("Unexpected final video codec or frame rate.")
    if count_video_packets(path, video["index"]) != frames:
        raise ValueError("Final video frame count differs from the edit plan.")
    # Matroska PCM can omit the channel layout even when all six channels are present.
    if (audio.get("codec_name") != "pcm_s24le" or audio.get("bits_per_sample") != 24
            or int(audio["sample_rate"]) != RATE or audio.get("channels") != 6
            or audio.get("channel_layout") not in (None, "unknown", layout)):
        raise ValueError("Unexpected final audio format or channel layout.")
    if audio["disposition"]["default"] != 1:
        raise ValueError("LPCM must be the default movie audio track.")
    if compatibility:
        ac3 = tracks[1]
        if (ac3.get("codec_name") != "ac3" or ac3.get("bit_rate") != "640000"
                or ac3.get("channel_layout") not in ("5.1", "5.1(side)")
                or int(ac3["sample_rate"]) != RATE or ac3["disposition"]["default"]):
            raise ValueError("Expected a non-default 640 kbps AC-3 5.1 compatibility track.")
    if any(Fraction(stream["start_time"]) != 0 for stream in [video, *tracks]):
        raise ValueError("Final audio and video must start at zero.")
    # Count both decoded soundtracks in one pass, including codec delay and end trimming.
    result = run_ffprobe(path, "-select_streams", "a", "-show_entries",
                         "frame=stream_index,nb_samples", "-of", "csv=p=0")
    totals = {track["index"]: 0 for track in tracks}
    for line in result.stdout.splitlines():
        index, samples = line.split(",")[:2]
        totals[int(index)] += int(samples)
    if result.stderr.strip() or any(n != frames * SAMPLES_PER_FRAME for n in totals.values()):
        raise ValueError("Final decoded audio length differs from the edit plan.")


def source_frames(path, video, *, theatrical=False):
    for key, expected in (("color_space", "bt709"), ("color_transfer", "bt709"),
                          ("color_primaries", "bt709"), ("color_range", "tv")):
        if video.get(key) not in (None, "unknown", expected):
            raise ValueError(f"Expected {key}={expected} for the BT.709 movie, got {video[key]} in {path}.")
    if theatrical and (video.get("codec_name") != "h264" or video.get("pix_fmt") != "yuv420p"):
        raise ValueError("Smart rendering requires an 8-bit H.264 yuv420p theatrical source.")
    # Both inputs are sought by presentation time when encoding the edits.
    return source_frame_count(path)


def render_movie(config_path, output_path):
    output = destination(output_path, ".mkv")
    config_path = config_path.absolute()
    config = load_config(config_path)
    compatibility = compatibility_track_enabled(config)
    letterbox = letterbox_filter(config)
    inputs = validate_inputs(config_path, config)
    print(f"Counting frames in {inputs.theatrical_movie} and {inputs.deleted_scenes} ...", flush=True)
    frames = source_frames(inputs.theatrical_movie, inputs.theatrical_video, theatrical=True)
    deleted_frames = source_frames(inputs.deleted_scenes, inputs.deleted_video)
    windows = movie_windows(config, frames, deleted_frames)
    spans = smart_plan(inputs.theatrical_movie, windows, frames)
    added = 0
    for name, window in zip(movie_scenes(config), windows):
        edit = window.edit
        print(f"{name}: theatrical cut {edit.cut}, resume {edit.resume}, deleted {edit.start_frame}-"
              f"{edit.end_frame}, output cut {edit.cut + added}, change {edit.added_frames:+d} frames")
        added += edit.added_frames
    total = frames + added
    print(f"Extended movie: {total:,} frames ({frame_to_timestamp(total)}), "
          f"{total * SAMPLES_PER_FRAME:,} samples/channel", flush=True)
    copied = sum(span.frames for span in spans if span.edit is None)
    print(f"Smart render: copy {copied:,} frames, encode {total - copied:,} frames.")
    for span in spans:
        if span.start == span.stop:
            print(f"  Insert {span.frames:,} encoded frames before theatrical frame {span.start}.")
        elif span.edit:
            print(f"  Replace theatrical [{span.start}, {span.stop}) with {span.frames:,} encoded frames.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rent-movie-", dir=output.parent) as temp:
        directory = Path(temp)
        staging = directory / "movie.mkv"
        print("Movie audio: LPCM 5.1 (default)" + (" + AC-3 5.1 (640 kbps)" if compatibility else ""), flush=True)
        print("Preparing 5.1 soundtrack ...", flush=True)
        audio = resolve_audio(config_path, config, inputs, use_cache=False)
        soundtrack = render_audio(audio, windows, frames, directory)
        render_picture(inputs, spans, soundtrack, staging, letterbox, compatibility)
        print("Checking video frames and decoded audio ...", flush=True)
        verify_movie(staging, total, audio.layout, compatibility)
        publish_file(staging, output)
    print(f"Rendered extended movie to {output}")
