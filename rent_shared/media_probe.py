"""Inspect and classify media streams with FFprobe."""

from fractions import Fraction
import json
import subprocess

from .frame_timing import VIDEO_FRAME_RATE


def file_signature(path):
    info = path.stat()
    return [info.st_size, info.st_mtime_ns]


def source_signature(media_path):
    """Identify a source by its resolved path, size, and modification time."""
    path = media_path.resolve()
    info = path.stat()
    return {"path": str(path), "size": info.st_size, "mtime_ns": info.st_mtime_ns}


def probe_streams(media_path):
    result = run_ffprobe(media_path, "-show_streams", "-of", "json")
    try:
        return json.loads(result.stdout)["streams"]
    except (json.JSONDecodeError, KeyError) as error:
        raise ValueError(f"FFprobe returned an invalid stream list for {media_path}.") from error


def count_video_packets(media_path, stream_index):
    result = run_ffprobe(
        media_path, "-select_streams", str(stream_index), "-count_packets",
        "-show_entries", "stream=nb_read_packets", "-of", "default=nokey=1:noprint_wrappers=1",
    )
    if result.stderr.strip():
        raise ValueError(f"FFprobe reported an error while counting video packets in {media_path}: {result.stderr.strip()}")
    try:
        count = int(result.stdout)
    except ValueError as error:
        raise ValueError(f"FFprobe could not count video packets in {media_path}.") from error
    if count < 1:
        raise ValueError(f"No video packets in {media_path}.")
    return count


def run_ffprobe(media_path, *options):
    command = ["ffprobe", "-v", "error", *options, str(media_path)]
    try:
        result = subprocess.run(command, capture_output=True, check=True, encoding="utf-8")
    except FileNotFoundError as error:
        raise ValueError("FFprobe was not found. Install FFmpeg and add FFprobe to PATH.") from error
    except subprocess.CalledProcessError as error:
        detail = error.stderr.strip() or f"exit status {error.returncode}"
        raise ValueError(f"FFprobe could not inspect {media_path}: {detail}") from error

    return result


def audio_streams(streams):
    return [stream for stream in streams if stream.get("codec_type") == "audio"]


def video_streams(streams):
    return [
        stream
        for stream in streams
        if stream.get("codec_type") == "video"
        and not stream.get("disposition", {}).get("attached_pic")
    ]


def probe_project_video(media_path):
    """Find the single playable video stream and check its project frame rate."""
    videos = video_streams(probe_streams(media_path))
    if len(videos) != 1:
        raise ValueError(f"Expected one playable video stream in {media_path}, found {len(videos)}.")
    video = videos[0]
    try:
        frame_rate = Fraction(video.get("avg_frame_rate", ""))
    except (ValueError, ZeroDivisionError) as error:
        raise ValueError(f"Could not read the video frame rate in {media_path}.") from error
    if frame_rate != VIDEO_FRAME_RATE:
        raise ValueError(f"Expected video at {VIDEO_FRAME_RATE} fps in {media_path}, found {frame_rate} fps.")
    return video
