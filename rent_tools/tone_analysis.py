"""Measure persistent high-frequency peaks in the deleted-scenes stereo."""

import base64
from dataclasses import dataclass
import subprocess
from tempfile import TemporaryFile

import numpy as np

from rent_shared.ffmpeg import ffmpeg
from rent_shared.audio_filters import deleted_audio_lowpass_graph, deleted_audio_lowpass_ir


@dataclass(frozen=True)
class Spectrum:
    times: np.ndarray
    frequencies: np.ndarray
    levels: np.ndarray
    start: float
    end: float


def measure_spectrum(source, low_hz, high_hz, cutoff_hz=0):
    """Analyze two-second Hann windows with a one-second hop, keeping stereo peaks."""
    rate = source.rate
    size = 2 * rate
    frequencies = np.fft.rfftfreq(size, 1 / rate)
    band = (frequencies >= low_hz - 25) & (frequencies <= high_hz + 25)
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(source.media_path)]
    if cutoff_hz:
        graph = deleted_audio_lowpass_graph(f"0:{source.stream_index}", "filtered", rate, cutoff_hz)
        command.extend(["-filter_complex", graph, "-map", "[filtered]"])
    else:
        command.extend(["-map", f"0:{source.stream_index}"])
    command.extend(["-c:a", "pcm_f32le", "-f", "f32le", "pipe:1"])

    start = float(source.offset)
    times = []
    levels = []
    full_window = np.hanning(size)
    stride = 4 * source.channels
    with TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors) as process:
            chunk = process.stdout.read(size * stride)
            total_bytes = len(chunk)
            sample = 0
            while len(chunk) >= 4 * stride:
                pcm = np.frombuffer(chunk, dtype="<f4").reshape(-1, source.channels)
                window = full_window if len(pcm) == size else np.hanning(len(pcm))
                rms = np.abs(np.fft.rfft(pcm * window[:, None], n=size, axis=0)[band])
                rms = rms.max(axis=1) * np.sqrt(2) / window.sum()
                levels.append((20 * np.log10(np.maximum(rms, 1e-10))).astype(np.float32))
                times.append(start + (sample + len(pcm) / 2) / rate)
                tail = process.stdout.read(rate * stride)
                if not tail:
                    break
                total_bytes += len(tail)
                chunk = chunk[rate * stride:] + tail
                sample += rate
            if process.wait():
                errors.seek(0)
                detail = errors.read().decode("utf-8", "replace").strip()
                raise ValueError(f"FFmpeg could not scan {source.media_path.name}: {detail}")
    if not levels:
        raise ValueError("The deleted-scenes audio contains too few samples to scan.")
    return Spectrum(np.array(times), frequencies[band], np.stack(levels), start, start + total_bytes / stride / rate)


def retained_levels(original, ranges):
    retained = np.zeros(len(original.times), dtype=bool)
    for _, start, end in ranges:
        retained |= (original.times >= start + 1) & (original.times <= end - 1)
    return original.levels[retained]


def required_attenuation(peak, floor, min_prominence=10):
    prominence = peak - floor
    measured = (peak >= -105) & (prominence >= min_prominence)
    return float(prominence[measured].max()) + 3 if measured.any() else None


def cutoff_impulse(rate, cutoff):
    raw = ffmpeg("-f", "lavfi", "-i", deleted_audio_lowpass_ir(rate, cutoff),
                 "-c:a", "pcm_f64le", "-f", "f64le", "pipe:1", operation="generate the cutoff response")
    if not raw:
        raise ValueError("FFmpeg returned an empty cutoff response.")
    return np.frombuffer(raw, dtype="<f8")


