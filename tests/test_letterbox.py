import unittest
from pathlib import Path
from unittest.mock import patch

from rent_render import timeline
from rent_render.letterbox import letterbox_filter
from rent_render.movie import SCENES
from rent_render.preview import preview_window
from rent_shared.ffmpeg import ffmpeg
from rent_render.smart_video import Span, patch_graph
from rent_shared.config import load_config
from rent_shared.frame_source import FrameSource


def settings(target, source):
    return {"video": {"theatrical_letterbox_height": target, "deleted_letterbox_height": source}}


class LetterboxTests(unittest.TestCase):
    def test_bypass_and_validation(self):
        with self.assertRaises(ValueError):
            letterbox_filter({})
        self.assertEqual(letterbox_filter(settings(140, 140)), "")
        for invalid in (True, -2, 540, 141, "140", 140.0, None):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                letterbox_filter(settings(invalid, 146))
        with self.assertRaises(ValueError):
            letterbox_filter({"video": {"theatrical_letterbox_height": 140}})

    def test_output_geometry(self):
        for source in (146, 120):
            filters = letterbox_filter(settings(140, source))
            self.assertEqual("zscale" in filters, source == 146)
            raw = ffmpeg("-f", "lavfi", "-i", "color=white:s=1920x1080",
                         "-vf", filters, "-frames:v", 1, "-pix_fmt", "yuv420p", "-f", "rawvideo", "-")
            self.assertEqual(len(raw), 1920 * 1080 * 3 // 2)
            self.assertEqual(raw[:1920 * 1080:1920], bytes([16] * 140 + [235] * 800 + [16] * 140))

    def test_halloween_with_untagged_theatrical_input(self):
        # With mixed color metadata, concat used to negotiate an unsupported
        # output matrix for zscale even when the theatrical context was trimmed.
        config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        edit = SCENES["halloween"](config)
        graph = patch_graph(Span(edit.cut, edit.cut, edit), letterbox_filter(config))
        movie = ("-f", "lavfi", "-i", "color=black:s=1920x1080:r=24000/1001")
        scene = ("-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=24000/1001,"
                 "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709")
        output = ("-frames:v", 2, "-pix_fmt", "yuv420p", "-colorspace", "bt709",
                  "-color_trc", "bt709", "-color_primaries", "bt709", "-f", "framemd5", "-")
        expected = ffmpeg(*scene, "-vf", letterbox_filter(config), *output)
        actual = ffmpeg(*movie, *scene, *movie, "-filter_complex", graph, "-map", "[picture]", *output)
        self.assertEqual(actual.splitlines()[-2:], expected.splitlines()[-2:])

    def test_every_preview_and_movie_patch(self):
        config = load_config(Path(__file__).resolve().parents[1] / "config.example.toml")
        for name, plan in SCENES.items():
            edit = plan(config)
            with patch.object(timeline, "resolve_frame_source", return_value=FrameSource(Path("input.mkv"))):
                _, preview = timeline.picture_graph(None, config, preview_window(edit))
            movie = patch_graph(Span(edit.cut - 1, edit.resume + 1, edit), letterbox_filter(config))
            for graph in (preview, movie):
                with self.subTest(scene=name):
                    self.assertEqual(graph.count("zscale=w=1950:h=800:filter=spline36"), 1)
                    self.assertIn("crop=1920:800:14:0,pad=1920:1080:0:140:black,setsar=1[letterboxed]", graph)
                    if edit.overlap:
                        self.assertIn("[letterboxed]split[incoming][rest]", graph)
