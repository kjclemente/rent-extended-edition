"""Contracts shared by the clip tools, renderer and inspection reports."""

from fractions import Fraction
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from rent_render.scene_media import destination
from rent_shared.clips import read_clip_boundaries
from rent_shared.ffmpeg import packet_times
from rent_shared.media_probe import file_signature, source_signature


class SharedMediaTests(unittest.TestCase):
    def test_packet_times_use_presentation_order_field(self):
        data = b"#tb 0: 1/24000\n0, -1001, 0, 1001, 42, 0x1234\n0, 0, 2002, 1001, 12, 0x5678\n"
        self.assertEqual(list(packet_times(data)), [0, Fraction(1001, 12000)])
        with self.assertRaisesRegex(ValueError, "time base"):
            list(packet_times(b"0, 0, 2002, 1001, 12, 0x5678"))

    def test_manifest_requires_current_fields(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            source = directory / "movie.mkv"
            source.touch()
            path = directory / "manifest.json"
            manifest = dict(source=source_signature(source), frame_count=5200)
            path.write_text(json.dumps(dict(manifest, frames_per_clip=1000)))
            with self.assertRaisesRegex(ValueError, "split-clips"):
                read_clip_boundaries(directory, source)
            path.write_text(json.dumps(dict(manifest, clip_start_frames=[0, 4353])))
            with self.assertRaisesRegex(ValueError, "Invalid clip manifest"):
                read_clip_boundaries(directory, source)
            clips = [directory / f"clip-{i:06d}.mkv" for i in range(2)]
            for clip in clips:
                clip.write_bytes(b"video")
            manifest.update(clip_start_frames=[0, 4353], files=[file_signature(clip) for clip in clips])
            path.write_text(json.dumps(manifest))
            self.assertEqual(read_clip_boundaries(directory, source), [0, 4353, 5200])
            path.write_text(json.dumps(dict(manifest, frames_per_clip=1000)))
            with self.assertRaisesRegex(ValueError, "Invalid clip manifest"):
                read_clip_boundaries(directory, source)

    def test_render_destination_protects_inputs(self):
        root = Path(__file__).resolve().parents[1]
        with self.assertRaisesRegex(ValueError, "outside Input Files"):
            destination(root / "tests" / ".." / "Input Files" / "new.mkv", ".mkv")
