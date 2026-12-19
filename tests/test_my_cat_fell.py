from array import array
from io import BytesIO
from math import cos, pi, sin
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rent_render import my_cat_fell, timeline
from rent_render.edits import Window
from rent_render.preview import preview_window
from rent_shared.config import load_config
from rent_tools.inspect_tones import scene_ranges


class MyCatFellTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        self.edit = my_cat_fell.plan(self.config)

    def test_picture_and_audio_ranges(self):
        edit = self.edit
        self.assertEqual((edit.cut, edit.resume), (144607, 144607))
        self.assertEqual((edit.start_frame, edit.end_frame, edit.added_frames), (464, 1320, 857))
        self.assertEqual(edit.return_video_frames, 0)
        self.assertEqual(edit.required_follow, 17)
        self.assertEqual(edit.deleted_stop_frame, 1338)
        self.assertEqual(preview_window(edit).output_frames, 121 + 857 + 216)
        with self.assertRaisesRegex(ValueError, "return fade"):
            Window(edit, edit.cut - 1, edit.resume + 16)
        label, start, end = scene_ranges(self.config)[0]
        self.assertEqual(label, "My Cat Fell")
        self.assertAlmostEqual(start, 464 * 2002 / 48000 - 0.010)
        self.assertAlmostEqual(end, 1321 * 2002 / 48000 + 0.670)

    def test_equal_power_joins_on_original_sample_clocks(self):
        # A short picture range keeps the sample ramps small. Both joins
        # still use the exact timings and minimum context of the movie edit.
        self.config["edits"]["my_cat_fell"]["end_frame"] = 466
        edit = my_cat_fell.plan(self.config)
        window = Window(edit, edit.cut - 1, edit.resume + 17)
        audio = Mock()
        audio.theatrical.side_effect = lambda f, n: array("d", range(f * 2002, (f + n) * 2002))
        audio.scene.side_effect = audio.theatrical.side_effect
        output = BytesIO()
        with patch.object(timeline, "CHANNELS", 1):
            timeline.write_audio(audio, window, output)
        samples = array("d", output.getvalue())
        self.assertEqual(len(samples), window.output_frames * 2002)
        movie = edit.cut * 2002
        entry = 2002
        resume = 4 * 2002
        self.assertEqual(samples[entry - 481], movie - 481)
        self.assertEqual(samples[entry + 480], 464 * 2002 + 480)
        self.assertEqual(samples[resume + 10559], 467 * 2002 + 10559)
        self.assertEqual(samples[resume + 32160], movie + 32160)
        self.assertEqual(samples[-1], window.stop_frame * 2002 - 1)
        for first, length, left, right in (
            (entry - 480, 960, movie - 480, 464 * 2002 - 480),
            (resume + 10560, 21600, 467 * 2002 + 10560, movie + 10560),
        ):
            for i in (0, length // 2, length - 2, length - 1):
                angle = pi * i / (2 * (length - 1))
                expected = (left + i) * cos(angle) + (right + i) * sin(angle)
                self.assertAlmostEqual(samples[first + i], expected, delta=0.001)
