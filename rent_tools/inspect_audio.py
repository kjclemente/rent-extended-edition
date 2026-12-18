"""Measure short-window RMS and peak levels in a source soundtrack."""

from fractions import Fraction
from math import log10
import sys

from .inspection_graph import add_graph_option, report_path, write_graph
from rent_shared.config import CONFIG_PATH
from rent_shared.audio_source import resolve_deleted_audio, resolve_theatrical_audio
from rent_shared.frame_timing import format_timestamp, parse_timestamp_seconds


DEFAULT_REPORT = "Audio Report.html"


def register_command(commands):
    parser = commands.add_parser(
        "inspect-audio",
        help="Measure audio RMS and peak levels.",
        epilog=(
            "Each timestamp marks the start of a measurement window. "
            "Max RMS (dBFS) is the loudest channel's RMS level over the window. "
            "Peak (dBFS) is the highest absolute sample level across all channels in the window."
        ),
    )
    parser.add_argument("start", help="Source-relative timestamp (HH:MM:SS with optional fractional seconds).")
    parser.add_argument(
        "--source", choices=("theatrical", "deleted"), default="theatrical",
        help="Use the selected theatrical track or embedded deleted-scenes stereo (default: theatrical).",
    )
    parser.add_argument("--duration-ms", type=int, default=1000, help="Analysis duration (default: 1000 ms).")
    parser.add_argument(
        "--interval-ms", type=int, choices=(1, 10), default=10,
        help="Window size (default: 10 ms). The 1 ms view also shows the starting audio sample index.",
    )
    add_graph_option(parser, DEFAULT_REPORT)
    parser.set_defaults(handler=run_inspect_audio)


def run_inspect_audio(args):
    start = parse_timestamp_seconds(args.start)
    if args.duration_ms < 1:
        raise ValueError("--duration-ms must be at least 1.")

    source = resolve_deleted_audio(CONFIG_PATH) if args.source == "deleted" else resolve_theatrical_audio(CONFIG_PATH)
    if source.rate < 1000:
        raise ValueError(f"Audio sample rate {source.rate} Hz is too low for millisecond windows.")

    first_sample = round((start - source.offset) * source.rate)
    if first_sample < 0:
        raise ValueError(f"Requested start precedes the audio, which starts at {format_timestamp(source.offset, 6)}.")
    samples_per_ms = Fraction(source.rate, 1000)
    end_sample = first_sample + round(args.duration_ms * samples_per_ms)

    samples = source.read_cached_samples(first_sample, end_sample)
    if samples is None:
        cache_notice = "No matching audio cache. " if source.cache_directory is not None else ""
        print(f"{cache_notice}Scanning {source.media_path.name} from the first audio sample...", file=sys.stderr, flush=True)
        samples = source.decode_samples(first_sample, end_sample)
    else:
        print(f"Reading {source.cache_directory}...", file=sys.stderr, flush=True)
    if not samples:
        raise ValueError(f"No audio samples found at {args.start} in {source.media_path}.")

    description = f"{source.media_path.name} | audio track {source.track_number} | {source.rate} Hz | {args.interval_ms} ms windows"
    print(description)
    rows = [] if args.output else None
    print_levels(samples, source.channels, first_sample, source.offset, source.rate, args.interval_ms, rows)
    if rows:
        write_graph(report_path(args.output, DEFAULT_REPORT), description, rows)
    count = len(samples) // source.channels
    if count < end_sample - first_sample:
        print(f"End of audio after {count} of {end_sample - first_sample} requested samples.", file=sys.stderr)


def print_levels(samples, channels, first_sample, audio_offset, rate, interval_ms, rows=None):
    show_index = interval_ms == 1
    index_header = f"  {'Audio sample':>12}" if show_index else ""
    print(f"{'Timestamp':>15}{index_header}  {'Max RMS (dBFS)':>14}  {'Peak (dBFS)':>11}")

    sample_count = len(samples) // channels
    window_size = Fraction(interval_ms * rate, 1000)
    window_number = 1
    left = 0
    while left < sample_count:
        right = min(round(window_number * window_size), sample_count)
        window = samples[left * channels : right * channels]
        max_power = max(
            sum(sample * sample for sample in window[channel::channels]) / (right - left)
            for channel in range(channels)
        )
        peak = max(map(abs, window))
        rms_db = 10 * log10(max_power) if max_power else float("-inf")
        peak_db = 20 * log10(peak) if peak else float("-inf")
        index = first_sample + left
        timestamp = audio_offset + Fraction(index, rate)
        index_column = f"  {index:12d}" if show_index else ""
        print(f"{format_timestamp(timestamp, 6):>15}{index_column}  {rms_db:14.2f}  {peak_db:11.2f}")
        if rows is not None:
            rows.append((format_timestamp(timestamp, 6), index, rms_db if max_power else None,
                         peak_db if peak else None))
        left = right
        window_number += 1
