"""Frame-relative facial outline repairs for the anniversary Goodbye Love transfer."""

from dataclasses import dataclass

from rent_shared.config import source_frame_offset
from rent_shared.ffmpeg import ffmpeg
from rent_shared.frame_timing import VIDEO_FRAME_RATE, frame_to_seconds

from .video_transitions import COLOR_TAGS, FRAME_CLOCK


@dataclass(frozen=True)
class Shot:
    width = 480
    height = 272

    first: int
    last: int
    x: int
    y: int
    # (offset from Roger changing rooms, upper row, lower row) in source coordinates
    keys: tuple
    mimi: bool = False
    wide: bool = False


SHOTS = (
    # Mark beside the window, before Roger changes rooms.
    Shot(-339, -150, 600, 208, ((-339, 379, 413), (-150, 379, 413)), wide=True),
    # Follow the jaw so the filter fades out before reaching the collar.
    Shot(251, 360, 1140, 324, ((251, 450, 506), (312, 445, 513), (326, 437, 512),
                               (343, 428, 490), (360, 419, 478))),
    Shot(515, 711, 960, 320, ((515, 408, 476), (540, 410, 483), (560, 411, 479),
                              (602, 414, 480), (620, 414, 484), (665, 414, 498), (711, 414, 510))),
    Shot(956, 1194, 1060, 330, ((956, 436, 528), (1107, 431, 532), (1137, 429, 518),
                                (1157, 428, 514), (1194, 426, 511))),
    Shot(1324, 1486, 1000, 334, ((1324, 365, 504), (1334, 374, 496), (1349, 388, 503),
                                 (1392, 380, 507), (1399, 381, 501), (1429, 384, 516),
                                 (1442, 385, 513), (1461, 385, 513), (1486, 384, 495))),
    Shot(1549, 1591, 788, 348, ((1549, 388, 512), (1561, 397, 515), (1569, 403, 525),
                                (1581, 431, 547), (1591, 454, 558))),
    Shot(2280, 2367, 1040, 332, ((2280, 493, 555), (2290, 486, 552), (2300, 467, 532),
                                (2310, 467, 527), (2367, 466, 526)), mimi=True),
)


def reference_frame(config, start, end):
    video = config.get("deleted_video")
    if not isinstance(video, dict) or not isinstance(video.get("goodbye_love"), dict):
        raise ValueError("Expected a [deleted_video.goodbye_love] table.")
    options = video.get("goodbye_love")
    enabled = options.get("enable_facial_antialiasing")
    if type(enabled) is not bool:
        raise ValueError("enable_facial_antialiasing must be true or false.")
    if not enabled:
        return None
    ref = options.get("antialiasing_reference_frame")
    if type(ref) is not int or ref < 0:
        raise ValueError("Set antialiasing_reference_frame to a zero-based deleted source frame.")
    ref += source_frame_offset(config, "deleted")
    if any(ref + shot.first < start or ref + shot.last > end for shot in SHOTS):
        raise ValueError("Facial repairs fall outside Goodbye Love. Check antialiasing_reference_frame and scene bounds.")
    try:
        from . import facial_filter
    except ImportError as exc:
        raise ValueError("Facial anti-aliasing requires NumPy. Install numpy or disable enable_facial_antialiasing.") from exc
    return ref


def prepare_crops(edit, source, directory):
    """Write exact 4:2:0 crops in the render scratch directory, keeping chroma intact."""
    ref = edit.antialiasing_reference
    if ref is None:
        return []
    from .facial_filter import repair

    paths = []
    width, height = Shot.width, Shot.height
    size = width * height * 3 // 2
    rate = f"{VIDEO_FRAME_RATE.numerator}:{VIDEO_FRAME_RATE.denominator}"
    header = f"YUV4MPEG2 W{width} H{height} F{rate} Ip A1:1 C420mpeg2\n".encode("ascii")
    for shot in SHOTS:
        count = shot.last - shot.first + 1
        seek = float(frame_to_seconds(ref + shot.first)) - 0.005
        raw = ffmpeg("-ss", seek, "-i", source, "-map", "0:V:0", "-frames:v", count,
                     "-vf", f"crop={width}:{height}:{shot.x}:{shot.y}", "-pix_fmt", "yuv420p",
                     "-fps_mode", "passthrough", "-f", "rawvideo", "-")
        if len(raw) != size * count:
            raise ValueError(f"Missing facial repair frames at deleted frame {ref + shot.first}.")
        path = directory / f"face-{shot.first}.y4m"
        with path.open("xb") as stream:
            stream.write(header)
            for i in range(count):
                frame = bytearray(raw[i * size:(i + 1) * size])
                repair(frame, shot, shot.first + i)
                stream.write(b"FRAME\n")
                stream.write(frame)
        paths.append(path)
    return paths


def overlay_crops(edit, scene, graph, input_index):
    """Use the same integer clock for both sides of each overlay before transitions."""
    if edit.antialiasing_reference is None:
        return scene
    graph.append(f"{scene}{FRAME_CLOCK}[base]")
    scene = "[base]"
    for i, shot in enumerate(SHOTS):
        start = edit.antialiasing_reference + shot.first - edit.start_frame
        graph.append(f"[{input_index + i}:V:0]{COLOR_TAGS},{FRAME_CLOCK}+{start}[face{i}]")
        graph.append(f"{scene}[face{i}]overlay=x={shot.x}:y={shot.y}:eof_action=pass:repeatlast=0[fixed{i}]")
        scene = f"[fixed{i}]"
    return scene
