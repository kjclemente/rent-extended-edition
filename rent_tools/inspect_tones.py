"""Inspect unwanted high-frequency tones in the audio from the deleted scenes."""

import math

from .inspection_graph import add_graph_option, default_report, report_path, write_report
from rent_render import alternate_ending, my_cat_fell
from rent_render.audio import RATE
from rent_render.edits import frame_settings
from rent_shared.audio_source import resolve_deleted_audio
from rent_shared.config import CONFIG_PATH, deleted_audio_cutoff_hz, load_config
from rent_shared.frame_timing import frame_to_seconds


DEFAULT_REPORT = "Tone Report.html"


def register_command(commands):
    parser = commands.add_parser(
        "inspect-tones",
        help="Inspect unwanted high-frequency tones or suggest a cutoff.",
        description="Inspect unwanted high-frequency tones in the audio from the deleted scenes. "
                    "Save a tone report by default, or use --tone-hz for text suggestions.",
    )
    add_graph_option(parser, DEFAULT_REPORT)
    parser.add_argument("--band", type=int, nargs=2, metavar=("LOW", "HIGH"),
                        help="Override the automatic frequency range in Hz.")
    parser.add_argument("--cutoff-hz", type=int, help="Preview a cutoff without editing the config. Use 0 to bypass.")
    parser.add_argument("--tone-hz", type=float, action="append", default=[], metavar="HZ",
                        help="Suggest a cutoff for a visually selected tone. Text only unless --output or --cutoff-hz is given. Repeat for additional tones.")
    parser.set_defaults(handler=run_inspect_tones)


def scene_ranges(config):
    ranges = []
    edits = config.get("edits", {})
    if not isinstance(edits, dict):
        raise ValueError("[edits] must be a TOML table.")
    for key, label, prefix in [("my_cat_fell", "My Cat Fell", ""), ("halloween", "Halloween", ""),
                               ("goodbye_love", "Goodbye Love", ""),
                               ("she_still_loves_you", "She Still Loves You", ""),
                               ("alternate_ending", "Alternate Ending", "video_")]:
        if key not in edits:
            continue
        first, last = frame_settings(config, key, prefix + "start_frame", prefix + "end_frame")
        if last < first:
            raise ValueError(f"Set valid start and end frames in [edits.{key}].")
        start, end = frame_to_seconds(first), frame_to_seconds(last + 1)
        if key == "my_cat_fell":
            edit = my_cat_fell.plan(config)
            start = edit.deleted_audio_start_sample / RATE
            end += edit.return_samples / RATE
        elif key == "alternate_ending":
            start = alternate_ending.plan(config).deleted_audio_start_sample / RATE
        ranges.append((label, float(start), float(end)))
    return ranges


def run_inspect_tones(args):
    output = report_path(args.output, DEFAULT_REPORT)
    if output is None and (not args.tone_hz or args.cutoff_hz is not None):
        output = default_report(DEFAULT_REPORT)
    try:
        from . import tone_analysis
    except ModuleNotFoundError as error:
        if error.name != "numpy":
            raise
        raise ValueError("inspect-tones requires NumPy.") from error

    config = load_config(CONFIG_PATH)
    source = resolve_deleted_audio(CONFIG_PATH, config=config)
    band_limit = source.rate // 2 - 25
    if any(not math.isfinite(hz) or not 25 <= hz <= band_limit for hz in args.tone_hz):
        raise ValueError("Each --tone-hz frequency must be at least 25 Hz from zero and half the sample rate.")
    if args.band is not None:
        low, high = args.band
    elif output is None:
        low = max(25, math.floor(min(args.tone_hz)) - 1)
        high = min(band_limit, math.ceil(max(args.tone_hz)) + 1)
    else:
        high = min(16000, band_limit)
        low = max(25, high - 1000)
        if args.tone_hz:
            low = min(low, math.floor(min(args.tone_hz)))
            high = max(high, math.ceil(max(args.tone_hz)))
    if not 25 <= low < high <= band_limit:
        raise ValueError("Choose a frequency band at least 25 Hz from zero and half the sample rate.")
    if any(not low <= hz <= high for hz in args.tone_hz):
        raise ValueError("Each --tone-hz frequency must be inside --band.")
    if output is not None:
        filter_config = config if args.cutoff_hz is None else {"deleted_audio": {"cutoff_hz": args.cutoff_hz}}
        cutoff = deleted_audio_cutoff_hz(filter_config, source.rate)
    scenes = scene_ranges(config)

    print(f"Scanning {source.media_path.name} from {low:,} to {high:,} Hz...", flush=True)
    original = tone_analysis.measure_spectrum(source, low, high)
    if args.tone_hz:
        print(tone_analysis.suggest_cutoff(source, original, scenes, args.tone_hz))
    if output is None:
        return
    filtered = tone_analysis.measure_spectrum(source, low, high, cutoff) if cutoff else original
    if original.end != filtered.end or original.levels.shape != filtered.levels.shape:
        raise ValueError("The cutoff changed the audio length during the scan.")
    chart = tone_analysis.plot_data(original, filtered, low, high)
    frequencies = chart["frequencies"]
    options = tone_analysis.edge_cutoff_options(source, original, scenes, frequencies)
    selected = [min(range(len(frequencies)), key=lambda index: abs(frequencies[index] - hz)) for hz in args.tone_hz]
    chart.update(file=source.media_path.name, cutoff=cutoff, ranges=scenes, cutoffOptions=options, selectedBands=selected)
    write_report(output, "tone_report.html", chart)
    print(f"Wrote {output.absolute()}")
