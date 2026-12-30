"""Synthetic, nonmusical fixtures for song-section clip export."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
import wave

import numpy as np

from stemulate.cli import main
from stemulate.domain import Note
from stemulate.midi import write_midi
from stemulate.sections import export_sections
from test_core import decode_midi


RATE = 8000
BAR = 2 * RATE  # 120 BPM, 4/4


def write_wav(path, samples, rate=RATE):
    samples = np.asarray(samples, dtype="<i2")
    channels = 1 if samples.ndim == 1 else samples.shape[1]
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())


def read_wav(path):
    with wave.open(str(path), "rb") as wav:
        return wav.getparams(), wav.readframes(wav.getnframes())


def events(root, instrument, notes):
    with (root / "events" / f"{instrument}.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["start", "end", "pitch", "velocity"])
        writer.writerows(notes)


class SectionExport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "Song"
        (self.root / "stems").mkdir(parents=True)
        (self.root / "events").mkdir()
        (self.root / "manifest.json").write_text(json.dumps({"bpm": 120, "tracks": {"bass": {}, "drums": {}}}))
        # Deliberately include partial final bar and stereo/mono stems.
        frames = 4 * BAR + 137
        signal = np.arange(frames, dtype=np.int32) % 15000
        write_wav(self.root / "stems" / "bass.wav", np.column_stack((signal, -signal)))
        write_wav(self.root / "stems" / "drums.wav", signal)
        write_wav(self.root / "stems" / "vocals.wav", np.zeros(frames))
        events(self.root, "bass", [(1.5, 2.5, 41, 93), (2, 2.7, 44, 75), (3.9, 4.3, 45, 80)])
        events(self.root, "drums", [(1.9, 2.2, 36, 90), (2, 2.2, 38, 80)])

    def test_manual_sample_exact_audio_and_midi(self):
        markers = self.root / "markers.json"
        markers.write_text(json.dumps([
            {"name": "Intro", "start_bar": 1},
            {"name": "Verse / A", "start_seconds": 2},
            {"name": "../Outro", "start_bar": 3},
        ]))
        output = export_sections(self.root, markers=markers)
        manifest = json.loads((output / "arrangement.json").read_text())
        parts = manifest["sections"]
        self.assertEqual(manifest["method"], "manual")
        self.assertEqual([p["start_frame"] for p in parts], [0, BAR, 2 * BAR])
        self.assertEqual(parts[-1]["end_frame"], 4 * BAR + 137)
        for name in ("bass", "drums", "vocals"):
            original_params, original = read_wav(self.root / "stems" / f"{name}.wav")
            joined = b""
            for section in parts:
                clip = section["clips"][name]
                path = output / clip["audio"]
                self.assertTrue(path.resolve().is_relative_to(output))
                params, data = read_wav(path)
                self.assertEqual(params.nchannels, original_params.nchannels)
                self.assertEqual(params.framerate, RATE)
                self.assertEqual(params.nframes, section["end_frame"] - section["start_frame"])
                joined += data
                if name == "vocals":
                    self.assertNotIn("midi", clip)
            self.assertEqual(joined, original)
        bass1 = decode_midi(output / parts[0]["clips"]["bass"]["midi"])[1]
        bass2 = decode_midi(output / parts[1]["clips"]["bass"]["midi"])[1]
        drums2 = decode_midi(output / parts[1]["clips"]["drums"]["midi"])[1]
        self.assertIn((1440, 0x90, 41, 93), bass1)
        self.assertIn((1920, 0x80, 41, 0), bass1)
        self.assertIn((0, 0x90, 41, 93), bass2)
        self.assertIn((0, 0x90, 44, 75), bass2)
        self.assertIn((1920, 0x80, 45, 0), bass2)
        self.assertIn((0, 0x99, 38, 80), drums2)
        self.assertNotIn((0, 0x99, 36, 90), drums2)
        self.assertEqual(bass2[-1], (1920, 255, 47, b""))
        with self.assertRaises(FileExistsError):
            export_sections(self.root, markers=markers)

    def test_fixed_bars_partial_tail_and_cli(self):
        target = self.root / "fixed"
        self.assertEqual(main(["sections", str(self.root), "--bars-per-clip", "2", "--output", str(target)]), 0)
        info = json.loads((target / "arrangement.json").read_text())
        self.assertEqual(info["method"], "fixed-bars")
        self.assertEqual([s["end_frame"] - s["start_frame"] for s in info["sections"]], [2 * BAR, 2 * BAR, 137])

    def test_misaligned_input_and_invalid_markers_leave_no_output(self):
        markers = self.root / "bad.json"
        markers.write_text('[{"name":"Intro","start_bar":2}]')
        with self.assertRaisesRegex(ValueError, "first marker"):
            export_sections(self.root, markers=markers)
        self.assertFalse((self.root / "section-clips").exists())
        write_wav(self.root / "stems" / "vocals.wav", np.zeros(BAR))
        with self.assertRaisesRegex(ValueError, "share sample rate and frame count"):
            export_sections(self.root)
        self.assertFalse((self.root / "section-clips").exists())

    def test_missing_event_file_and_truncated_audio_leave_no_output(self):
        (self.root / "events" / "bass.csv").unlink()
        with self.assertRaisesRegex(ValueError, "Missing event CSV"):
            export_sections(self.root)
        events(self.root, "bass", [])
        path = self.root / "stems" / "bass.wav"
        path.write_bytes(path.read_bytes()[:-100])
        with self.assertRaisesRegex(ValueError, "truncated"):
            export_sections(self.root, bars_per_clip=1)
        self.assertFalse((self.root / "section-clips").exists())
        self.assertEqual(list(self.root.glob(".stemulate-sections-*")), [])

    def test_energy_contrast_finds_large_change(self):
        folder = Path(self.temp.name) / "raw-stems"
        folder.mkdir()
        # 16 bars, abrupt energy change after bar eight.
        data = np.concatenate([np.full(8 * BAR, 50), np.full(8 * BAR, 15000)])
        write_wav(folder / "bass.wav", data)
        output = export_sections(folder, bpm=120)
        manifest = json.loads((output / "arrangement.json").read_text())
        self.assertEqual(manifest["method"], "energy-contrast")
        self.assertEqual([s["start_frame"] for s in manifest["sections"]], [0, 8 * BAR])
        self.assertNotIn("midi", manifest["sections"][0]["clips"]["bass"])
        # Exported suggestions round-trip as editable manual markers.
        revised = export_sections(folder, bpm=120, markers=output / "markers.json", output=folder / "revised")
        self.assertEqual(json.loads((revised / "arrangement.json").read_text())["sections"], manifest["sections"])

    def test_silence_long_gap_fallback(self):
        folder = Path(self.temp.name) / "silent"
        folder.mkdir()
        write_wav(folder / "drums.wav", np.zeros(35 * BAR))
        output = export_sections(folder, bpm=120)
        parts = json.loads((output / "arrangement.json").read_text())["sections"]
        self.assertTrue(all(p["end_frame"] - p["start_frame"] <= 16 * BAR for p in parts))
        self.assertEqual(parts[-1]["end_frame"], 35 * BAR)

    def test_midi_duration_preserves_silence_and_bounds(self):
        dest = self.root / "bounded.mid"
        write_midi(dest, {"bass": [Note(0, 3, 40, 100), Note(2, 3, 44, 100)]},
                   120, duration_seconds=2)
        conductor, track = decode_midi(dest)
        self.assertEqual(conductor[-1][0], 1920)
        self.assertIn((1920, 0x80, 40, 0), track)
        self.assertNotIn((1920, 0x90, 44, 100), track)
        self.assertEqual(track[-1][0], 1920)
        write_midi(dest, {"bass": []}, 120, duration_seconds=2)
        self.assertEqual(decode_midi(dest)[1][-1][0], 1920)


if __name__ == "__main__":
    unittest.main()
