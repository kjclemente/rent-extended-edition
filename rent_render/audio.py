"""Filter and upmix deleted-scene audio and read samples for renders."""

from array import array
from dataclasses import dataclass
import math
import re
import subprocess

from rent_shared.audio_filters import deleted_audio_lowpass_graph
from rent_shared.audio_source import AudioSource, audio_cache_directory, audio_source
from rent_shared.config import deleted_audio_cutoff_hz
from rent_shared.ffmpeg import ffmpeg
from rent_shared.frame_timing import frame_to_seconds


RATE = 48000
CHANNELS = 6
SAMPLES_PER_FRAME = int(frame_to_seconds(1) * RATE)
UPMIX_GAIN_DB = 2.0
SAMPLE_PEAK_CEILING_DBFS = -0.1


def theatrical_layout(stream):
    layout = stream.get("channel_layout")
    if layout in ("5.1", "5.1(side)"):
        return layout
    print("Theatrical layout unspecified. Using FFmpeg's six-channel default (5.1).")
    return "5.1"


def upmix_stereo(layout):
    """Mix stereo into six channels before applying uniform gain.

    Center is 0.45(L+R). Both surrounds carry 0.174061(L-R) high-passed
    at 120 Hz. Subtract the center and rear downmix contributions from
    the fronts. The temporary 2.1 LFE slot carries the rear signal only
    inside this graph. The final LFE is silent.
    """
    left, right = ("SL", "SR") if layout == "5.1(side)" else ("BL", "BR")
    return (
        "asplit=2[front][diff];"
        "[diff]pan=mono|c0=0.174061*c0-0.174061*c1,"
        "highpass=f=120:p=2:t=q:w=0.70710678[rear];"
        "[front][rear]join=inputs=2:channel_layout=2.1:map=0.0-FL|0.1-FR|1.0-LFE,"
        f"pan={layout}|FL=0.681802*c0-0.318198*c1-0.707107*c2"
        "|FR=0.681802*c1-0.318198*c0-0.707107*c2"
        f"|FC=0.45*c0+0.45*c1|LFE=0*c0|{left}=c2|{right}=c2"
    )


def focus_dialogue(samples):
    """Move the shared stereo signal to the center without changing the stereo difference."""
    # upmix_stereo places 0.9 of the stereo average in FC and 0.363604
    # in each front. Leave the rear compensation in the fronts intact.
    peak = 0.0
    for i in range(0, len(samples), CHANNELS):
        center = samples[i + 2]
        common = center * (0.363604 / 0.9)
        samples[i] -= common
        samples[i + 1] -= common
        samples[i + 2] = center / 0.9
        peak = max(peak, abs(samples[i]), abs(samples[i + 1]), abs(samples[i + 2]))
    # The standard peak measurement precedes this scene-specific adjustment.
    ceiling = 10 ** (SAMPLE_PEAK_CEILING_DBFS / 20)
    if peak > ceiling:
        scale = ceiling / peak
        for i in range(len(samples)):
            samples[i] *= scale


@dataclass(frozen=True)
class AudioInputs:
    movie: AudioSource
    deleted: AudioSource
    layout: str
    cutoff: int
    gain_db: float

    def theatrical(self, first, count):
        return read_surround(self.movie, first, count, self.layout)

    def scene(self, first, count):
        return read_surround(self.deleted, first, count, self.layout, self.cutoff, self.gain_db)


def resolve_audio(config_path, config, inputs, *, use_cache=True):
    """Resolve the source tracks and measure the gain for the deleted-track upmix."""
    movie = audio_source(inputs.theatrical_movie.resolve(), inputs.theatrical_video, inputs.theatrical_audio,
                         inputs.theatrical_audio_track, audio_cache_directory(config_path, config) if use_cache else None)
    layout = theatrical_layout(inputs.theatrical_audio)
    deleted = audio_source(inputs.deleted_scenes.resolve(), inputs.deleted_video, inputs.deleted_audio, 1)
    cutoff = deleted_audio_cutoff_hz(config, deleted.rate)
    gain = measure_upmix_gain(deleted, layout, cutoff)
    return AudioInputs(movie, deleted, layout, cutoff, gain)


def surround_graph(source, layout, cutoff, gain_db=0.0):
    label = f"0:{source.stream_index}"
    graph = ""
    if cutoff is not None:
        graph = deleted_audio_lowpass_graph(label, "stereo", source.rate, cutoff)
        graph += f";[stereo]aformat=sample_fmts=dbl,{upmix_stereo(layout)}[surround];"
        label = "surround"
    graph += f"[{label}]aresample={RATE}"
    if cutoff is not None and gain_db:
        graph += f",volume={gain_db:.12f}dB:precision=double"
    return graph


def measure_upmix_gain(source, layout, cutoff):
    """Use one peak across all six channels of the complete deleted track."""
    graph = surround_graph(source, layout, cutoff)
    graph += ",aformat=sample_fmts=dbl,astats=measure_perchannel=none:measure_overall=Peak_level[out]"
    result = subprocess.run(
        ["ffmpeg", "-nostdin", "-nostats", "-hide_banner", "-xerror", "-i", str(source.media_path),
         "-filter_complex", graph, "-map", "[out]", "-c:a", "pcm_f64le", "-f", "null", "-"],
        capture_output=True, encoding="utf-8", errors="replace",
    )
    if result.returncode:
        raise ValueError(f"Could not measure upmix peak: {result.stderr.strip()}")
    match = re.search(r"Peak level dB:\s*(\S+)", result.stderr)
    if not match:
        raise ValueError("FFmpeg did not report the upmix peak.")
    peak = float(match[1])
    if math.isnan(peak) or peak == math.inf:
        raise ValueError("Invalid upmix peak.")
    gain = min(UPMIX_GAIN_DB, SAMPLE_PEAK_CEILING_DBFS - peak)
    print(f"Deleted audio peak before gain: {peak:.3f} dBFS. Applying {gain:+.3f} dB to the entire upmix.")
    return gain


def read_surround(source, first, count, layout, cutoff=None, gain_db=0.0):
    """Process before trimming to preserve the filter history of the source track."""
    start = first * SAMPLES_PER_FRAME - round(source.offset * RATE)
    length = count * SAMPLES_PER_FRAME
    if start < 0:
        raise ValueError(f"Frame {first} precedes the audio in {source.media_path.name}.")
    samples = None
    if cutoff is None and source.rate == RATE:
        samples = source.read_cached_samples(start, start + length)
        # Match the decoder's float64 output before any in-place fades or mixing.
        if samples is not None and samples.typecode == "f":
            samples = array("d", samples)
    if samples is None:
        graph = surround_graph(source, layout, cutoff, gain_db)
        graph += f",atrim=start_sample={start}:end_sample={start + length}[out]"
        raw = ffmpeg("-i", source.media_path, "-filter_complex", graph, "-map", "[out]", "-f", "f64le", "-")
        samples = array("d", raw)
    if len(samples) != length * CHANNELS:
        raise ValueError(f"Not enough audio in {source.media_path.name} for frames {first}–{first + count - 1}.")
    return samples