def suggest_cutoff(source, original, ranges, targets):
    """Test the real FIR response against visually selected lines in retained audio."""
    levels = retained_levels(original, ranges)
    requirements = []
    for hz in targets:
        distance = abs(original.frequencies - hz)
        peak = levels[:, distance <= 3].max(axis=1)
        floor = np.median(levels[:, (distance >= 8) & (distance <= 20)], axis=1)
        attenuation = required_attenuation(peak, floor)
        if attenuation is None:
            return f"No cutoff suggested. The retained scan did not isolate a peak near {hz:g} Hz."
        requirements.append(attenuation)

    frequencies = np.asarray(targets)[:, None] + np.arange(-3, 3.5, 0.5)
    for cutoff in range(int(min(targets)) // 100 * 100, max(0, int(min(targets)) - 2000), -100):
        ir = cutoff_impulse(source.rate, cutoff)
        response = np.abs(np.exp(-2j * np.pi * frequencies[..., None] * np.arange(len(ir)) / source.rate) @ ir)
        attenuation = -20 * np.log10(np.maximum(response.max(axis=1), 1e-10))
        if np.all(attenuation >= requirements):
            chosen = ", ".join(f"{hz:g} Hz" for hz in targets)
            return (f"Suggested cutoff: {cutoff:,} Hz for {chosen}. Highest 100 Hz step tested that puts the selected lines "
                    "at least 3 dB below the surrounding unfiltered spectrum in the retained audio.")
    return "No tested cutoff met the target for every selected line. Check the selected frequencies on the graphs."


def edge_cutoff_options(source, original, ranges, edges):
    """Precompute the qualifying cutoffs for each selectable spectrogram row."""
    options = [None] * len(edges)
    levels = retained_levels(original, ranges)
    if not len(levels):
        return options

    # A click marks the low edge. Look for a peak just above it and test
    # attenuation across the whole neighborhood, including the selected edge.
    frequencies = original.frequencies
    extent = max(8, edges[1] - edges[0])
    measured_edges = []
    for index, edge in enumerate(edges):
        top = min(edge + extent, frequencies[-1])
        tone = np.flatnonzero((frequencies >= edge) & (frequencies <= top))
        tone = tone[(tone > 0) & (tone < len(frequencies) - 1)]
        surrounding = ((frequencies >= edge - 20) & (frequencies <= edge - 8)) | (
            (frequencies >= top + 8) & (frequencies <= top + 20)
        )
        values = levels[:, tone]
        peaks = (values > levels[:, tone - 1]) & (values >= levels[:, tone + 1])
        peak = np.where(peaks, values, -np.inf).max(axis=1)
        floor = np.median(levels[:, surrounding], axis=1)
        attenuation = required_attenuation(peak, floor, min_prominence=12)
        if attenuation is not None:
            options[index] = []
            measured_edges.append((index, int(edge * 2), int(top * 2) + 1, 10 ** (-attenuation / 20)))

    if measured_edges:
        lowest = max(0, int(edges[measured_edges[0][0]]) - 2000)
        highest = int(edges[measured_edges[-1][0]]) // 100 * 100
        for cutoff in range(highest, lowest, -100):
            response = np.abs(np.fft.rfft(cutoff_impulse(source.rate, cutoff), n=2 * source.rate))
            for index, start, stop, limit in measured_edges:
                if cutoff <= edges[index] and response[start:stop].max() <= limit:
                    options[index].append(cutoff)
    return options


def plot_data(original, filtered, low_hz, high_hz):
    bins = np.flatnonzero((original.frequencies >= low_hz) & (original.frequencies <= high_hz))
    stride = (len(bins) + 599) // 600
    starts = np.arange(0, len(bins), stride)

    def pack(spectrum):
        values = np.maximum.reduceat(spectrum.levels[:, bins], starts, axis=1)
        packed = np.rint(np.clip(values, -180, 0) + 180).astype(np.uint8)
        return base64.b64encode(packed.tobytes()).decode("ascii")

    return {
        "times": original.times.tolist(), "minTime": original.start, "maxTime": original.end,
        "frequencies": original.frequencies[bins[starts]].tolist(),
        "before": pack(original), "after": pack(filtered),
    }
