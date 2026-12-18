"""Regression checks for the optional Goodbye Love picture repair."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

from rent_render import goodbye_love, timeline
from rent_render.facial_antialiasing import SHOTS, prepare_crops
from rent_render.letterbox import letterbox_filter
from rent_render.preview import preview_window
from rent_render.smart_video import Span, patch_graph
from rent_shared.config import load_config
from rent_shared.frame_source import FrameSource


class FacialRepairTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        self.options = self.config["deleted_video"]["goodbye_love"]

    def test_disabled_and_missing_settings(self):
        original = goodbye_love.plan(self.config)
        self.assertIsNone(original.antialiasing_reference)
        self.assertEqual(prepare_crops(original, None, None), [])
        del self.config["deleted_video"]
        with self.assertRaises(ValueError):
            goodbye_love.plan(self.config)

    def test_invalid_settings(self):
        for enabled, ref in [("false", 6318), (True, -1), (True, True), (True, 6318.5),
                             (True, 3400), (True, 9500), (True, None)]:
            with self.subTest(enabled=enabled, ref=ref), self.assertRaises(ValueError):
                self.options.update(enable_facial_antialiasing=enabled, antialiasing_reference_frame=ref)
                goodbye_love.plan(self.config)

    def test_bounds_and_filter_padding(self):
        self.assertEqual(sum(s.last - s.first + 1 for s in SHOTS), 1030)
        for s in SHOTS:
            self.assertEqual((s.keys[0][0], s.keys[-1][0]), (s.first, s.last))
            for _, top, bottom in s.keys:
                self.assertGreaterEqual(top - s.y, 24)
                self.assertLessEqual(bottom - s.y + 24, s.height)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional NumPy")
    def test_both_graphs_follow_shifted_reference(self):
        self.options.update(enable_facial_antialiasing=True, antialiasing_reference_frame=6325)
        self.config["offsets"] = {"deleted_frames": 11}
        edit = goodbye_love.plan(self.config)
        self.assertEqual(edit.antialiasing_reference, 6336)
        with patch.object(timeline, "resolve_frame_source", return_value=FrameSource(Path("input.mkv"))), \
                patch.object(timeline, "prepare_crops", return_value=list(range(len(SHOTS)))):
            inputs, preview = timeline.picture_graph(None, self.config, preview_window(edit))
        self.assertEqual(len(inputs), 10)
        movie = patch_graph(Span(edit.cut - 1, edit.resume + 1, edit), letterbox_filter(self.config))
        for graph in (preview, movie):
            self.assertEqual(graph.count("overlay="), 7)
            self.assertIn("setpts=N+2278[face0]", graph)
            self.assertIn("setpts=N+2868[face1]", graph)
            self.assertIn("setpts=N+4897[face6]", graph)
            self.assertIn("[fixed6]crop=1920:788", graph)
            self.assertLess(graph.index("filter=spline36"), graph.index("fade=in"))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional NumPy")
    def test_only_edge_luma_changes(self):
        import numpy as np
        from rent_render.facial_filter import repair
        for shot in SHOTS:
            pixels = shot.width * shot.height
            frame = np.full(pixels * 3 // 2, 128, np.uint8)
            y = frame[:pixels].reshape(shot.height, shot.width)
            y[:] = np.where(np.arange(shot.width) < 200 + np.arange(shot.height)[:, None] // 6, 20, 180)
            before = frame.copy()
            repair(frame, shot, shot.first)
            changed = np.flatnonzero(frame != before)
            self.assertGreater(len(changed), 0)
            self.assertLess(changed.max(), y.size)
            columns = changed % shot.width
            self.assertTrue(np.all((columns >= 186) & (columns < 260)))

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "optional NumPy")
    def test_cheek_masks_protect_nearby_details(self):
        import numpy as np
        from rent_render.facial_filter import repair
        for shot in (SHOTS[0], SHOTS[-1]):
            y = np.full((shot.height, shot.width), 20, np.uint8)
            y[:, 235:] = 180
            y[173:178, 228:232] = 65  # Earring highlight
            y[178:183, 242:247] = 30  # Mouth
            original = y.copy()
            repair(y, shot, shot.first)
            self.assertTrue(np.any(y[:, 233:237] != original[:, 233:237]))
            if shot.wide:
                np.testing.assert_array_equal(y[:, :231], original[:, :231])
                np.testing.assert_array_equal(y[:, 240:], original[:, 240:])
            else:
                np.testing.assert_array_equal(y[:, :233], original[:, :233])
