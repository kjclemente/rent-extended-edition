from fractions import Fraction
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from rent_render import audio
from rent_shared.audio_source import AudioSource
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

