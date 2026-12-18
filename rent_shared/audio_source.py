"""Read a source audio track by decoded sample index."""

from array import array
from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .config import (
    DELETED_SCENES_KEY, THEATRICAL_AUDIO_TRACK_KEY, THEATRICAL_MOVIE_KEY,
    inside_input_files, load_config, preparation_settings, resolve_input_path,
)
from .ffmpeg import ffmpeg
from .input_validation import select_deleted_scenes_audio, select_theatrical_audio
from .media_probe import audio_streams, file_signature, probe_streams, source_signature, video_streams


PCM_FILE = "Theatrical Audio.pcm"
MANIFEST = "manifest.json"
PCM_TYPES = {"f32le": ("f", 4), "f64le": ("d", 8)}


@dataclass(frozen=True)
class AudioSource:
    media_path: Path
    track_number: int
    stream_index: int
    channels: int
    rate: int
    offset: Fraction
    cache_directory: Path | None = None
    cache_format: str = "f64le"

    @property
    def stride(self):
        return PCM_TYPES[self.cache_format][1] * self.channels

    def validate_cache(self):
        """Validate the manifest against both the selected track and the raw PCM."""
        path = self.cache_directory / MANIFEST
        metadata = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(metadata, dict):
            raise ValueError(f"Invalid audio manifest: {path}")
        count = metadata.get("samples_per_channel")
        if type(count) is not int or count < 1:
            raise ValueError(f"Invalid sample count in {path}")
        pcm = self.cache_directory / PCM_FILE
        if not pcm.is_file() or pcm.stat().st_size != count * self.stride:
            raise ValueError(f"Missing or incomplete PCM data: {pcm}")
        if metadata != self._manifest(pcm, count):
            raise ValueError(f"Audio manifest does not match the source, track or PCM file: {path}")
        return count

    def read_cached_samples(self, first_sample: int, end_sample: int) -> array | None:
        """Read a half-open range, falling back to the source if unavailable."""
        _validate_sample_range(first_sample, end_sample)
        directory = self.cache_directory
        if directory is None:
            return None
        try:
            if not directory.exists() and not directory.is_symlink():
                return None
            sample_count = self.validate_cache()
            count = max(0, min(end_sample, sample_count) - first_sample)
            if not count:
                return _unpack_pcm(b"", self.cache_format)
            with (directory / PCM_FILE).open("rb") as cache:
                cache.seek(first_sample * self.stride)
                data = cache.read(count * self.stride)
                if len(data) != count * self.stride:
                    raise ValueError("short PCM read")
        except (OSError, ValueError) as error:
            print(f"Warning: Cannot use audio cache {directory}: {error}. Using original audio.",
                  file=sys.stderr)
            return None
        return _unpack_pcm(data, self.cache_format)

    def decode_samples(self, first_sample: int, end_sample: int) -> array:
        """Read a half-open range by counting from the start of the track."""
        _validate_sample_range(first_sample, end_sample)
        # A container seek can shift a sample-level window due to timestamp
        # rounding. Count the actual decoded samples instead.
        filters = ["-af", f"atrim=start_sample={first_sample}:end_sample={end_sample}"]
        data = self._decode("f64le", subprocess.PIPE, filters)
        return _unpack_pcm(data, "f64le")

    def prepare_cache(self) -> int:
        """Decode the track once and publish a reusable cache on success."""
        destination = self.cache_directory
        if destination is None:
            raise ValueError("This audio source has no cache directory.")
        if inside_input_files(destination) or destination.resolve() == self.media_path:
            raise ValueError(f"Choose an audio cache directory outside the read-only inputs: {destination}.")
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"Audio cache destination already exists: {destination}")
        source = source_signature(self.media_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".rent-audio-", dir=destination.parent) as temporary:
            staging = Path(temporary) / "cache"
            staging.mkdir()
            pcm = staging / PCM_FILE
            with pcm.open("xb") as output:
                self._decode(self.cache_format, output)
            count, remainder = divmod(pcm.stat().st_size, self.stride)
            if count < 1 or remainder:
                raise ValueError(f"FFmpeg produced incomplete PCM data for {self.media_path}.")
            manifest = self._manifest(pcm, count)
            if source != manifest["source"]:
                raise ValueError(f"The source changed while preparing audio: {self.media_path}.")
            (staging / MANIFEST).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
            if destination.exists() or destination.is_symlink():
                raise ValueError(f"Audio cache destination already exists: {destination}")
            staging.rename(destination)
        return count

    def _manifest(self, pcm, count):
        return {
            "source": source_signature(self.media_path),
            "cache_file": PCM_FILE,
            "file": file_signature(pcm),
            "samples_per_channel": count,
            "track": self.track_number,
            "stream": self.stream_index,
            "channels": self.channels,
            "sample_rate": self.rate,
            "audio_offset": str(self.offset),
            "format": self.cache_format,
        }

    def _decode(self, pcm_format, output, filters=()):
        return ffmpeg("-i", self.media_path, "-map", f"0:{self.stream_index}", *filters,
                      "-c:a", f"pcm_{pcm_format}", "-f", pcm_format, "pipe:1",
                      stdout=output, operation=f"decode audio from {self.media_path}")


