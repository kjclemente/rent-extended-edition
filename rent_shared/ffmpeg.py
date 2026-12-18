"""FFmpeg calls with captured diagnostics and single-stream packet reports."""

from fractions import Fraction
import subprocess


def ffmpeg(*args, operation=None, stdout=subprocess.PIPE):
    """Return binary stdout, or direct it to an open file for large exports."""
    command = ["ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-xerror", *map(str, args)]
    try:
        result = subprocess.run(command, stdout=stdout, stderr=subprocess.PIPE, check=True)
    except FileNotFoundError as error:
        raise ValueError("FFmpeg was not found. Install FFmpeg and add it to PATH.") from error
    except subprocess.CalledProcessError as error:
        message = f"FFmpeg could not {operation}" if operation else "FFmpeg failed"
        detail = error.stderr.decode(errors="replace").strip() or f"exit status {error.returncode}"
        raise ValueError(f"{message}: {detail}") from error
    return result.stdout


def packet_times(data):
    """Yield exact presentation times from a single mapped framecrc stream."""
    time_base = None
    for line in data.decode().splitlines():
        if line.startswith("#tb 0:"):
            time_base = Fraction(line.partition(":")[2].strip())
        elif line.startswith("0,"):
            if time_base is None:
                raise ValueError("Missing FFmpeg packet time base.")
            yield int(line.split(",")[2]) * time_base
    if time_base is None:
        raise ValueError("Missing FFmpeg packet time base.")


def parse_frame_hashes(data):
    """Read the checksum column of FFmpeg framehash output."""
    return [line.rsplit(b",", 1)[-1].strip() for line in data.splitlines() if line and not line.startswith(b"#")]
