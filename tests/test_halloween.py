from array import array
from io import BytesIO
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rent_render import halloween, timeline
from rent_render.edits import Window
from rent_render.preview import preview_window
from rent_shared.config import load_config
from rent_shared.frame_source import FrameSource


class HalloweenTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(__file__).resolve().parents[1] / "config.example.toml"
        self.config = load_config(self.path)
        self.edit = halloween.plan(self.config)
        self.window = preview_window(self.edit)

    def test_picture_cuts(self):
        self.assertEqual(self.edit.scene_frames, 2133)
        self.assertEqual(self.window.output_frames, 2469)
        with patch.object(timeline, "resolve_frame_source", side_effect=[
            FrameSource(Path("movie.mkv")), FrameSource(Path("deleted.mkv"))
        ]):
            inputs, graph = timeline.picture_graph(self.path, self.config, self.window)
        self.assertEqual(inputs[0], inputs[2])
        self.assertNotEqual(inputs[0], inputs[1])
        for index, (start, stop) in enumerate([(159480, 159600), (1503, 3636), (159600, 159816)]):
            self.assertIn(f"[{index}:V:0]trim=start_frame={start}:end_frame={stop},", graph)
        self.assertIn("[scene1]crop=1920:788", graph)
        self.assertIn("[before0][letterboxed][after2]concat=n=3", graph)
        for effect in ("fade", "tpad", "blend"):
            self.assertNotIn(effect, graph)

    def test_audio_cuts_fade_both_sides_without_shifting(self):
        # Use one channel and one sample per frame to make both joins easy to inspect.
        audio = Mock()
        audio.theatrical.return_value = array("f", range(159480, 159816))
        audio.scene.return_value = array("d", range(1503, 3636))
        stream = BytesIO()
        with patch.multiple(timeline, CHANNELS=1, SAMPLES_PER_FRAME=1, ANTI_CLICK=3):
            timeline.write_audio(audio, self.window, stream)
        audio.theatrical.assert_called_once_with(159480, 336)
        audio.scene.assert_called_once_with(1503, 2133)
        expected = [*range(159480, 159600), *range(1503, 3636), *range(159600, 159816)]
        for cut in (120, 120 + 2133):
            expected[cut-2] *= 0.5
            expected[cut-1:cut+1] = [0, 0]
            expected[cut+1] *= 0.5
        actual = array("d", stream.getvalue())
        self.assertEqual(len(actual), len(expected))
        for a, b in zip(actual, expected):
            self.assertAlmostEqual(a, b)

    def test_preview_length_is_independent_of_edit(self):
        short = Window(self.edit, 159599, 159601)
        self.assertEqual(short.output_frames, 2135)
        self.assertEqual(short.edit.added_frames, 2133)

    def test_invalid_boundaries(self):
        for key, value in (("start_frame", -1), ("end_frame", 1502), ("theatrical_insert_frame", 119)):
            with self.subTest(key=key), patch.dict(self.config["edits"]["halloween"], {key: value}):
                with self.assertRaises(ValueError):
                    preview_window(halloween.plan(self.config))
