from array import array
from dataclasses import replace
from fractions import Fraction
from io import BytesIO
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from rent_render import audio
from rent_render.edits import AudioHandoff, CutToBlack, Window
from rent_render.movie import movie_scenes
from rent_render.preview import write_preview_audio
from rent_render.timeline import write_audio
from rent_shared.audio_source import AudioSource
from rent_shared.config import PROJECT_ROOT, load_config
from rent_shared.input_validation import ValidatedInputs


class RenderAudioTests(unittest.TestCase):
    def setUp(self):
        self.config_path = Path("config.toml").resolve()
        video = dict(start_time="0")
        self.inputs = ValidatedInputs(
            Path("movie.mkv"), Path("deleted.mkv"), 1, video, video,
            dict(index=1, channels=6, channel_layout="5.1(side)", sample_rate="48000", start_time="0"),
            dict(index=1, channels=2, sample_rate="48000", start_time="0.01"),
        )

    @patch.object(audio, "measure_upmix_gain", return_value=2.0)
    def test_render_audio_uses_embedded_stereo_and_preserves_alignment(self, measure):
        config = {"deleted_audio": {"cutoff_hz": 15300}}
        resolved = audio.resolve_audio(self.config_path, config, self.inputs)
        self.assertEqual(resolved.deleted.media_path, self.inputs.deleted_scenes.resolve())
        self.assertEqual(resolved.deleted.offset, Fraction(1, 100))
        self.assertEqual(resolved.deleted.stream_index, 1)
        self.assertEqual(resolved.layout, "5.1(side)")
        self.assertEqual(resolved.cutoff, 15300)
        self.assertEqual(resolved.gain_db, 2.0)
        self.assertEqual(resolved.movie.cache_directory, self.config_path.parent / "Audio Cache")
        measure.assert_called_once_with(resolved.deleted, "5.1(side)", 15300)

    def test_cached_and_decoded_scene_audio_are_identical(self):
        config = load_config(PROJECT_ROOT / "config.example.toml")
        config["deleted_video"]["goodbye_love"]["enable_facial_antialiasing"] = False
        n = audio.SAMPLES_PER_FRAME
        with TemporaryDirectory() as directory:
            path = Path(directory) / "movie.wav"
            audio.ffmpeg("-f", "lavfi", "-i", "aevalsrc=0.125|-0.25|0.375|0.5|-0.625|0.75:s=48000:c=5.1:d=1",
                         "-c:a", "pcm_s24le", path)
            source = AudioSource(path, 1, 0, 6, 48000, Fraction(0))
            direct = audio.read_surround(source, 3, 1, "5.1")
            cached = {}
            for fmt in ("f32le", "f64le"):
                prepared = replace(source, cache_directory=path.parent / fmt, cache_format=fmt)
                prepared.prepare_cache()
                with patch.object(audio, "ffmpeg", side_effect=AssertionError("Unexpected cache miss")):
                    cached[fmt] = audio.read_surround(prepared, 3, 1, "5.1")
                self.assertEqual(cached[fmt].typecode, "d")
                self.assertEqual(cached[fmt], direct)

        # Keep the configured transitions but shorten long passages for this fixture.
        for name, build in movie_scenes(config).items():
            edit = build(config)
            if name == "alternate-ending":
                edit = replace(edit, entrance=AudioHandoff((edit.cut - 2) * n, 480),
                               resume=edit.cut + 50, exit=CutToBlack((edit.cut + 45) * n))
            edit = replace(edit, end_frame=edit.start_frame + 143)
            window = Window(edit, edit.cut - 16, edit.resume + 60)

            def render(frame, writer=write_audio):
                stream = BytesIO()
                inputs = Mock(spec=audio.AudioInputs)
                inputs.theatrical.return_value = frame * (window.stop_frame - window.first_frame)
                inputs.scene.side_effect = lambda first, count: array("d", [0.03125]) * (count * n * 6)
                writer(inputs, window, stream)
                return stream.getvalue()

            expected = render(direct)
            with self.subTest(scene=name, preview=True):
                preview = render(direct, write_preview_audio)
                self.assertEqual(len(preview), len(expected))
                edge = 240 * audio.CHANNELS * 8
                self.assertTrue(preview[edge:-edge] == expected[edge:-edge])
                for channel in range(audio.CHANNELS):
                    start = array("d", preview[:edge])[channel::audio.CHANNELS]
                    end = array("d", preview[-edge:])[channel::audio.CHANNELS]
                    self.assertEqual(start[0], 0)
                    self.assertEqual(end[-1], 0)
                    self.assertEqual(start[-1], direct[channel])
                    self.assertEqual(end[0], direct[channel])
                    self.assertTrue(all(abs(x) < abs(y) for x, y in zip(start, start[1:])))
                    self.assertTrue(all(abs(x) > abs(y) for x, y in zip(end, end[1:])))
            self.assertEqual(len(expected), window.output_frames * n * 6 * 8)
            for fmt, frame in cached.items():
                with self.subTest(scene=name, cache=fmt):
                    self.assertTrue(render(frame) == expected)

    def test_upmix_peak_ceiling_and_center_matrix(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "stereo.wav"
            # A quiet passage followed by a loud one. The loudest center
            # sample determines the same gain for both passages.
            audio.ffmpeg("-f", "lavfi", "-i",
                         "aevalsrc=0.25+0.75*gte(n\\,2002)|0.25+0.75*gte(n\\,2002):s=48000:d=0.1",
                         "-c:a", "pcm_f64le", path)
            source = AudioSource(path, 1, 0, 2, 48000, Fraction(0))
            for layout in ("5.1", "5.1(side)"):
                gain = audio.measure_upmix_gain(source, layout, 0)
                self.assertAlmostEqual(gain, -0.1 - 20 * math.log10(0.9), places=5)
                samples = audio.read_surround(source, 0, 2, layout, 0, gain)
                self.assertAlmostEqual(20 * math.log10(max(samples)), -0.1, places=5)
                self.assertAlmostEqual(samples[2] * 4, samples[-4])
                self.assertEqual(list(samples[-3:]), [0, 0, 0])

