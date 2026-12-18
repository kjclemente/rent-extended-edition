"""Offline graph data and file safety."""

import argparse
import subprocess
import sys
from contextlib import redirect_stdout
from fractions import Fraction
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rent_tools.inspect_audio import print_levels
from rent_tools.inspection_graph import graph_path, write_graph
from tests.project_fixture import install_scripts


class GraphTests(unittest.TestCase):
    def test_silence_and_short_last_window(self):
        rows = []
        with redirect_stdout(StringIO()):
            print_levels([0.0, 0.0, 1.0], 1, 20, Fraction(1, 2), 2000, 1, rows)
        self.assertEqual(rows, [("00:00:00.510000", 20, None, None),
                                ("00:00:00.511000", 22, 0.0, 0.0)])
        with TemporaryDirectory() as tmp:
            path = graph_path(str(Path(tmp) / "audio.html"))
            write_graph(path, "</script>", rows)
            html = path.read_text(encoding="utf-8")
            self.assertIn('20,null,null', html)
            self.assertNotIn('"source":"</script>', html)
            with self.assertRaises(argparse.ArgumentTypeError):
                graph_path(str(path))

    def test_default_names_repeat_and_table_only(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            inputs = install_scripts(root)
            tool = root / "rent_tools.py"
            reports = root / "Analysis Reports"
            (root / "config.toml").write_text('[inputs]\ndeleted_scenes = "clip.mkv"\n', encoding="utf-8")
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=s=64x64:r=24000/1001",
                            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "1",
                            "-c:v", "ffv1", "-c:a", "pcm_s16le", "clip.mkv"], cwd=inputs, check=True)
            for kind, start in (("audio", "00:00:00"), ("fade", "0")):
                cmd = [sys.executable, str(tool), "inspect-" + kind, start, "--source", "deleted"]
                name = kind.title() + " Report"
                for options in ([], ["--output"], ["--output"], ["--output", kind + ".html"]):
                    result = subprocess.run(cmd + options, cwd=root.parent, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn("clip.mkv", result.stdout)
                    if not options:
                        self.assertFalse((reports / (name + ".html")).exists())
                self.assertTrue((reports / (name + ".html")).exists())
                self.assertTrue((reports / (name + " (2).html")).exists())
                self.assertFalse((reports / (name + " (3).html")).exists())
                self.assertTrue((reports / (kind + ".html")).exists())

    def test_protected_paths(self):
        for path in ("report.mkv", str(Path(__file__).resolve().parents[1] / "Input Files" / "graph.html")):
            with self.assertRaises(argparse.ArgumentTypeError):
                graph_path(path)
