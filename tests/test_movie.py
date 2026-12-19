from array import array
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from rent_render.letterbox import letterbox_filter
from rent_render.movie import compatibility_track_enabled, movie_windows, verify_movie
from rent_render.smart_video import Span, mux_movie, patch_graph, smart_plan, verify_joins
from rent_shared.ffmpeg import ffmpeg
from rent_shared.config import load_config
from rent_shared.media_probe import audio_streams, probe_streams, video_streams
from tests.project_fixture import install_scripts


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = """
[inputs]
theatrical_movie = "movie proxy.mkv"
theatrical_audio_track = 1
deleted_scenes = "deleted.mkv"

[video]
theatrical_letterbox_height = 0
deleted_letterbox_height = 0

[deleted_video.goodbye_love]
enable_facial_antialiasing = false

[clips]
enabled = true

[deleted_audio]
cutoff_hz = 15300

[edits.my_cat_fell]
theatrical_insert_frame = 5
start_frame = 1
end_frame = 4

[edits.halloween]
theatrical_insert_frame = 25
start_frame = 26
end_frame = 29

[edits.goodbye_love]
theatrical_end_frame = 31
theatrical_resume_frame = 42
theatrical_audio_end_timestamp = "00:00:01.384167"
theatrical_audio_resume_timestamp = "00:00:01.634167"
start_frame = 31
end_frame = 85

[edits.she_still_loves_you]
theatrical_reference_frame = 306
start_frame = 87
end_frame = 211

[edits.alternate_ending]
theatrical_insert_frame = 208
theatrical_resume_frame = 220
theatrical_audio_handoff_timestamp = "00:00:08.434167"
theatrical_audio_resume_timestamp = "00:00:09.134167"
video_start_frame = 225
video_end_frame = 234
"""


