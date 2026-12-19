"""Public command and configuration contracts."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from rent_render.movie import movie_windows
from rent_shared.config import load_config
from rent_shared.frame_timing import frame_to_seconds
from rent_tools.inspect_tones import scene_ranges


ROOT = Path(__file__).resolve().parents[1]


class ConfigurationTests(unittest.TestCase):
    def test_config_rejects_unknown_options(self):
        cases = (
            ("theatrical_movie", 'theatrical_movie = "movie.mkv"\n'),
            ("clips.directory", '[clips]\nenabled = true\ndirectory = "Clips"\n'),
            ("edits.alternate_ending.audio_start_timestamp",
             '[edits.alternate_ending]\nvideo_start_frame = 14615\naudio_start_timestamp = "00:09:30.000"\n'),
        )
        with TemporaryDirectory() as temp:
            path = Path(temp) / "config.toml"
            for key, contents in cases:
                with self.subTest(key=key):
                    path.write_text(contents, encoding="utf-8")
                    with self.assertRaises(ValueError) as error:
                        load_config(path)
                    self.assertEqual(str(error.exception), f"Unknown config options: {key}.")

    def test_source_offsets_shift_picture_and_audio_on_their_own_clocks(self):
        config = load_config(ROOT / "config.example.toml")
        before = [window.edit for window in movie_windows(config, 194256, 17352)]
        before_ranges = scene_ranges(config)

        config["offsets"] = {"theatrical_frames": 1, "deleted_frames": -3}
        after = [window.edit for window in movie_windows(config, 194256, 17352)]
        for original, shifted in zip(before, after):
            self.assertEqual(shifted.cut - original.cut, 1)
            self.assertEqual(shifted.resume - original.resume, 1)
            self.assertEqual(shifted.start_frame - original.start_frame, -3)
            self.assertEqual(shifted.end_frame - original.end_frame, -3)
            self.assertEqual(shifted.added_frames, original.added_frames)
            self.assertEqual(shifted.deleted_audio_start_sample - original.deleted_audio_start_sample, -6006)
        self.assertEqual(after[2].entrance.audio_end_sample - before[2].entrance.audio_end_sample, 2002)
        for index in (0, 4):
            self.assertEqual(after[index].entrance.first_sample - before[index].entrance.first_sample, 2002)
        for index in (2, 4):
            self.assertEqual(after[index].exit.audio_resume_sample - before[index].exit.audio_resume_sample, 2002)
        for original, shifted in zip(before_ranges, scene_ranges(config)):
            for index in (1, 2):
                self.assertAlmostEqual(shifted[index] - original[index], float(frame_to_seconds(-3)))

    def test_source_offsets_reject_invalid_values_and_negative_frames(self):
        config = load_config(ROOT / "config.example.toml")
        for offsets, message in (({"theatrical_frames": True}, "theatrical_frames must"),
                                 ({"deleted_frames": 0.5}, "deleted_frames must"),
                                 ({"deleted_frames": -1504}, "before frame zero")):
            with self.subTest(offsets=offsets), self.assertRaisesRegex(ValueError, message):
                config["offsets"] = offsets
                movie_windows(config, 194256, 17352)

    def test_no_config_override(self):
        for command in (["create_rent_extended.py", "--movie", "--output", "unused.mkv"], ["rent_tools.py", "validate-inputs"]):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, *command, "--config", "other.toml"],
                                        cwd=ROOT, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2)
                self.assertIn("unrecognized arguments: --config", result.stderr)

    def test_plan_is_not_a_command(self):
        result = subprocess.run([sys.executable, "create_rent_extended.py", "--help"],
                                cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertNotIn("--plan", result.stdout)
        self.assertIn("--movie", result.stdout)

    def test_audio_cache_remains_available_without_audio_staging(self):
        render_help = subprocess.run([sys.executable, "create_rent_extended.py", "--help"], cwd=ROOT,
                                     capture_output=True, text=True, check=True).stdout
        for option in ("--stage", "--prepared-stereo", "--filtered-stereo", "--upmixed-audio"):
            self.assertNotIn(option, render_help)
        tools_help = subprocess.run([sys.executable, "rent_tools.py", "--help"], cwd=ROOT,
                                    capture_output=True, text=True, check=True).stdout
        self.assertIn("cache-audio", tools_help)
        self.assertNotIn("filter-deleted-audio", tools_help)

    def test_tone_report_requires_renderer_handoff(self):
        config = load_config(ROOT / "config.example.toml")
        self.assertEqual(len(scene_ranges(config)), 5)
        ending = config["edits"]["alternate_ending"]
        ending["audio_start_timestamp"] = "00:09:30.000"
        del ending["theatrical_audio_handoff_timestamp"]
        with self.assertRaisesRegex(ValueError, "theatrical_audio_handoff_timestamp"):
            scene_ranges(config)
