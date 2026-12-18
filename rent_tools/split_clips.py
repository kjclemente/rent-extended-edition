"""Prepare numbered video clips by copying the theatrical video stream."""

from itertools import accumulate
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from rent_shared.clips import (
    CLIP_MANIFEST,
    CLIP_PATTERN,
    clip_settings,
    read_clip_boundaries,
)
from rent_shared.config import CONFIG_PATH, THEATRICAL_MOVIE_KEY, inside_input_files, load_config, resolve_input_path
from rent_shared.ffmpeg import ffmpeg, packet_times, parse_frame_hashes
from rent_shared.media_probe import count_video_packets, file_signature, probe_project_video, source_signature


TARGET_CLIP_SECONDS = 180


def register_command(commands):
    parser = commands.add_parser("split-clips", help="Copy theatrical video into clips of about three minutes each.")
    parser.set_defaults(handler=run_split_clips)


def run_split_clips(args):
    config_path = CONFIG_PATH.absolute()
    config = load_config(config_path)
    _, output = clip_settings(config, config_path)
    if inside_input_files(output):
        raise ValueError("Choose a clip destination outside Input Files/.")
    media_path = resolve_input_path(config, config_path, THEATRICAL_MOVIE_KEY)
    if output.exists() or output.is_symlink():
        try:
            read_clip_boundaries(output, media_path)
        except (ValueError, OSError) as error:
            print(f"Warning: {error} Existing destination left unchanged: {output}", file=sys.stderr)
            return 1
        print(f"Skipping preparation. Theatrical clips already match: {output}")
        return
    source = source_signature(media_path)
    video = probe_project_video(media_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rent-clips-", dir=output.parent) as temporary:
        staging = Path(temporary) / "clips"
        staging.mkdir()
        print(f"Copying video from {media_path.name} into clips...", file=sys.stderr, flush=True)
        copy_clips(media_path, video, staging)

        clips = sorted(staging.glob("clip-*.mkv"))
        if not clips or any(path.name != CLIP_PATTERN % index for index, path in enumerate(clips)):
            raise ValueError("FFmpeg produced an unexpected set of clip files.")
        print(f"Indexing {len(clips):,} clips...", file=sys.stderr, flush=True)
        # Packet counts give candidate offsets without decoding. Verification
        # checks those offsets and counts against the decoded pictures.
        boundaries = list(accumulate((count_video_packets(path, 0) for path in clips), initial=0))
        print(f"Verifying {len(clips):,} clips...", file=sys.stderr, flush=True)
        source_hashes = hash_source_boundaries(media_path, video, boundaries)
        verify_clip_boundaries(clips, boundaries, source_hashes, video["pix_fmt"])
        # Recheck the source path, size, and modification time before publishing the clips.
        if source != source_signature(media_path):
            raise ValueError(f"The source changed while preparing clips: {media_path}.")

        frame_count = boundaries[-1]
        manifest = {"source": source, "clip_start_frames": boundaries[:-1], "frame_count": frame_count,
                    "files": [file_signature(clip) for clip in clips]}
        (staging / CLIP_MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        if output.exists() or output.is_symlink():
            return warn_destination_exists(output)
        try:
            staging.rename(output)
        except FileExistsError:
            return warn_destination_exists(output)
    print(f"Prepared {len(clips):,} clips ({frame_count:,} frames) in {output}")


def warn_destination_exists(output):
    print(f"Warning: Clip destination already exists: {output}. Left unchanged.", file=sys.stderr)
    return 1


def copy_clips(media_path, video, directory):
    stream_index = video["index"]
    arguments = [
        "-n", "-copyts", "-start_at_zero", "-i", str(media_path), "-map", f"0:{stream_index}",
        "-map_chapters", "-1", "-c:v", "copy",
    ]
    if video["codec_name"] == "h264":
        split_times = find_h264_split_times(media_path, stream_index)
        if not split_times:
            ffmpeg(*arguments, directory / (CLIP_PATTERN % 0), operation=f"copy {media_path}")
            return
        segment_options = ["-segment_times", ",".join(split_times), "-segment_time_delta", "1us"]
    else:
        segment_options = ["-segment_time", str(TARGET_CLIP_SECONDS)]
    ffmpeg(*arguments, "-f", "segment", *segment_options, "-reset_timestamps", "1",
           directory / CLIP_PATTERN, operation=f"split {media_path}")


def find_h264_split_times(media_path, stream_index):
    # Some H.264 keyframes still depend on earlier frames. Filter the compressed
    # stream down to IDR pictures, which can start independently decoded clips.
    packets = ffmpeg(
        "-copyts", "-start_at_zero", "-i", media_path, "-map", f"0:{stream_index}", "-c:v", "copy",
        "-bsf:v", "h264_mp4toannexb,filter_units=pass_types=5",
        "-avoid_negative_ts", "disabled", "-f", "framecrc", "-",
        operation=f"find independent H.264 frames in {media_path}",
    )
    times = list(packet_times(packets))
    split_times = []
    if times:
        next_split = times[0] + TARGET_CLIP_SECONDS
        for timestamp in times[1:]:
            if timestamp >= next_split:
                split_times.append(f"{round(timestamp * 1_000_000)}us")
                next_split = timestamp + TARGET_CLIP_SECONDS
    return split_times


def hash_source_boundaries(media_path, video, boundaries):
    frames = sorted({frame for start, end in zip(boundaries, boundaries[1:]) for frame in (start, end - 1)})
    # A hash at the exclusive end means the clips account for too few frames.
    selection = "+".join(f"eq(n,{frame})" for frame in [*frames, boundaries[-1]])
    hashes = read_frame_hashes([
        "-i", str(media_path), "-map", f"0:{video['index']}", "-vf", f"select='{selection}'",
        *framehash_output(video["pix_fmt"]),
    ], f"read boundary frames from {media_path}")
    if len(hashes) != len(frames):
        raise ValueError(f"The clips do not account for the decoded frame count in {media_path}.")
    return dict(zip(frames, hashes))


def verify_clip_boundaries(clips, boundaries, source_hashes, pixel_format):
    for path, start_frame, stop_frame in zip(clips, boundaries, boundaries[1:]):
        frame_count = stop_frame - start_frame
        # Select the first frame, the expected last frame, and one possible extra.
        # Too few or too many hashes means the clip has the wrong frame count.
        # A one-frame clip supplies a single boundary hash.
        filters = f"trim=end_frame={frame_count + 1},select='eq(n,0)+gte(n,{frame_count - 1})'"
        actual = read_frame_hashes([
            "-i", str(path), "-map", "0:0", "-vf", filters, *framehash_output(pixel_format),
        ], f"verify {path}")
        if len(actual) != min(frame_count, 2):
            raise ValueError(f"{path.name} does not contain the expected {frame_count} decoded frames.")

        if actual[0] != source_hashes[start_frame]:
            raise ValueError(f"{path.name} starts with a frame that differs from source frame {start_frame}.")
        if actual[-1] != source_hashes[stop_frame - 1]:
            raise ValueError(f"{path.name} ends with a frame that differs from source frame {stop_frame - 1}.")


def framehash_output(pixel_format):
    return [
        "-c:v", "rawvideo", "-pix_fmt", f"+{pixel_format}", "-fps_mode", "passthrough",
        "-f", "framehash", "-hash", "sha256", "-",
    ]


def read_frame_hashes(arguments, operation):
    return parse_frame_hashes(ffmpeg(*arguments, operation=operation))
