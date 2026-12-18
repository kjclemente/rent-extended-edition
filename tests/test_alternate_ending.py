from array import array
from io import BytesIO
from math import cos, pi, sin
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rent_render import alternate_ending, timeline
from rent_render.audio import SAMPLES_PER_FRAME
from rent_render.edits import Window
from rent_render.preview import preview_window
from rent_shared.config import load_config
from rent_shared.frame_source import FrameSource
from rent_tools.inspect_tones import scene_ranges


class AlternateEndingTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        self.settings = self.config["edits"]["alternate_ending"]
        self.edit = alternate_ending.plan(self.config)
        self.window = preview_window(self.edit)

    def test_picture_and_preview(self):
        self.assertEqual(self.edit.scene_frames, 2600)
        self.assertEqual(self.edit.added_frames, 74)
        self.assertEqual(self.window.first_frame, 181592)
        self.assertEqual(self.window.output_frames, 3937)
        with patch.object(timeline, "resolve_frame_source", side_effect=[
            FrameSource(Path("movie.mkv")), FrameSource(Path("deleted.mkv"))
        ]):
            _, graph = timeline.picture_graph(None, self.config, self.window)
        for first, stop in [(181592, 182641), (14615, 17215), (185239, 185455)]:
            self.assertIn(f"trim=start_frame={first}:end_frame={stop}", graph)
        self.assertEqual(graph.count("stop=72:color=black"), 1)
        self.assertNotIn("fade=", graph)
        self.assertNotIn("blend=", graph)

    def test_alignment_follows_picture(self):
        self.assertEqual(self.edit.entrance.first_sample, 363788304)
        self.assertEqual(self.edit.deleted_audio_start_sample, 27400252)
        self.assertEqual(self.edit.exit.audio_resume_sample, 370784208)
        self.settings["video_start_frame"] += 1
        moved = alternate_ending.plan(self.config)
        self.assertEqual(moved.deleted_audio_start_sample, 27400252 + SAMPLES_PER_FRAME)
        self.assertAlmostEqual(scene_ranges(self.config)[-1][1], moved.deleted_audio_start_sample / 48000)

    def test_invalid_timing(self):
        for key, value in (("theatrical_audio_handoff_timestamp", "02:06:57.650"),
                           ("theatrical_audio_resume_timestamp", "02:08:42.000"),
                           ("theatrical_audio_resume_timestamp", "02:08:47.000"),
                           ("video_start_frame", 2)):
            with self.subTest(key=key), patch.dict(self.settings, {key: value}), self.assertRaises(ValueError):
                alternate_ending.plan(self.config)
        with self.assertRaises(ValueError):
            Window(self.edit, self.edit.cut - 120, self.edit.resume + 216)

    def test_audio_no_shift_at_picture_cut_or_credits(self):
        # Shorten the edit while retaining the sample offsets inside each frame.
        self.settings.update(theatrical_insert_frame=181714, theatrical_resume_frame=181720,
                             video_start_frame=13688, video_end_frame=13689,
                             theatrical_audio_resume_timestamp="02:06:19.100")
        edit = alternate_ending.plan(self.config)
        window = Window(edit, 181711, 181722)
        audio = Mock()
        audio.theatrical.side_effect = lambda f, n: array("d", range(f * 2002, (f + n) * 2002))
        audio.scene.side_effect = audio.theatrical.side_effect
        output = BytesIO()
        with patch.object(timeline, "CHANNELS", 1):
            timeline.write_audio(audio, window, output)
        samples = array("d", output.getvalue())
        self.assertEqual(len(samples), window.output_frames * 2002)
        first = 363788304 - 181711 * 2002
        self.assertEqual(samples[first - 1], 363788303)
        for i in (0, 239, 240, 479):
            angle = pi * i / (2 * 479)
            expected = (363788304 + i) * cos(angle) + (27400252 + i) * sin(angle)
            self.assertAlmostEqual(samples[first + i], expected, delta=0.001)
        self.assertEqual(samples[first + 480], 27400252 + 480)
        self.assertEqual(samples[3 * 2002], 13688 * 2002)
        self.assertEqual(samples[5 * 2002 - 240], 13690 * 2002 - 240)
        self.assertEqual(samples[5 * 2002 - 1], 0)
        resume = 77 * 2002
        attack = resume - (181720 * 2002 - 7579100 * 48)
        self.assertFalse(any(samples[5 * 2002:attack]))
        self.assertEqual(samples[attack], 0)
        self.assertEqual(samples[attack + 239], 7579100 * 48 + 239)
        self.assertEqual(samples[resume], 181720 * 2002)
