"""Copy intact H.264 GOPs and encode only the edit spans between IDR frames."""

from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
import subprocess

from rent_shared.ffmpeg import ffmpeg, packet_times, parse_frame_hashes
from rent_shared.frame_timing import frame_to_seconds, seconds_to_frame
from rent_shared.media_probe import run_ffprobe

from .edits import Insertion
from .facial_antialiasing import overlay_crops, prepare_crops
from .timeline import picture_parts
from .video_transitions import FRAME_CLOCK, PICTURE_FORMAT


@dataclass(frozen=True)
class Span:
    """Theatrical range [start, stop), optionally replaced by an edited picture."""
    start: int
    stop: int
    edit: Insertion | None = None
    seek_frame: int = 0

    @property
    def frames(self):
        return self.stop - self.start + (self.edit.added_frames if self.edit else 0)


def seconds(frame):
    return f"{float(frame_to_seconds(frame)):.9f}"


def packet_frames(path, start, *, idr_only):
    """Inspect either nearby IDRs or the first packet a stream copy would read."""
    options = ["-bsf:v", "filter_units=pass_types=5"] if idr_only else ["-frames:v", "1"]
    raw = ffmpeg("-copyts", "-ss", seconds(start), "-t", "21", "-i", path,
                 "-map", "0:V:0", "-c:v", "copy", *options, "-f", "framecrc", "-")
    for pts in packet_times(raw):
        yield seconds_to_frame(pts)


def idr_frames(path, target):
    # Container key flags also mark open GOPs. Require an actual type-5 slice.
    return packet_frames(path, max(0, target - 240), idr_only=True)


def copy_range(path, start, stop):
    if not start:
        return Span(start, stop)
    # Input seeking can seek back several frames for decoder preroll. Probe
    # the actual starting packet before committing to a long stream copy.
    for advance in (4, 0, 1, 2, 3, 5, 6, 8):
        if advance >= stop - start:
            continue
        first = next(packet_frames(path, start + advance, idr_only=False), None)
        if first == start:
            return Span(start, stop, seek_frame=start + advance)
    raise ValueError(f"Cannot seek exactly to theatrical IDR frame {start} for stream copying.")


def smart_plan(path, windows, frames):
    spans = []
    cursor = 0
    for window in windows:
        edit = window.edit
        resume = edit.resume + edit.return_video_frames
        left = max((n for n in idr_frames(path, edit.cut) if n <= edit.cut), default=None)
        right = min((n for n in idr_frames(path, resume) if n >= resume), default=None)
        if left is None or right is None or left < cursor or right >= frames:
            raise ValueError(f"No safe H.264 boundaries for the edit at theatrical frame {edit.cut}.")
        if left > cursor:
            spans.append(copy_range(path, cursor, left))
        spans.append(Span(left, right, edit))
        cursor = right
    spans.append(copy_range(path, cursor, frames))
    return spans


def seek(frame):
    # Seek just before the intended presentation timestamp to absorb MKV rounding.
    return seconds(max(0, frame - Fraction(1, 4)))


def patch_graph(span, letterbox):
    """Context for the shared filters is trimmed away before encoding."""
    edit = span.edit
    lead = max(1, edit.cut - span.start)
    follow = max(1, span.stop - edit.resume)
    graph = []
    for index, (label, count) in enumerate((("before", lead + edit.overlap),
                                             ("scene", edit.scene_frames), ("after", follow))):
        graph.append(f"[{index}:V:0]trim=end_frame={count},{PICTURE_FORMAT},{FRAME_CLOCK}[{label}]")
    scene = overlay_crops(edit, "[scene]", graph, 3)
    parts = picture_parts(edit, lead, "[before]", scene, "[after]", graph, letterbox)
    skip = lead - (edit.cut - span.start)
    graph.append(f"{''.join(parts)}concat=n={len(parts)}:v=1:a=0,"
                 f"trim=start_frame={skip}:end_frame={skip + span.frames},{FRAME_CLOCK}[picture]")
    return ";".join(graph)


def patch_inputs(inputs, span, directory):
    edit = span.edit
    args = []
    for path, frame in ((inputs.theatrical_movie, min(span.start, edit.cut - 1)),
                        (inputs.deleted_scenes, edit.start_frame), (inputs.theatrical_movie, edit.resume)):
        args.extend(["-threads", "4", "-ss", seek(frame), "-i", str(path)])
    for path in prepare_crops(edit, inputs.deleted_scenes, directory):
        args.extend(["-i", str(path)])
    return args


