import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import wave

import numpy as np
from stemscribe.domain import Note, Config, GUITAR, BASS
from stemscribe.midi import vlq, write_midi
from stemscribe.models import drum_mapping, estimate_drums, adapter_drums
from stemscribe.pipeline import discover, transcribe, export_groovee
from stemscribe.tab import place, export_tab

def silence(path, seconds=1):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(bytes(2*22050*seconds))

def read_vlq(data, i):
    value = 0
    while True:
        b = data[i]; i += 1
        value = (value << 7) | (b & 127)
        if not b & 128:
            return value, i

def decode_midi(path):
    data = path.read_bytes()
    assert data[:4] == b"MThd"
    length, fmt, count, ppq = struct.unpack(">IHHH", data[4:14])
    assert (length, fmt, ppq) == (6, 1, 480)
    tracks = []
    pos = 14
    for _ in range(count):
        assert data[pos:pos+4] == b"MTrk"
        size = int.from_bytes(data[pos+4:pos+8],"big")
        stream = data[pos+8:pos+8+size]
        pos += 8+size
        idx, tick, events = 0, 0, []
        while idx < len(stream):
            delta, idx = read_vlq(stream, idx); tick += delta
            status = stream[idx]; idx += 1
            if status == 255:
                kind = stream[idx]; idx += 1
                n, idx = read_vlq(stream, idx)
                events.append((tick, status, kind, stream[idx:idx+n]))
                idx += n
            else:
                n = 1 if status & 0xf0 in (0xc0, 0xd0) else 2
                events.append((tick, status, *stream[idx:idx+n])); idx += n
        assert events[-1][1:3] == (255, 47)
        tracks.append(events)
    assert pos == len(data)
    return tracks

class Core(unittest.TestCase):
    def test_invalid_notes(self):
        for values in [(0,0,60,100),(-1,1,60,100),(0,1,128,100),(0,1,60,0),(float("nan"),1,60,100)]:
            with self.assertRaises(ValueError): Note(*values)
    def test_vlq(self):
        self.assertEqual(vlq(0), b"\x00")
        self.assertEqual(vlq(128), b"\x81\x00")
        self.assertEqual(vlq(16383), b"\xff\x7f")
    def test_midi_timing_and_channels(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"test.mid"
            write_midi(p, {"bass":[Note(.5,1,40,75)], "drums":[Note(.5,.6,36,90)]}, 120)
            tempo, bass, drums = decode_midi(p)
            self.assertEqual(tempo[0], (0,255,81,b"\x07\xa1\x20"))
            self.assertIn((480,0x90,40,75), bass)
            self.assertIn((960,0x80,40,0), bass)
            self.assertIn((480,0x99,36,90), drums)
    def test_midi_repeated_pitch_noteoff_precedes_on(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"repeat.mid"
            write_midi(path, {"bass":[Note(0,1,40,100),Note(.5,1.5,40,90)]}, 120)
            events = decode_midi(path)[1]
            same_tick = [x for x in events if x[0] == 480]
            self.assertEqual([x[1] for x in same_tick],[0x80,0x90])
    def test_tab_chord_and_unplaceable(self):
        notes = [Note(0,1,40,90),Note(0,1,45,90),Note(0,1,110,90)]
        placed = place(notes, GUITAR)
        self.assertEqual(len({p.string for p in placed if p.string is not None}),2)
        self.assertIsNone(placed[-1].string)
        for p in placed[:2]:
            self.assertEqual(GUITAR[p.string]+p.fret,p.note.pitch)
    def test_tab_custom_tuning(self):
        p = place([Note(0,1,38,80)], (38,45,50,55,59,64))[0]
        self.assertEqual((p.string,p.fret),(0,0))
    def test_held_string(self):
        placed = place([Note(0,2,40,90), Note(1,2,41,90)], GUITAR)
        self.assertIsNone(placed[-1].string)
    def test_tab_exports(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"bass"
            self.assertEqual(export_tab(p,[Note(0,1,28,90)],BASS,24),0)
            self.assertIn("start_seconds",p.with_suffix(".tsv").read_text())
            self.assertIn("Estimated tablature",p.with_suffix(".txt").read_text())
    def test_drum_map(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"map.json"; p.write_text('{"kick":35}')
            self.assertEqual(drum_mapping(p)["kick"],35)
            p.write_text('{"kick":128}')
            with self.assertRaises(ValueError): drum_mapping(p)
    def test_drum_silence(self):
        self.assertEqual(estimate_drums(np.zeros(22050),22050,drum_mapping(None)),[])
    def test_drum_adapter_schema(self):
        with tempfile.TemporaryDirectory() as d:
            import sys
            p=Path(d)/"adapter.json"
            p.write_text(json.dumps({"argv":[sys.executable,"-c","print('[]')","{audio}"]}))
            self.assertEqual(adapter_drums(p,Path(d)/"audio.wav",drum_mapping(None)),[])
    def test_discover_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/"bass.wav").touch(); (root/"bass.mp3").touch()
            with self.assertRaises(ValueError): discover(root)
    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg unavailable")
    def test_silent_stems_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); inputs=root/"inputs"; inputs.mkdir()
            silence(inputs/"drums.wav"); silence(inputs/"guitar.wav")
            def fail(*args): self.fail("Silent input must skip models")
            output=transcribe(Config(inputs,root/"exports"),lambda _:None,pitch_factory=fail)
            manifest=json.loads((output/"manifest.json").read_text())
            self.assertEqual(set(manifest["tracks"]),{"drums","guitar"})
            self.assertEqual(manifest["tracks"]["drums"]["notes"],0)
            self.assertEqual(len(decode_midi(output/"midi"/"arrangement.mid")),3)
            self.assertTrue((output/"tabs"/"guitar.tsv").exists())
            target=root/"groovee"; target.mkdir()
            exported=export_groovee(output,target)
            self.assertEqual(exported.read_bytes(),(output/"midi"/"drums.mid").read_bytes())
            with self.assertRaises(FileExistsError): export_groovee(output,target)
    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg unavailable")
    def test_separator_adapter_and_atomic_failure(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); song=root/"supplied.wav"; silence(song)
            def fake_separator(path,stage,cfg,log):
                self.assertEqual(path,song)
                return {"bass":song},"test"
            output=transcribe(Config(song,root/"exports"),lambda _:None,separator=fake_separator)
            self.assertTrue((output/"midi"/"bass.mid").exists())
            def failing(*args): raise RuntimeError("simulated model failure")
            with self.assertRaises(RuntimeError):
                transcribe(Config(song,root/"exports"),lambda _:None,separator=failing)
            self.assertEqual(list((root/"exports").iterdir()),[output])
    def test_bad_settings(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError): Config(Path(d),Path(d),bpm=0).validate()

if __name__ == "__main__":
    unittest.main()
