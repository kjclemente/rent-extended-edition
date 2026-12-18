"""Command defaults, overrides, and reuse of optional prepared media."""

from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import create_rent_extended as render
from rent_render.scene_media import destination
from rent_shared.audio_source import AudioSource, audio_cache_directory
from rent_shared.clips import clip_settings
from rent_shared.config import publish_file, resolve_input_path
from rent_shared.ffmpeg import ffmpeg
from tests.project_fixture import install_scripts


class ProjectPathTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = self.root / "config.toml"

    def test_inputs_and_overrides(self):
        inputs = self.root / "Input Files"
        inputs.mkdir()
        movie = inputs / "movie.mkv"
        movie.touch()
        other = self.root / "external.mkv"
        other.touch()
        for value, expected in [("movie.mkv", movie), (str(other), other)]:
            config = {"inputs": {"theatrical_movie": value}}
            self.assertEqual(resolve_input_path(config, self.config, "theatrical_movie"), expected)
        with self.assertRaises(ValueError):
            resolve_input_path({"inputs": {"theatrical_movie": "Input Files/movie.mkv"}},
                               self.config, "theatrical_movie")
        with self.assertRaises(ValueError):
            audio_cache_directory(self.config, {"audio_cache": {"path": "old.cache"}})
        self.assertEqual(clip_settings({}, self.config), (True, self.root / "Theatrical Clips"))
        self.assertEqual(audio_cache_directory(self.config, {}), self.root / "Audio Cache")
        for value in ("custom", str(self.root / "elsewhere")):
            config = {"clips": {"directory": value}, "audio_cache": {"directory": value}}
            with self.assertRaisesRegex(ValueError, r"only enabled in \[clips\]"):
                clip_settings(config, self.config)
            with self.assertRaisesRegex(ValueError, r"only enabled in \[audio_cache\]"):
                audio_cache_directory(self.config, config)
        with self.assertRaisesRegex(ValueError, "audio_cache.enabled"):
            audio_cache_directory(self.config, {"audio_cache": {"enabled": "false"}})

    def test_raw_cache_seek_and_track_validation(self):
        media = self.root / "source.wav"
        ffmpeg("-f", "lavfi", "-i", "aevalsrc=n/1024|-n/1024:s=48000:d=0.01",
               "-c:a", "pcm_f64le", media)
        for fmt in ("f32le", "f64le"):
            directory = self.root / fmt / "Custom"
            source = AudioSource(media, 1, 0, 2, 48000, Fraction(0), directory, fmt)
            self.assertEqual(source.prepare_cache(), 480)
            self.assertEqual(source.read_cached_samples(57, 64), source.decode_samples(57, 64))
            self.assertEqual(source.read_cached_samples(479, 500), source.decode_samples(479, 500))
            self.assertFalse(source.read_cached_samples(480, 481))
            wrong = AudioSource(media, 2, 0, 2, 48000, Fraction(0), directory, fmt)
            with self.assertRaisesRegex(ValueError, "does not match"):
                wrong.validate_cache()

    def test_render_commands(self):
        cases = [
            ("--movie", "render_movie", "Rent (2005) - Extended Edition.mkv"),
            ("--preview halloween", "render_preview", "Previews/Halloween.mkv"),
            ("--preview goodbye-love", "render_preview", "Previews/Goodbye Love.mkv"),
            ("--preview she-still-loves-you", "render_preview", "Previews/She Still Loves You.mkv"),
            ("--preview alternate-ending", "render_preview", "Previews/Alternate Ending.mkv"),
        ]
        for command, handler, name in cases:
            with self.subTest(command=command), patch.object(render, "CONFIG_PATH", self.config), \
                    patch.object(render, handler) as run:
                def selected(*options):
                    with patch.object(sys, "argv", ["render", *command.split(), *options]):
                        self.assertEqual(render.main(), 0)
                    return run.call_args.args[1]

                expected = self.root / name
                self.assertEqual(selected(), expected)
                expected.parent.mkdir(exist_ok=True)
                expected.touch()
                if command == "--movie":
                    with self.assertRaisesRegex(ValueError, "already exists"):
                        destination(selected(), ".mkv")
                else:
                    self.assertEqual(selected(), expected.with_stem(expected.stem + " (2)"))
                self.assertEqual(selected("--output", expected.name), expected)
                custom = self.root / "another folder" / expected.name
                self.assertEqual(selected("--output", str(custom)), custom)

    def test_destination_created_during_render(self):
        staging = self.root / "new.mkv"
        output = self.root / "existing.mkv"
        staging.write_bytes(b"new")
        output.write_bytes(b"original")
        with self.assertRaises(FileExistsError):
            publish_file(staging, output)
        self.assertEqual(output.read_bytes(), b"original")

    def tool(self, *args, status=0):
        result = subprocess.run([sys.executable, str(self.root / "rent_tools.py"), *args],
                                cwd=self.root.parent, text=True, capture_output=True)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_preparation_and_fallback(self):
        inputs = install_scripts(self.root)
        movie = inputs / "movie.mkv"
        ffmpeg("-f", "lavfi", "-i", "color=s=64x64:r=24000/1001", "-f", "lavfi", "-i",
               "aevalsrc=0.25|0|0|0|0|0:s=48000:c=5.1", "-t", "1", "-c:v", "ffv1", "-c:a", "pcm_s16le", movie)
        base = '[inputs]\ntheatrical_movie = "movie.mkv"\ntheatrical_audio_track = 1\n'
        self.config.write_text(base)
        inspect = [("inspect-audio", "00:00:00"), ("inspect-fade", "0")]
        for args in inspect:
            self.assertIn("Scanning", self.tool(*args))
        self.config.write_text(base + "[clips]\nenabled = false\n[audio_cache]\nenabled = false\n")
        self.tool("split-clips", "--output-dir", "other", status=2)
        prepared = {
            "cache-audio": self.root / "Audio Cache/Theatrical Audio.pcm",
            "split-clips": self.root / "Theatrical Clips/clip-000000.mkv",
        }
        for command, path in prepared.items():
            self.tool(command)
            modified = path.stat().st_mtime_ns
            self.assertIn("Skipping", self.tool(command))
            self.assertEqual(modified, path.stat().st_mtime_ns)
        manifest = self.root / "Audio Cache/manifest.json"
        cache = prepared["cache-audio"]
        data = json.loads(manifest.read_text(encoding="utf-8"))
        self.assertEqual(data["cache_file"], cache.name)
        self.assertEqual(data["samples_per_channel"], 48000)
        self.assertEqual(data["channels"], 6)
        self.assertEqual(data["format"], "f32le")
        self.assertEqual(cache.read_bytes(), ffmpeg("-i", movie, "-map", "0:a", "-f", "f32le", "-"))
        self.assertEqual(set(cache.parent.iterdir()), {cache, manifest})
        for args in inspect:
            self.assertIn("Scanning", self.tool(*args))
        self.config.write_text(base)
        self.assertIn("Reading", self.tool(*inspect[0]))
        self.assertNotIn("Scanning", self.tool(*inspect[1]))
        for (command, path), args in zip(prepared.items(), inspect):
            manifest = path.parent / "manifest.json"
            original = manifest.read_bytes()
            manifest.unlink()
            self.assertIn("Warning:", self.tool(command, status=1))
            self.assertIn("Warning:", self.tool(*args))
            self.assertFalse(manifest.exists())
            manifest.write_bytes(b"{}")
            self.assertIn("Warning:", self.tool(command, status=1))
            self.assertEqual(manifest.read_bytes(), b"{}")
            manifest.write_bytes(original)
        other = inputs / "other.mkv"
        other.write_bytes(movie.read_bytes())
        self.config.write_text(base.replace("movie.mkv", "other.mkv"))
        for command in prepared:
            self.assertIn("Warning:", self.tool(command, status=1))
        for args in inspect:
            self.assertIn("Warning:", self.tool(*args))
        self.config.write_text(base)
        for command, path in prepared.items():
            path.write_bytes(b"broken")
            self.assertIn("Warning:", self.tool(command, status=1))
            self.assertEqual(path.read_bytes(), b"broken")
        for args in inspect:
            self.assertIn("Warning:", self.tool(*args))