class MovieTests(unittest.TestCase):
    def test_full_length_picture(self):
        config = load_config(ROOT / "config.example.toml")
        # The tiny timing fixture below has no letterbox bars.
        config["video"].update(theatrical_letterbox_height=0, deleted_letterbox_height=0)
        windows = movie_windows(config, 194256, 17352)
        # A subset of the IDRs found in the theatrical file, around each edit.
        points = [144606, 144607, 144647, 159581, 159600, 159640, 163175, 163215, 163255, 170292, 170368,
                  170408, 170448, 182641, 182681, 185225, 185265]
        def packets(path, start, *, idr_only):
            return iter(points if idr_only else [start - 4])

        with patch("rent_render.smart_video.packet_frames", side_effect=packets):
            spans = smart_plan(None, windows, 194256)
        self.assertEqual(sum(s.frames for s in spans if not s.edit), 191396)
        self.assertEqual([s.frames for s in spans if s.edit], [857, 2133, 8292, 1648, 2698])
        # Exercise the production patch filters at the real lengths with tiny frames.
        white = ("-f", "lavfi", "-i", "color=white:s=16x16:r=24000/1001")
        red = ("-f", "lavfi", "-i", "color=red:s=16x16:r=24000/1001")
        y = bytearray()
        for span in spans:
            if not span.edit:
                y.extend(bytes([235]) * span.frames)
                continue
            graph = patch_graph(span, letterbox_filter(config)) + ";[picture]crop=2:2[pixels]"
            raw = ffmpeg(*white, *red, *white, "-filter_complex", graph, "-map", "[pixels]",
                         "-fps_mode", "passthrough", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-")
            self.assertEqual(len(raw), span.frames * 6)
            y.extend(raw[::6])
        self.assertEqual(len(y), 207024)
        self.assertEqual(y[144606:145465], bytes([235] + [81] * 857 + [235]))
        self.assertEqual(y[160456:162591], bytes([235] + [81] * 2133 + [235]))
        self.assertEqual(y[166172:166244], bytes([16]) * 72)
        self.assertEqual(y[174337:174457], bytes([16]) * 120)
        self.assertEqual(y[174457], 235)
        self.assertTrue(all(81 < level < 235 for level in y[181498:181570]))
        self.assertEqual(y[195335:197935], bytes([81]) * 2600)
        self.assertEqual(y[197935:198007], bytes([16]) * 72)
        self.assertEqual(y[198007:], bytes([235]) * (194256 - 185239))

    def test_join_mismatch_is_an_error(self):
        # A continuous decode must agree with both sides even for short spans.
        parts = [(Span(0, 2), "first"), (Span(12, 13), "second")]
        with patch("rent_render.smart_video.frame_hashes", side_effect=[
            [b"a", b"b"], [b"c"], [b"a", b"b", b"wrong"],
        ]) as hashes:
            with self.assertRaisesRegex(ValueError, "join at output frame 2"):
                verify_joins("final", "source", parts)
            hashes.assert_called_with("final", 0, 3)

    def test_missing_restart_point_is_an_error(self):
        config = load_config(ROOT / "config.example.toml")
        windows = movie_windows(config, 194256, 17352)
        with patch("rent_render.smart_video.idr_frames", return_value=[159581]):
            with self.assertRaisesRegex(ValueError, "No safe H.264"):
                smart_plan(None, windows, 194256)

    def test_project_timeline(self):
        config = load_config(ROOT / "config.example.toml")
        windows = movie_windows(config, 194256, 17352)
        self.assertEqual([w.edit.added_frames for w in windows], [857, 2133, 8212, 1492, 74])
        self.assertEqual(windows[-1].first_frame, 181712)
        for frames, deleted in [(185239, 17352), (194256, 17214)]:
            with self.assertRaisesRegex(ValueError, "beyond"):
                movie_windows(config, frames, deleted)
        config["edits"]["halloween"]["theatrical_insert_frame"] = 163182
        with self.assertRaisesRegex(ValueError, "overlaps"):
            movie_windows(config, 194256, 17352)

    def test_compatibility_setting(self):
        self.assertTrue(compatibility_track_enabled({}))
        self.assertFalse(compatibility_track_enabled({"movie": {"include_compatibility_track": False}}))
        for invalid in ("false", 1, None):
            with self.assertRaises(ValueError):
                compatibility_track_enabled({"movie": {"include_compatibility_track": invalid}})

    def test_movie_audio_tracks_and_timing(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "video.ffconcat"
            manifest.write_text("ffconcat version 1.0\nfile video.mkv\n", encoding="ascii")
            ffmpeg("-f", "lavfi", "-i", "color=s=64x64:r=24000/1001", "-frames:v", 24,
                   "-c:v", "libx264", root / "video.mkv")
            soundtrack = root / "audio.flac"
            ffmpeg("-f", "lavfi", "-i", r"aevalsrc=0.8*eq(n\,4800)|0.01|0.02|0.03|0.04|0.05:s=48000:c=5.1:d=1.001",
                   "-c:a", "flac", "-sample_fmt", "s32", soundtrack)
            for enabled in (False, True):
                output = root / f"output-{enabled}.mkv"
                mux_movie(manifest, soundtrack, output, enabled)
                verify_movie(output, 24, "5.1", enabled)
                digest = ("-map", "0:a:0", "-c:a", "pcm_s24le", "-f", "md5", "-")
                self.assertEqual(ffmpeg("-i", soundtrack, *digest), ffmpeg("-i", output, *digest))
                for index in range(2 if enabled else 1):
                    pcm = array("f", ffmpeg("-i", output, "-map", f"0:a:{index}",
                                            "-af", "pan=mono|c0=c0", "-f", "f32le", "-"))
                    self.assertEqual(len(pcm), 48048)
                    self.assertEqual(pcm.index(max(pcm)), 4800)

    def test_complete_movie(self):
        with TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / "config.toml"
            inputs = install_scripts(directory)
            config.write_text(FIXTURE, encoding="utf-8")
            (directory / "Theatrical Clips").mkdir()
            (directory / "Audio Cache").mkdir()
            (directory / "Audio Cache/Theatrical Audio.pcm").write_bytes(b"invalid cache")
            for name, color, signal in [("movie proxy", "blue", "0.25|0|0|0|0|0:c=5.1(side)"),
                                        ("deleted", "white", "0.1|0.1:c=stereo")]:
                ffmpeg("-f", "lavfi", "-i", f"color={color}:s=1920x1080:r=24000/1001:d=9.84",
                       "-f", "lavfi", "-i", f"aevalsrc={signal}:s=48000:d=9.85",
                       "-c:v", "libx264", "-preset", "ultrafast", "-g", 5, "-bf", 2, "-x264-params", "b-pyramid=none", "-c:a", "flac", inputs / f"{name}.mkv")
            output = directory / "Rent (2005) - Extended Edition.mkv"
            command = [sys.executable, str(directory / "create_rent_extended.py"), "--movie"]
            result = subprocess.run(command, cwd=directory, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("copy 51 frames, encode 594 frames", result.stdout)
            self.assertNotIn("Warning:", result.stderr)
            verify_movie(output, 236 + 4 + 4 + 237 + 94 + 70, "5.1(side)")
            self.assertEqual(video_streams(probe_streams(output))[0]["codec_name"], "h264")
            tracks = audio_streams(probe_streams(output))
            self.assertEqual([t["codec_name"] for t in tracks], ["pcm_s24le", "ac3"])
            self.assertEqual([t["disposition"]["default"] for t in tracks], [1, 0])
            self.assertEqual(tracks[1]["bit_rate"], "640000")
            with self.assertRaisesRegex(ValueError, "Final video frame count"):
                verify_movie(output, 646, "5.1(side)")
            with patch("rent_render.movie.run_ffprobe", return_value=subprocess.CompletedProcess(
                    [], 0, stdout="1,2002\n", stderr="")):
                with self.assertRaisesRegex(ValueError, "Final decoded audio length"):
                    verify_movie(output, 645, "5.1(side)")

            def slice_hashes(path):
                # Compare compressed slice bytes, ignoring repeated parameter sets.
                data = ffmpeg("-i", path, "-map", "0:V:0", "-c:v", "copy", "-bsf:v",
                              "filter_units=pass_types=1|5", "-f", "framehash", "-")
                return [line.split(b",")[5].strip() for line in data.splitlines() if not line.startswith(b"#")]

            original = slice_hashes(inputs / "movie proxy.mkv")
            joined = slice_hashes(output)
            self.assertEqual(len(joined), 645)
            self.assertEqual(joined[:5], original[:5])
            self.assertEqual(joined[9:29], original[5:25])
            self.assertEqual(joined[33:38], original[25:30])
            self.assertEqual(joined[-16:], original[220:])
            values = ffmpeg("-i", output, "-vf", "crop=2:2", "-pix_fmt", "yuv420p", "-f", "rawvideo", "-")[::6]
            self.assertEqual(values[:5], values[-5:])
            self.assertGreater(values[5], values[4])
            self.assertEqual(values[9], values[0])
            self.assertEqual(values[40:112], bytes([16]) * 72)
            self.assertEqual(values[-88:-16], bytes([16]) * 72)
            samples = array("f", ffmpeg("-i", output, "-map", "0:a:0", "-af", "pan=mono|c0=c0",
                                        "-f", "f32le", "-"))
            # My Cat Fell continues over the returning blue picture.
            self.assertAlmostEqual(samples[9 * 2002 + 10560], 0.0363604 * 10 ** 0.1, places=4)
            self.assertEqual(samples[9 * 2002 + 32160], 0.25)
            self.assertEqual(samples[29 * 2002 - 240], 0.25)
            for cut in (29 * 2002, 33 * 2002):
                self.assertEqual(samples[cut - 1], 0)
                self.assertEqual(samples[cut], 0)
            self.assertAlmostEqual(samples[29 * 2002 + 239], 0.0363604 * 10 ** 0.1, places=4)
            self.assertEqual(samples[33 * 2002 + 239], 0.25)
            self.assertEqual(samples[28 * 2002 + 26400], 0)
            self.assertEqual(samples[28 * 2002 + 26401], 0)
            # The fixture has a constant theatrical left channel and no center.
            # Subtract the identical deleted front contribution from the right.
            right = array("f", ffmpeg("-i", output, "-map", "0:a:0", "-af", "pan=mono|c0=c1",
                                      "-f", "f32le", "-"))
            stop = 291 * 2002 + 141008
            for i, level in [(stop - 240, 0.25), (stop - 1, 0), (stop + 500, 0)]:
                self.assertAlmostEqual(samples[i] - right[i], level, places=5)
            self.assertAlmostEqual(samples[stop - 120] - right[stop - 120], 0.125, delta=0.001)
            siren = (291 + 125 + 72 + 6) * 2002
            self.assertEqual(samples[siren], 0)
            self.assertAlmostEqual(samples[siren + 18 * 2002], 0.125, places=4)
            self.assertEqual(samples[siren + 36 * 2002], 0.25)
            self.assertEqual(samples[-1], 0.25)
            self.assertFalse(list(directory.glob(".rent-movie-*")))
            result = subprocess.run(command, cwd=directory, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("already exists", result.stderr)
