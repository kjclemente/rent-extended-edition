from array import array
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rent_render import goodbye_love, timeline
from rent_render.audio import SAMPLES_PER_FRAME
from rent_render.preview import preview_window
from rent_shared.config import load_config
from rent_shared.frame_source import FrameSource


class GoodbyeLoveTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        self.edit = goodbye_love.plan(self.config)
        self.window = preview_window(self.edit)

    def test_picture(self):
        self.assertEqual(self.edit.scene_frames, 8093)
        self.assertEqual(self.edit.added_frames, 8212)
        self.assertEqual(self.window.output_frames, 8621)
        with patch.object(timeline, "resolve_frame_source", side_effect=[
            FrameSource(Path("movie.mkv")), FrameSource(Path("deleted.mkv"))
        ]):
            _, graph = timeline.picture_graph(None, self.config, self.window)
        self.assertIn("trim=start_frame=163062:end_frame=163182", graph)
        self.assertIn("trim=start_frame=3708:end_frame=11801", graph)
        self.assertIn("trim=start_frame=163255:end_frame=163471", graph)
        self.assertIn("stop=72:color=black[lead]", graph)
        self.assertIn("stop=120:color=black[ending]", graph)
        self.assertEqual(graph.count("fade=in:s=0:n=48"), 1)
        self.assertNotIn("fade=out", graph)

    def test_invalid_audio_boundaries(self):
        for key, timestamp in (("end", "01:53:29.100"), ("resume", "01:53:27.899"), ("resume", "01:53:30")):
            with self.subTest(key=key), patch.dict(self.config["edits"]["goodbye_love"],
                                                  {f"theatrical_audio_{key}_timestamp": timestamp}):
                with self.assertRaises(ValueError):
                    goodbye_love.plan(self.config)

    def test_tail_and_return(self):
        # Use a short stand-in scene and a sample counter as the theatrical source.
        self.config["edits"]["goodbye_love"]["end_frame"] = 3907
        window = preview_window(goodbye_love.plan(self.config))
        audio = Mock()
        audio.theatrical.side_effect = lambda start, count: array(
            "d", range(start * SAMPLES_PER_FRAME, (start + count) * SAMPLES_PER_FRAME))
        audio.scene.return_value = array("d", [2]) * (200 * SAMPLES_PER_FRAME)
        stream = BytesIO()
        with patch.object(timeline, "CHANNELS", 1):
            timeline.write_audio(audio, window, stream)
        samples = array("d", stream.getvalue())
        start = (window.lead + 72) * SAMPLES_PER_FRAME
        stop = start + 200 * SAMPLES_PER_FRAME
        resume = stop + 120 * SAMPLES_PER_FRAME
        self.assertEqual(len(samples), window.output_frames * SAMPLES_PER_FRAME)
        self.assertEqual(samples[start - 55308 - 239], 326779200 - 239)
        self.assertEqual(samples[start - 55308], 0)
        self.assertFalse(any(samples[start - 55307:start]))
        self.assertEqual(samples[start], 0)
        self.assertAlmostEqual(samples[start + 48_048], 1, delta=0.001)
        self.assertLess(samples[start + 96_094], 2)
        self.assertEqual(samples[start + 96_095], 2)
        self.assertEqual(samples[stop - 240], 2)
        self.assertEqual(samples[stop - 1], 0)
        attack = resume - 56638
        self.assertFalse(any(samples[stop:attack]))
        self.assertEqual(samples[attack], 0)
        self.assertEqual(samples[attack + 239], 326779872 + 239)
        self.assertEqual(samples[resume], 163255 * SAMPLES_PER_FRAME)