def encode_patch(inputs, span, output, letterbox):
    args = patch_inputs(inputs, span, output.parent)
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror", "-stats", *args,
        "-filter_complex", patch_graph(span, letterbox), "-map", "[picture]", "-map_metadata", "-1", "-map_chapters", "-1",
        "-c:v", "libx264", "-preset", "slow", "-crf", "10", "-tune", "grain", "-pix_fmt", "yuv420p", "-fps_mode", "passthrough",
        "-x264-params", "bframes=2:b-pyramid=none:ref=2:repeat-headers=1", "-level:v", "4.1",
        "-colorspace", "bt709", "-color_trc", "bt709", "-color_primaries", "bt709", str(output),
    ]
    if subprocess.run(command).returncode:
        raise ValueError(f"Failed to encode edit at theatrical frame {edit.cut}.")


def copy_span(path, span, output):
    args = ["-ss", seconds(span.seek_frame)] if span.start else []
    ffmpeg("-copyts", *args, "-i", path, "-map", "0:V:0", "-map_metadata", "-1", "-map_chapters", "-1",
           "-frames:v", span.frames, "-c:v", "copy", "-output_ts_offset", seconds(-span.start),
           "-avoid_negative_ts", "disabled", output)


def frame_hashes(path, first, count):
    data = ffmpeg("-ss", seek(first), "-i", path, "-map", "0:V:0", "-frames:v", count,
                  "-fps_mode", "passthrough", "-f", "framehash", "-hash", "sha256", "-")
    hashes = parse_frame_hashes(data)
    if len(hashes) != count:
        raise ValueError(f"Missing decoded frames at {first} in {path.name}.")
    return hashes


def verify_joins(path, source, pieces):
    """Compare both sides of each join with one continuous decode of the output."""
    offset = 0
    for (left, left_file), (right, right_file) in pairwise(pieces):
        offset += left.frames
        before, after = min(12, left.frames), min(12, right.frames)
        tail = (frame_hashes(left_file, left.frames - before, before) if left.edit
                else frame_hashes(source, left.stop - before, before))
        head = (frame_hashes(right_file, 0, after) if right.edit
                else frame_hashes(source, right.start, after))
        if frame_hashes(path, offset - before, before + after) != tail + head:
            raise ValueError(f"Decoded frames changed across the join at output frame {offset}.")


def source_frame_count(path):
    """Time-based source seeks require a continuous frame clock starting at zero."""
    result = run_ffprobe(path, "-select_streams", "V:0", "-show_entries", "packet=pts_time",
                         "-of", "csv=p=0")
    try:
        stamps = sorted(float(line.split(",")[0]) for line in result.stdout.splitlines() if line.strip())
    except ValueError as error:
        raise ValueError(f"Missing presentation timestamps in {path.name}.") from error
    if result.stderr.strip() or not stamps:
        raise ValueError(f"Unexpected video packet count or read error in {path.name}.")
    duration = float(frame_to_seconds(1))
    for frame, pts in enumerate(stamps):
        if abs(pts - frame * duration) > 0.002:
            raise ValueError(f"Video timestamp mismatch at frame {frame} in {path.name}.")
    return len(stamps)


def mux_movie(manifest, soundtrack, staging, compatibility):
    # Both tracks use the same lossless mix.
    audio = ["-map", "1:a:0", "-c:a:0", "pcm_s24le", "-disposition:a:0", "default",
             "-metadata:s:a:0", "title=LPCM 5.1 (24-bit)"]
    if compatibility:
        audio.extend(["-map", "1:a:0", "-c:a:1", "ac3", "-b:a:1", "640k",
                      "-disposition:a:1", "0", "-metadata:s:a:1", "title=AC-3 5.1 (Compatibility)"])
    ffmpeg("-f", "concat", "-auto_convert", "1", "-i", manifest, "-i", soundtrack,
           "-map", "0:v:0", "-c:v", "copy", *audio, "-map_metadata", "-1", "-map_chapters", "-1",
           "-metadata", "title=Rent (2005) - Extended Edition", staging)


def render_picture(inputs, spans, soundtrack, staging, letterbox, compatibility):
    manifest = staging.parent / "video.ffconcat"
    pieces = []
    for index, span in enumerate(spans):
        piece = staging.parent / f"part{index}.mkv"
        action = "Encoding" if span.edit else "Copying"
        print(f"{action} {span.frames:,} frames (part {index + 1}/{len(spans)}) ...", flush=True)
        if span.edit:
            encode_patch(inputs, span, piece, letterbox)
        else:
            copy_span(inputs.theatrical_movie, span, piece)
        pieces.append((span, piece))

    # Explicit durations prevent accumulated rounding at the MKV millisecond time base.
    manifest.write_text("ffconcat version 1.0\n" + "".join(
        f"file {piece.name}\nduration {seconds(span.frames)}\n" for span, piece in pieces
    ), encoding="ascii")
    print("Joining video and soundtrack ...", flush=True)
    mux_movie(manifest, soundtrack, staging, compatibility)
    print("Verifying decoded frames across video joins ...", flush=True)
    verify_joins(staging, inputs.theatrical_movie, pieces)
