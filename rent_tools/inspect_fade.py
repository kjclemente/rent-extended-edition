"""Measure average darkness in consecutive source frames."""

import argparse
import re
import sys

from .inspection_graph import add_graph_option, report_path, write_graph
from rent_shared.ffmpeg import ffmpeg
from rent_shared.config import CONFIG_PATH, DELETED_SCENES_KEY, THEATRICAL_MOVIE_KEY, load_config
from rent_shared.frame_source import resolve_frame_source
from rent_shared.frame_timing import frame_to_timestamp, parse_frame_reference
from rent_shared.media_probe import probe_project_video


DEFAULT_COUNT = 24
BLACK_LUMA = 16
WHITE_LUMA = 235
SOURCE_KEYS = {
    "theatrical": THEATRICAL_MOVIE_KEY,
    "deleted": DELETED_SCENES_KEY,
}


DEFAULT_REPORT = "Fade Report.html"


def register_command(commands):
    parser = commands.add_parser("inspect-fade", help="Measure overall darkness in consecutive frames.")
    parser.add_argument(
        "start", type=parse_start, metavar="START",
        help="Zero-based source frame or elapsed timestamp (HH:MM:SS[.sss]).",
    )
    parser.add_argument(
        "--count", type=int, default=DEFAULT_COUNT,
        help=f"Number of consecutive frames (default: {DEFAULT_COUNT}).",
    )
    parser.add_argument(
        "--source", choices=SOURCE_KEYS, default="theatrical",
        help="Select a configured video source (default: theatrical).",
    )
    add_graph_option(parser, DEFAULT_REPORT)
    parser.set_defaults(handler=run_inspect_fade)


def parse_start(value):
    try:
        return parse_frame_reference(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def run_inspect_fade(args):
    if args.count < 1:
        raise ValueError("--count must be at least 1.")

    config_path = CONFIG_PATH.absolute()
    config = load_config(config_path)
    source = resolve_frame_source(config, config_path, SOURCE_KEYS[args.source])
    if not source.uses_clips:
        print(f"Scanning {source.media_path.name} from frame zero...", file=sys.stderr, flush=True)

    measurements = []
    for path, local_start, local_count in source.iter_ranges(args.start, args.count):
        values = measure_darkness(path, local_start, local_count)
        if path != source.media_path and len(values) != local_count:
            raise ValueError(f"Clip ended early: {path}. Prepare a new set with split-clips.")
        measurements.extend(values)

    print(source.media_path.name)
    print(f"{'Frame':>8}  {'Timestamp':>12}  {'Darkness (%)':>12}")
    for frame, darkness in enumerate(measurements, start=args.start):
        print(f"{frame:8d}  {frame_to_timestamp(frame):>12}  {darkness:12.3f}")
    if measurements and args.output:
        rows = [(frame_to_timestamp(i), i, value) for i, value in enumerate(measurements, args.start)]
        write_graph(report_path(args.output, DEFAULT_REPORT), source.media_path.name, rows)
    if len(measurements) < args.count:
        print(f"End of video after {len(measurements)} of {args.count} requested frames.", file=sys.stderr)


def measure_darkness(media_path, start_frame, count):
    video = probe_project_video(media_path)

    # FFmpeg counts decoded frames from zero. start_frame is inclusive and end_frame is exclusive.
    end_frame = start_frame + count
    filters = (
        f"trim=start_frame={start_frame}:end_frame={end_frame},"
        "scale=out_range=tv,format=yuv420p,signalstats,"
        "metadata=mode=print:key=lavfi.signalstats.YAVG:file=-"
    )
    raw = ffmpeg("-i", media_path, "-map", f"0:{video['index']}", "-vf", filters,
                 "-fps_mode", "passthrough", "-f", "null", "-", operation=f"measure {media_path}")
    average_lumas = re.findall(r"^lavfi\.signalstats\.YAVG=(.+)$", raw.decode(), re.MULTILINE)
    if not average_lumas:
        raise ValueError(f"No video frames found at or after source frame {start_frame} in {media_path}.")

    percentages = []
    for average_luma in average_lumas:
        darkness = 100 * (WHITE_LUMA - float(average_luma)) / (WHITE_LUMA - BLACK_LUMA)
        percentages.append(max(0.0, min(100.0, darkness)))
    return percentages
