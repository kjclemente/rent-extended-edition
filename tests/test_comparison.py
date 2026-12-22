"""Frame and sample boundaries of the comparison renders."""

from array import array
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import create_rent_extended as render
from rent_render.audio import CHANNELS, SAMPLES_PER_FRAME
from rent_render.comparison import ComparisonWriter
from rent_render.comparison_audio import write_excerpts
from rent_render.comparison_video import excerpt_graph, footage_graph
from rent_render.edits import Insertion, Window
from rent_render.comparison_plan import comparison_plan, credits_black_frames, OMISSION_FRAMES
from rent_render.comparison_titles import OPENING
from rent_render.movie import movie_scenes
from rent_render.movie_audio import FRAME_BYTES
from rent_shared.config import load_config
from rent_shared.ffmpeg import ffmpeg
from rent_shared.frame_source import FrameSource, resolve_frame_source
from rent_shared.media_probe import file_signature, source_signature


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        self.config["deleted_video"]["goodbye_love"]["enable_facial_antialiasing"] = False

    def edit(self, name):
        return movie_scenes(self.config)[name](self.config)

    def test_cuts_and_short_insert(self):
        for name in ("my-cat-fell", "halloween"):
            edit = self.edit(name)
            plan = comparison_plan(edit)
            self.assertEqual(plan.window.first_frame, edit.cut - 96)
            self.assertEqual(plan.theatrical, (range(192),))
            self.assertEqual(plan.extended, (range(192), range(edit.scene_frames, edit.scene_frames + 192)))
        self.config["edits"]["halloween"]["end_frame"] = 1602
        self.assertEqual(comparison_plan(self.edit("halloween")).extended, (range(292),))

    def test_black_intervals_and_fade_endpoints(self):
        plan = comparison_plan(self.edit("goodbye-love"))
        self.assertEqual(plan.window.first_frame, 163086)
        self.assertEqual(plan.theatrical, (range(192 + 73),))
        self.assertEqual(list(map(len, plan.extended)), [192 + 72 + 1, 192 + 120])
        self.assertEqual(plan.extended[-1].stop, plan.window.output_frames)

    def test_dissolve_midpoint_and_return(self):
        plan = comparison_plan(self.edit("she-still-loves-you"))
        self.assertEqual(plan.window.first_frame + 96, 170332)
        self.assertEqual(plan.theatrical, (range(192),))
        self.assertEqual(plan.extended[0], range(192))
        self.assertEqual(len(plan.extended[-1]), 192 + 72 + 2)
        self.assertEqual(plan.window.stop_frame, 170399 + 97)

    def test_endings_use_picture_clock(self):
        edit = self.edit("alternate-ending")
        plan = comparison_plan(edit, ending_black=210)
        for clips in (plan.theatrical, plan.extended):
            self.assertEqual(plan.window.first_frame + clips[0].start, 182545)
            self.assertEqual(len(clips[0]), 192)
        self.assertEqual(len(plan.theatrical[1]), 192 + 210)
        self.assertEqual(len(plan.extended[1]), 192 + 72)
        private = comparison_plan(edit, private=True)
        for clips, extra in ((private.theatrical, 0), (private.extended, 74)):
            clip, = clips
            self.assertEqual(private.window.first_frame + clip.start, 182545)
            self.assertEqual(private.window.first_frame + clip.stop, 185239 + extra + 96)

    def test_only_contiguous_black_at_credits(self):
        stats = b"".join(b"lavfi.signalstats.YMAX=%d\n" % i for i in (16, 200, 19, 17, 16))
        with patch("rent_render.comparison_plan.ffmpeg", return_value=stats):
            self.assertEqual(credits_black_frames(FrameSource(Path("movie")), 5), 2)

    def test_omission_audio(self):
        source = BytesIO(array("d", [1.0]) * (108 * CHANNELS * SAMPLES_PER_FRAME))
        out = BytesIO()
        write_excerpts(source, (range(97), range(101, 108)), out)
        self.assertEqual(out.tell(), (104 + OMISSION_FRAMES) * FRAME_BYTES)
        values = array("d", out.getvalue())[::CHANNELS]
        self.assertEqual(values[0], 0)
        self.assertEqual(values[239], 1)
        self.assertEqual(values[-240], 1)
        self.assertEqual(values[-1], 0)
        self.assertEqual(values[94 * SAMPLES_PER_FRAME], 1)
        self.assertLess(values[94 * SAMPLES_PER_FRAME + 1], 1)
        self.assertLess(values[130 * SAMPLES_PER_FRAME - 2], 1)
        self.assertAlmostEqual(values[97 * SAMPLES_PER_FRAME - 1], 0)
        self.assertFalse(any(values[97 * SAMPLES_PER_FRAME:127 * SAMPLES_PER_FRAME + 1]))
        self.assertEqual(values[130 * SAMPLES_PER_FRAME - 1], 1)

    def test_continuous_audio_is_unchanged_across_chunks(self):
        frames = [bytes([n]) * FRAME_BYTES for n in range(102)]
        out = BytesIO()
        write_excerpts(BytesIO(b"".join(frames)), (range(2, 101),), out)
        expected = b"".join(frames[2:101])
        edge = 240 * CHANNELS * 8
        self.assertEqual(out.tell(), len(expected))
        self.assertTrue(out.getvalue()[edge:-edge] == expected[edge:-edge])

    def test_five_ms_fades_on_every_channel(self):
        source = BytesIO(array("d", [1.0]) * (CHANNELS * SAMPLES_PER_FRAME))
        out = BytesIO()
        write_excerpts(source, (range(1),), out)
        samples = array("d", out.getvalue())
        for channel in range(CHANNELS):
            values = samples[channel::CHANNELS]
            self.assertEqual(values[0], 0)
            self.assertTrue(all(a < b for a, b in zip(values[:239], values[1:240])))
            self.assertEqual(values[-1], 0)
            for start, end in zip(values[:240], values[-240:]):
                self.assertAlmostEqual(start + end, 1.0, places=14)
            self.assertTrue(all(v == 1 for v in values[239:-239]))

    def test_short_audio_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Audio ends"):
            write_excerpts(BytesIO(bytes(FRAME_BYTES)), (range(2),), BytesIO())
        with self.assertRaisesRegex(ValueError, "Audio ends"):
            write_excerpts(BytesIO(bytes(FRAME_BYTES)), (range(4), range(6, 10)), BytesIO())

    def test_cli_and_numbering(self):
        with TemporaryDirectory() as tmp, patch.object(render, "CONFIG_PATH", Path(tmp) / "config.toml"), \
                patch.object(render, "render_comparison") as run:
            folder = Path(tmp) / "Edition Comparisons"
            folder.mkdir()
            (folder / "RENT (2005) - Alternate Ending Comparison.mp4").touch()
            with patch("sys.argv", ["render", "--comparison"]):
                self.assertEqual(render.main(), 0)
            self.assertEqual(run.call_count, 2)
            self.assertFalse(run.call_args_list[0].kwargs["private"])
            self.assertTrue(run.call_args.kwargs["private"])
            self.assertEqual(run.call_args.args[1], folder / "RENT (2005) - Alternate Ending Comparison (2).mp4")

            run.reset_mock()
            with patch("sys.argv", ["render", "--comparison", "--output", "pair"]):
                self.assertEqual(render.main(), 0)
            self.assertEqual([call.args[1].parent for call in run.call_args_list], [folder / "pair"] * 2)
            for mode in ("showcase", "endings"):
                with patch("sys.argv", ["render", "--comparison", mode, "--output", "custom.mp4"]):
                    self.assertEqual(render.main(), 0)
                self.assertEqual(run.call_args.args[1], folder / "custom.mp4")

    def test_prepared_video_across_clip_boundary(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Theatrical Clips"
            folder.mkdir()
            first, second = folder / "clip-000000.mkv", folder / "clip-000001.mkv"
            deleted = root / "deleted.mkv"
            original = root / "movie.mkv"
            original.touch()  # Empty so a fallback to the movie would fail.
            for path, color in zip((first, second, deleted), ("white", "black", "gray")):
                ffmpeg("-f", "lavfi", "-i", f"color={color}:s=32x32:r=24000/1001", "-frames:v", 5,
                       "-c:v", "ffv1", path)
            manifest = {"source": source_signature(original), "clip_start_frames": [0, 5], "frame_count": 10,
                        "files": [file_signature(first), file_signature(second)]}
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            config = {"inputs": {"theatrical_movie": str(original), "deleted_scenes": str(deleted)},
                      "video": {"theatrical_letterbox_height": 0, "deleted_letterbox_height": 0}}
            window = Window(Insertion(6, 6, 0, 1), 2, 9)
            movie = resolve_frame_source(config, root / "config.toml", "theatrical_movie")
            self.assertEqual(credits_black_frames(movie, 9), 4)
            for extended in (False, True):
                args, graph = footage_graph(root / "config.toml", config, movie, None, window, extended, root)
                self.assertIn(first, args)
                self.assertIn(second, args)
                data = ffmpeg(*args, "-filter_complex", graph, "-map", "[picture]", "-f", "rawvideo", "-")
                expected = [235] * 3 + [16] + ([126] * 2 if extended else []) + [16] * 3
                self.assertEqual(data[::1536], bytes(expected))

    def test_labels_on_black_and_silent_card(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            output = directory / "comparison-test.mp4"
            with (directory / "audio").open("wb") as stream:
                writer = ComparisonWriter(directory, stream, 140)
                writer.card(OPENING, 4)
                args = ["-f", "lavfi", "-i", "color=s=1920x1080:r=24000/1001"]
                graph = excerpt_graph(args, "[0:v]trim=end_frame=15[picture]", (range(4), range(10, 15)),
                                      writer.labels["Extended Edition"], writer.omission)
                writer.encode(args, graph, 39)
                stream.write(bytes(39 * FRAME_BYTES))
                writer.finish(output, "5.1(side)")
            raw = ffmpeg("-i", output, "-vf", "crop=1920:140:0:940,extractplanes=y", "-f", "rawvideo", "-")
            size = 1920 * 140
            self.assertEqual(len(raw), 43 * size)
            for frame in (3, 4, 7, 8, 37, 38, 42):
                bar = raw[frame * size:(frame + 1) * size]
                visible = [divmod(i, 1920) for i, v in enumerate(bar) if v > 50]
                if 4 <= frame < 8 or frame >= 38:
                    self.assertAlmostEqual(max(x for y, x in visible), 1871, delta=2)
                    self.assertAlmostEqual((visible[0][0] + visible[-1][0]) / 2, 69.5, delta=1)
                else:
                    self.assertFalse(visible)
