import unittest
from array import array
from pathlib import Path

from rent_render.audio_transitions import crossfade, fade
from rent_shared.ffmpeg import ffmpeg
from rent_render.preview import preview_window
from rent_render.she_still_loves_you import plan, street_gain
from rent_render.video_transitions import BLACK_FRAMES, dissolve, fade_from_black, fade_to_black
from rent_shared.config import load_config


class SceneTests(unittest.TestCase):
    def test_relative_timing(self):
        config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        scene = config["edits"]["she_still_loves_you"]
        original = preview_window(plan(config))
        self.assertEqual(original.output_frames, 1931)
        self.assertEqual(original.edit.scene_frames, 1523)
        edit = original.edit
        self.assertEqual((edit.cut, edit.resume), (170296, 170399))
        self.assertEqual(edit.cut * 2002 + edit.entrance.outgoing_samples, 341073600)
        self.assertEqual(edit.resume + edit.exit.return_delay, 170405)
        self.assertEqual(edit.exit.return_fade, 36)
        scene["theatrical_reference_frame"] += 100
        moved = preview_window(plan(config))
        self.assertEqual(moved.first_frame, original.first_frame + 100)
        self.assertEqual(moved.output_frames, original.output_frames)
        self.assertEqual(moved.edit.resume, edit.resume + 100)
        self.assertEqual(moved.edit.entrance, edit.entrance)
        scene["theatrical_reference_frame"] = 260
        with self.assertRaises(ValueError):
            preview_window(plan(config))

    def test_street_gain_and_preserved_samples(self):
        left = array("d", [1, 0] * 6)
        right = array("d", [0, 1] * 6)
        crossfade(left, right, 2, 5, curve=street_gain)
        self.assertEqual(list(right[:2]), [1, 0])
        self.assertAlmostEqual(right[5], 0.5 ** 1.5)
        for i in range(0, 10, 2):
            self.assertAlmostEqual(right[i] ** 2 + right[i+1] ** 2, 1)
        self.assertEqual(list(right[-4:]), [0, 1, 0, 1])

    def test_fade_preserves_source_time(self):
        samples = array("d", [1, 2, 3, 4, 5])
        fade(samples, 1, 1, 3, fade_in=True)
        self.assertEqual(samples[1], 0)
        self.assertAlmostEqual(samples[2], 1.5)
        self.assertEqual(list(samples[3:]), [4, 5])
        fade(samples, 1, 2, 3, fade_in=False)
        self.assertEqual(samples[-1], 0)

    def test_picture_transitions(self):
        white = ("-f", "lavfi", "-i", "color=white:s=16x16:r=24000/1001")
        black = ("-f", "lavfi", "-i", "color=black:s=16x16:r=24000/1001")
        raw = ("-pix_fmt", "yuv420p", "-f", "rawvideo", "-")
        # The first luma byte of each flat 16x16 YUV420 frame.
        step = 384
        for length in (48, 96):
            graph = f"trim=end_frame={length}," + fade_to_black(length, length)
            values = ffmpeg(*white, "-vf", graph, *raw)[::step]
            self.assertEqual(len(values), length + BLACK_FRAMES)
            self.assertEqual(values[0], 235)
            self.assertEqual(values[length-1:], bytes([16]) * (1 + BLACK_FRAMES))
        values = ffmpeg(*white, "-vf", fade_from_black(), "-frames:v", 49, *raw)[::step]
        self.assertEqual((values[0], values[-1]), (16, 235))
        values = ffmpeg(*white, *black, "-filter_complex", dissolve(72), "-frames:v", 72, *raw)[::step]
        self.assertEqual(len(values), 72)
        self.assertTrue(all(a > b for a, b in zip(values, values[1:])))
        self.assertAlmostEqual(values[35], 127, delta=2)
