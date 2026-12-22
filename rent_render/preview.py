"""Render a short MKV around one insertion."""

from pathlib import Path
from tempfile import TemporaryDirectory

from rent_shared.ffmpeg import ffmpeg
from rent_shared.config import load_config, publish_file
from rent_shared.input_validation import validate_inputs
from rent_shared.media_probe import audio_streams, count_video_packets, probe_streams, video_streams

from .audio import CHANNELS, RATE, SAMPLES_PER_FRAME, resolve_audio
from .audio_transitions import fade
from .edits import Window
from .scene_media import destination
from .timeline import ANTI_CLICK, picture_graph, write_audio


def preview_window(edit):
    return Window(edit, edit.first_edit_frame - 120, edit.resume + max(216, edit.required_follow))


def write_preview_audio(audio, window, stream):
    # Both preview edges lie in the retained theatrical context, outside the edit.
    context = audio.theatrical(window.first_frame, window.stop_frame - window.first_frame)
    fade(context, CHANNELS, 0, ANTI_CLICK, fade_in=True)
    fade(context, CHANNELS, len(context) // CHANNELS - ANTI_CLICK, ANTI_CLICK, fade_in=False)
    write_audio(audio, window, stream, context=context)


def render_preview(config_path, output_path, plan):
    config_path = config_path.absolute()
    config = load_config(config_path)
    window = preview_window(plan(config))
    output = destination(output_path, ".mkv")
    sources = validate_inputs(config_path, config)
    audio_inputs = resolve_audio(config_path, config, sources)
    layout = audio_inputs.layout
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rent-scene-", dir=output.parent) as temp:
        inputs, graph = picture_graph(config_path, config, window, Path(temp))
        raw = Path(temp) / "audio.f64"
        staging = Path(temp) / "scene.mkv"
        with raw.open('wb') as stream:
            write_preview_audio(audio_inputs, window, stream)
        if raw.stat().st_size != window.output_frames * CHANNELS * SAMPLES_PER_FRAME * 8:
            raise ValueError("Scene audio length does not match the picture.")
        ffmpeg(*(arg for path in inputs for arg in ("-i", path)),
               "-f", "f64le", "-ar", RATE, "-ch_layout", layout, "-i", raw,
               "-filter_complex", graph, "-map", "[picture]", "-map", f"{len(inputs)}:a:0",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", 15, "-pix_fmt", "yuv420p",
               "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709",
               "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", 24, staging)
        streams = probe_streams(staging)
        video, = video_streams(streams)
        audio, = audio_streams(streams)
        if count_video_packets(staging, video["index"]) != window.output_frames:
            raise ValueError("Unexpected picture length in scene render. Check the configured ranges.")
        if audio.get("channel_layout") != layout:
            raise ValueError("Scene render changed the theatrical channel layout.")
        publish_file(staging, output)
    print(f"Rendered preview ({window.output_frames} frames, {layout}) to {output}")
