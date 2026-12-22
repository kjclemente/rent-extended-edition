"""Render a theatrical comparison or the two uninterrupted endings from the source files."""

from pathlib import Path
from tempfile import TemporaryDirectory

from rent_shared.config import THEATRICAL_MOVIE_KEY, load_config, publish_file
from rent_shared.frame_source import resolve_frame_source
from rent_shared.ffmpeg import ffmpeg
from rent_shared.frame_timing import VIDEO_FRAME_RATE
from rent_shared.input_validation import validate_inputs
from rent_shared.media_probe import audio_streams, probe_streams, video_streams

from .audio import CHANNELS, RATE, SAMPLES_PER_FRAME, resolve_audio
from .comparison_audio import write_edition_audio
from .comparison_plan import OMISSION_FRAMES, comparison_plan, credits_black_frames
from .comparison_titles import ENDING_OPENING, HEADING, LABEL, OMISSION, OPENING, write_title
from .comparison_video import excerpt_graph, footage_graph, still_graph
from .letterbox import letterbox_filter
from .movie import movie_scenes
from .movie_audio import FRAME_BYTES
from .scene_media import destination
from .smart_video import seconds

THEATRICAL = "Theatrical Edition"
EXTENDED = "Extended Edition"


class ComparisonWriter:
    def __init__(self, directory, soundtrack, bar):
        self.directory = directory
        self.soundtrack = soundtrack
        self.parts = []
        self.labels = {name: write_title(directory / f"label{i}.pgm", [(name, *LABEL)], bar=bar)
                       for i, name in enumerate((THEATRICAL, EXTENDED))}
        self.omission = write_title(directory / "omitted.pgm", OMISSION)

    def encode(self, args, graph, frames):
        part = self.directory / f"part{len(self.parts)}.mp4"
        ffmpeg(*args, "-filter_complex", graph, "-map", "[out]", "-map_metadata", "-1", "-map_chapters", "-1",
               "-r", VIDEO_FRAME_RATE, "-fps_mode", "cfr", "-c:v", "libx264", "-preset", "veryfast",
               "-crf", 15, "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_trc", "bt709",
               "-color_primaries", "bt709", "-video_track_timescale", 24000, part)
        video, = video_streams(probe_streams(part))
        if int(video.get("nb_frames", 0)) != frames:
            raise ValueError(f"Expected {frames} frames in {part.name}, got {video.get('nb_frames')}.")
        self.parts.append((part, frames))

    def card(self, lines, frames):
        image = write_title(self.directory / "card.pgm", lines)
        self.encode(["-i", image], still_graph(0, frames, "out"), frames)
        self.soundtrack.write(bytes(frames * FRAME_BYTES))

    def scene(self, audio, plan, picture_for, private):
        window = plan.window
        context = audio.theatrical(window.first_frame, window.stop_frame - window.first_frame)
        for edition, ranges in ((THEATRICAL, plan.theatrical), (EXTENDED, plan.extended)):
            print(f"  {edition} ...", flush=True)
            if private:
                title = "Theatrical Ending" if edition == THEATRICAL else "Alternate Ending"
                self.card([(title, *HEADING)], 96)
            write_edition_audio(audio, window, context, ranges, self.soundtrack, self.directory,
                                extended=edition == EXTENDED)
            args, picture = picture_for(window, edition == EXTENDED)
            graph = excerpt_graph(args, picture, ranges, self.labels[edition], self.omission)
            frames = sum(map(len, ranges)) + (len(ranges) - 1) * OMISSION_FRAMES
            self.encode(args, graph, frames)

    def finish(self, output, layout):
        frames = sum(count for _, count in self.parts)
        if self.soundtrack.tell() != frames * FRAME_BYTES:
            raise ValueError("Comparison soundtrack length does not match the picture.")
        self.soundtrack.flush()
        manifest = self.directory / "video.ffconcat"
        manifest.write_text("ffconcat version 1.0\n" + "".join(
            f"file {part.name}\nduration {seconds(count)}\n" for part, count in self.parts
        ), encoding="ascii")
        staging = self.directory / "comparison.mp4"
        ffmpeg("-f", "concat", "-i", manifest, "-f", "f64le", "-ar", RATE, "-ch_layout", layout,
               "-i", self.soundtrack.name, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
               "-af", "channelmap=map=0|1|2|3|4|5:channel_layout=5.1", "-c:a", "aac", "-b:a", "640k",
               "-movie_timescale", RATE, "-movflags", "+faststart", staging)
        streams = probe_streams(staging)
        video, = video_streams(streams)
        track, = audio_streams(streams)
        if (int(video["nb_frames"]) != frames or int(video["duration_ts"]) != frames * 1001
                or int(track["duration_ts"]) != frames * SAMPLES_PER_FRAME or track["channels"] != CHANNELS):
            raise ValueError("Unexpected frame count, duration or channel count in comparison.")
        publish_file(staging, output)
        print(f"Rendered {frames:,} frames to {output}", flush=True)


def render_comparison(config_path, output_path, *, private=False):
    output = destination(output_path, ".mp4")
    config = load_config(config_path)
    letterbox_filter(config)
    movie = resolve_frame_source(config, config_path, THEATRICAL_MOVIE_KEY)
    inputs = validate_inputs(config_path, config)
    audio = resolve_audio(config_path, config, inputs)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".rent-comparison-", dir=output.parent) as temp:
        directory = Path(temp)

        def picture_for(window, extended):
            return footage_graph(config_path, config, movie, inputs, window, extended, directory)

        with (directory / "audio.f64").open("wb") as soundtrack:
            writer = ComparisonWriter(directory, soundtrack, config["video"]["theatrical_letterbox_height"])
            writer.card(ENDING_OPENING if private else OPENING, 72)
            for name, build in movie_scenes(config).items():
                ending = name == "alternate-ending"
                if private and not ending:
                    continue
                title = name.replace("-", " ").title()
                print(f"Comparing {title} ...", flush=True)
                edit = build(config)
                black = credits_black_frames(movie, edit.resume) if ending and not private else None
                plan = comparison_plan(edit, ending_black=black, private=private)
                if not private:
                    writer.card([(title, *HEADING)], 48)
                writer.scene(audio, plan, picture_for, private)
            writer.finish(output, audio.layout)
