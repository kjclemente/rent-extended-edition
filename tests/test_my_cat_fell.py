from array import array
from io import BytesIO
from math import cos, pi, sin
from pathlib import Path
import unittest
from unittest.mock import Mock

from rent_render import audio, my_cat_fell, timeline
from rent_render.edits import Window
from rent_render.movie import movie_windows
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
        self.assertEqual((edit.start_frame, edit.end_frame, edit.added_frames), (464, 1430, 967))
        self.assertEqual(edit.return_video_frames, 0)
        self.assertEqual(edit.required_follow, 1)
        self.assertEqual(edit.first_edit_frame, edit.cut - 8)
        self.assertEqual(preview_window(edit).output_frames, 128 + 967 + 216)
        with self.assertRaisesRegex(ValueError, "audio handoff"):
            Window(edit, edit.cut - 7, edit.resume + 1)
        label, start, end = scene_ranges(self.config)[0]
        self.assertEqual(label, "My Cat Fell")
        self.assertAlmostEqual(start, 464 * 2002 / 48000 - 0.010)
        self.assertAlmostEqual(end, 1431 * 2002 / 48000)

    def test_optional_scene_defaults_on_and_can_still_be_previewed(self):
        settings = self.config["edits"]["my_cat_fell"]
        self.assertIs(settings.pop("enabled"), True)
        windows = movie_windows(self.config, 194256, 17352)
        self.assertEqual(windows[0].edit, self.edit)
        settings["enabled"] = False
        self.assertEqual(movie_windows(self.config, 194256, 17352), windows[1:])
        self.assertEqual(scene_ranges(self.config)[0][0], "Halloween")
        self.assertEqual(my_cat_fell.plan(self.config), self.edit)
        for value in ("false", 0, None):
            settings["enabled"] = value
            with self.assertRaisesRegex(ValueError, "my_cat_fell.enabled"):
                movie_windows(self.config, 194256, 17352)

    def test_short_scene_cannot_overlap_fades(self):
        self.config["edits"]["my_cat_fell"]["end_frame"] = 477
        with self.assertRaisesRegex(ValueError, "too short"):
            my_cat_fell.plan(self.config)

    def test_center_mix_retains_stereo_difference_and_surrounds(self):
        samples = array("d", [0.4, -0.1, 0.45, 0, 0.01, 0.01])
        audio.focus_dialogue(samples)
        self.assertAlmostEqual(samples[0], 0.4 - 0.181802)
        self.assertAlmostEqual(samples[1], -0.1 - 0.181802)
        self.assertEqual(list(samples[2:]), [0.5, 0, 0.01, 0.01])
        loud = array("d", [0, 0, 0.98, 0, 0, 0])
        audio.focus_dialogue(loud)
        self.assertAlmostEqual(loud[2], 10 ** (-0.1 / 20))

    def test_audio_joins_on_original_sample_clocks(self):
        self.config["edits"]["my_cat_fell"]["end_frame"] = 483
        edit = my_cat_fell.plan(self.config)
        window = Window(edit, edit.cut - 8, edit.resume + 1)
        source = Mock()
        # Different ramps in the two center channels expose off-by-one errors.
        def ramp(count, scale):
            data = array("d", [0]) * (count * 2002 * 6)
            data[2::6] = array("d", (i * scale for i in range(count * 2002)))
            return data
        source.theatrical.return_value = ramp(9, 1e-5)
        source.scene.return_value = ramp(21, 0.9e-5)
        output = BytesIO()
        timeline.write_audio(source, window, output)
        source.scene.assert_called_once_with(463, 21)
        samples = array("d", output.getvalue())[2::6]
        self.assertEqual(len(samples), window.output_frames * 2002)
        entry = 8 * 2002
        resume = 28 * 2002
        for i in (0, 480, 959):
            angle = pi * i / (2 * 959)
            expected = (entry - 480 + i) * cos(angle) + (2002 - 480 + i) * sin(angle)
            self.assertAlmostEqual(samples[entry - 480 + i], expected * 1e-5, places=11)
        for i in (-28028, -20000, -14880, -7800, -720, -1, 0, 2001):
            outgoing = (1 + cos(pi * min(1, (i + 28028) / 28027))) / 2
            incoming = (1 - cos(pi * min(1, max(0, (i + 14880) / 14159)))) / 2
            expected = outgoing * (21 * 2002 + i) + incoming * (entry + i)
            self.assertAlmostEqual(samples[resume + i], expected * 1e-5, places=11)