def resolve_theatrical_audio(config_path, *, preparing=False):
    config_path = config_path.absolute()
    config = load_config(config_path)
    media_path = resolve_input_path(config, config_path, THEATRICAL_MOVIE_KEY).resolve()
    streams = probe_streams(media_path)
    track_number = config["inputs"].get(THEATRICAL_AUDIO_TRACK_KEY)
    track = select_theatrical_audio(audio_streams(streams), track_number)
    return audio_source(media_path, _video(media_path, streams), track, track_number,
                        audio_cache_directory(config_path, config, preparing=preparing))


def audio_cache_directory(config_path, config, *, preparing=False):
    enabled, directory = preparation_settings(config, config_path, "audio_cache", "Audio Cache")
    return directory if enabled or preparing else None


def resolve_deleted_audio(config_path, *, config=None):
    config_path = config_path.absolute()
    if config is None:
        config = load_config(config_path)
    media_path = resolve_input_path(config, config_path, DELETED_SCENES_KEY).resolve()
    streams = probe_streams(media_path)
    track = select_deleted_scenes_audio(audio_streams(streams))
    return audio_source(media_path, _video(media_path, streams), track, 1)


def _video(media_path, streams):
    videos = video_streams(streams)
    if len(videos) != 1:
        raise ValueError(f"Expected one playable video stream in {media_path}.")
    return videos[0]


def audio_source(media_path, video, track, track_number, cache_directory=None):
    """Build a source from the selected video and audio stream metadata."""
    try:
        rate = int(track["sample_rate"])
        offset = Fraction(track["start_time"]) - Fraction(video["start_time"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise ValueError(f"Could not read the audio sample rate or stream start times in {media_path}.") from error
    if rate < 1:
        raise ValueError(f"Invalid audio sample rate {rate} Hz in {media_path}.")

    return AudioSource(
        media_path, track_number, track["index"], track["channels"], rate, offset,
        cache_directory, _cache_format(track),
    )


def _cache_format(track):
    # A float32 can represent normalized signed PCM up to 24 bits exactly.
    # Retain float64 for higher-precision sources or unknown bit depths.
    sample_format = track.get("sample_fmt")
    bits = str(track.get("bits_per_raw_sample"))
    if sample_format in {"u8", "u8p", "s16", "s16p", "flt", "fltp"}:
        return "f32le"
    if sample_format in {"s32", "s32p"} and bits.isdecimal() and 1 <= int(bits) <= 24:
        return "f32le"
    return "f64le"


def _unpack_pcm(data, pcm_format):
    typecode, _ = PCM_TYPES[pcm_format]
    samples = array(typecode, data)
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def _validate_sample_range(first_sample, end_sample):
    if first_sample < 0 or end_sample <= first_sample:
        raise ValueError("Audio sample range must have a nonnegative start and a later end.")


