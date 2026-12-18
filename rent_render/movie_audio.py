"""Stream theatrical audio through the same edit windows used for previews."""

from array import array
from contextlib import contextmanager
import subprocess

from rent_shared.ffmpeg import ffmpeg
from rent_shared.media_probe import audio_streams, probe_streams

from .audio import CHANNELS, RATE, SAMPLES_PER_FRAME, surround_graph
from .timeline import write_audio


SAMPLE_BYTES = CHANNELS * 8
FRAME_BYTES = SAMPLES_PER_FRAME * SAMPLE_BYTES


@contextmanager
def audio_pipe(*args, decoding=False):
    """Keep FFmpeg diagnostics visible and stop both pipes on interruption."""
    options = {"stdout": subprocess.PIPE} if decoding else {"stdin": subprocess.PIPE}
    command = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *map(str, args)]
    with subprocess.Popen(command, **options) as process:
        pipe = process.stdout if decoding else process.stdin
        try:
            yield pipe
            pipe.close()
            if process.wait():
                raise ValueError("FFmpeg failed while processing movie audio.")
        finally:
            if process.poll() is None:
                process.kill()


class MovieSamples:
    """Sequential theatrical PCM and random access to the smaller deleted track."""

    def __init__(self, movie, deleted, deleted_offset):
        self.movie = movie
        self.deleted = deleted
        self.deleted_offset = deleted_offset
        self.position = 0

    def theatrical(self, first, count):
        if first != self.position:
            raise ValueError("Theatrical audio windows are out of sequence.")
        self.position += count
        return self.read(self.movie, count)

    def scene(self, first, count):
        start = first * SAMPLES_PER_FRAME - self.deleted_offset
        if start < 0:
            raise ValueError("Deleted scene precedes the start of its audio.")
        self.deleted.seek(start * SAMPLE_BYTES)
        return self.read(self.deleted, count)

    @staticmethod
    def read(stream, count):
        samples = array("d")
        try:
            # Limit transient copies when loading the extended Goodbye Love scene.
            while count:
                chunk = min(count, 128)
                samples.fromfile(stream, chunk * CHANNELS * SAMPLES_PER_FRAME)
                count -= chunk
        except EOFError as error:
            raise ValueError("Source audio ends inside an edit.") from error
        return samples

    def copy_until(self, stop, output, *, final=False):
        remaining = (stop - self.position) * FRAME_BYTES
        while remaining:
            data = self.movie.read(min(remaining, 4 * 1024 * 1024))
            if not data:
                if not final or remaining > 2 * FRAME_BYTES or remaining % SAMPLE_BYTES:
                    raise ValueError("Theatrical audio ends too early for the picture.")
                print(f"Padding the last {remaining // SAMPLE_BYTES} samples with silence.")
                output.write(bytes(remaining))
                break
            output.write(data)
            remaining -= len(data)
        self.position = stop


def render_audio(audio, windows, frames, directory):
    deleted = directory / "deleted.f64"
    output = directory / "movie.flac"
    graph = surround_graph(audio.deleted, audio.layout, audio.cutoff, audio.gain_db)
    ffmpeg("-i", audio.deleted.media_path, "-filter_complex", graph + "[out]",
           "-map", "[out]", "-f", "f64le", deleted)

    graph = surround_graph(audio.movie, audio.layout, None)
    shift = round(audio.movie.offset * RATE)
    if shift > 0:
        graph += f",adelay={shift}S:all=1"
    elif shift < 0:
        graph += f",atrim=start_sample={-shift}"
    graph += f",atrim=end_sample={frames * SAMPLES_PER_FRAME}[out]"
    with (
        deleted.open("rb") as scenes,
        audio_pipe("-i", audio.movie.media_path, "-filter_complex", graph, "-map", "[out]",
                   "-f", "f64le", "-", decoding=True) as source,
        audio_pipe("-stats", "-stats_period", "5", "-f", "f64le", "-ar", RATE, "-ch_layout", audio.layout, "-i", "-",
                   "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", 24, output) as sink,
    ):
        samples = MovieSamples(source, scenes, round(audio.deleted.offset * RATE))
        for window in windows:
            samples.copy_until(window.first_frame, sink)
            print(f"Applying audio edit at theatrical frame {window.edit.cut} ...", flush=True)
            write_audio(samples, window, sink)
        samples.copy_until(frames, sink, final=True)
    deleted.unlink()
    track, = audio_streams(probe_streams(output))
    expected = (frames + sum(w.edit.added_frames for w in windows)) * SAMPLES_PER_FRAME
    if (track.get("channel_layout") != audio.layout or track.get("time_base") != f"1/{RATE}"
            or track.get("duration_ts") != expected):
        raise ValueError("Prepared soundtrack layout or sample count does not match the movie plan.")
    return output
