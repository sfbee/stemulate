import json
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
import wave

import numpy as np
from stemulate.domain import Note, Config, GUITAR, BASS
from stemulate.midi import vlq, write_midi
from stemulate.models import drum_mapping, estimate_drums, adapter_drums, estimate_bpm, estimate_key, single_note_bass
from stemulate.pipeline import discover, transcribe, export_groovee
from stemulate.tab import place, export_tab
from stemulate.tunings import BASS_PRESETS, GUITAR_PRESETS, parse_tuning, format_tuning
from stemulate.analysis import analyze, pitch_histogram, tuning_suggestion
from stemulate.audition import note_pcm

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
    def test_note_audition_pitch_and_channels(self):
        pcm = np.frombuffer(note_pcm(Note(0, .5, 69, 100), 44100, 2), dtype="<i2").reshape(-1, 2)
        self.assertEqual(len(pcm), 22050)
        np.testing.assert_array_equal(pcm[:, 0], pcm[:, 1])
        self.assertEqual(np.abs(np.fft.rfft(pcm[:, 0])).argmax(), 220)

    def test_pitch_and_tuning_preview(self):
        rate = 8000
        time = np.arange(rate * 2) / rate
        samples = np.sin(2 * np.pi * 440 * 2**((26-69)/12) * time)
        histogram = pitch_histogram(samples, rate)
        self.assertEqual(tuning_suggestion(histogram, "bass", 4), (26, "Drop D", (26, 33, 38, 43)))
        self.assertEqual(pitch_histogram(np.zeros(rate), rate), {})
        self.assertIsNone(tuning_suggestion({}, "guitar", 6))

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_analysis_does_not_write_projects(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "bass.wav"
            silence(source)
            cfg = Config(root, root / "exports")
            for mode in ("tempo", "pitch", "tuning"):
                self.assertEqual(analyze(cfg, mode)[1], {})
            self.assertFalse(cfg.output.exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_automatic_tuning_and_active_instruments(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            song = root / "song.wav"
            silence(song)
            silent = root / "silent.wav"
            silence(silent)
            bass = root / "bass.wav"
            rate = 8000
            time = np.arange(rate * 2) / rate
            samples = (12000 * np.sin(2 * np.pi * 440 * 2**((26-69)/12) * time)).astype("<i2")
            with wave.open(str(bass), "wb") as wav:
                wav.setparams((1, 2, rate, 0, "NONE", ""))
                wav.writeframes(samples.tobytes())
            def separator(*args):
                return {"bass": bass, "guitar": silent}, "cpu"
            class Pitch:
                def notes(self, name, path, tuning, *, sensitivity):
                    self_tunings.append(tuning)
                    return [Note(0, 1, 26, 80)]
            self_tunings = []
            cfg = Config(song, root / "out", auto_bass=True, auto_instruments=True,
                         reuse_cache=False, limit_playable_range=True)
            for automatic in (True, False):
                cfg.auto_bass = automatic
                project = transcribe(cfg, lambda _: None, separator=separator, pitch_factory=lambda *_: Pitch())
                manifest = json.loads((project / "manifest.json").read_text())
                self.assertEqual(manifest["selected_instruments"], ["bass"])
                self.assertEqual(manifest["tracks"]["bass"]["notes"], int(automatic))
            self.assertEqual(self_tunings, [(26, 33, 38, 43), BASS])

    def test_tuning_presets_and_manual_entry(self):
        for instrument, presets in (("guitar", GUITAR_PRESETS), ("bass", BASS_PRESETS)):
            for pitches in presets.values():
                self.assertEqual(parse_tuning(format_tuning(pitches), instrument), pitches)
                self.assertEqual(parse_tuning(",".join(map(str, pitches)), instrument), pitches)
        self.assertEqual(parse_tuning("D A D G", "bass"), (26, 33, 38, 43))
        self.assertEqual(parse_tuning("B E A D G", "bass"), (23, 28, 33, 38, 43))
        self.assertEqual(parse_tuning("D2, F#2, Bb2, D3", "guitar"), (38, 42, 46, 50))
        self.assertEqual(parse_tuning("C4 61 D4", "guitar"), (60, 61, 62))
        for value in ("", "D2,,A2", "H2", "128", "C10", "1 " * 13):
            with self.assertRaises(ValueError):
                parse_tuning(value, "bass")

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
    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_playable_range_and_sensitivity(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            source = root / "inputs"
            source.mkdir()
            with wave.open(str(source / "guitar.wav"), "wb") as wav:
                wav.setparams((1, 2, 44100, 0, "NONE", ""))
                wav.writeframes(np.full(44100, 1000, dtype="<i2").tobytes())

            class Pitch:
                def notes(self, name, path, tuning, *, sensitivity):
                    self_sensitivity.append(sensitivity)
                    return [Note(0, .5, p, 90) for p in (37, 38, 88, 89)]

            self_sensitivity = []
            cfg = Config(source, root / "out", guitar=(38, 45, 50, 55, 59, 64),
                         limit_playable_range=True, pitch_sensitivity="low")
            project = transcribe(cfg, lambda _: None, pitch_factory=lambda *_: Pitch())
            self.assertEqual(self_sensitivity, ["low"])
            manifest = json.loads((project / "manifest.json").read_text())
            self.assertEqual(manifest["tracks"]["guitar"]["excluded_out_of_range"], 2)
            for name in ("guitar", "arrangement"):
                events = decode_midi(project / "midi" / f"{name}.mid")[1]
                self.assertEqual([e[2] for e in events if e[1] == 0x90], [38, 88])

    def test_drum_silence(self):
        self.assertEqual(estimate_drums(np.zeros(22050),22050,drum_mapping(None)),[])
    def test_toms_and_simultaneous_crash(self):
        rate = 22050
        time = np.arange(rate) / rate
        mapping = drum_mapping(None)
        for hz, name in [(110, "low_tom"), (160, "mid_tom"), (220, "high_tom")]:
            tone = np.sin(2 * np.pi * hz * time) * np.exp(-10 * time)
            notes = estimate_drums(tone, rate, mapping)
            self.assertEqual([n.pitch for n in notes], [mapping[name]])
        noise = np.random.default_rng(42).normal(size=rate)
        crash = np.diff(noise, 3, prepend=[0]*3) * np.exp(-3 * time)
        kick = np.sin(2 * np.pi * 60 * time) * np.exp(-10 * time)
        notes = estimate_drums(kick + crash, rate, mapping)
        self.assertEqual({n.pitch for n in notes}, {mapping["kick"], mapping["crash"]})
        self.assertLess(abs(notes[0].start - notes[1].start), .03)
    def test_single_note_bass_resolves_octaves_and_keeps_repeated_attacks(self):
        rate = 44100
        time = np.arange(rate // 2) / rate
        tone = np.sin(2*np.pi*55*time) + 1.4*np.sin(2*np.pi*110*time) + np.sin(2*np.pi*165*time)
        audio = np.tile(tone * np.exp(-5*time), 2)
        notes = [Note(0, .5, 33, 80), Note(0, .5, 45, 100),
                 Note(.5, 1, 33, 80), Note(.5, 1, 45, 100)]
        result = single_note_bass(notes, audio, rate)
        self.assertEqual([(n.pitch, n.start, n.end) for n in result], [(33, 0, .5), (33, .5, 1)])

    def test_bass_sustain_across_harmonic_changes_and_real_rest(self):
        rate = 44100
        time = np.arange(rate * 2) / rate
        tone = np.sin(2*np.pi*55*time) + 1.5*np.sin(2*np.pi*110*time) + np.sin(2*np.pi*165*time)
        tone[rate:rate+rate//4] = 0
        notes = [Note(0, .32, 33, 70), Note(.35, .66, 45, 90), Note(.69, 1, 33, 80),
                 Note(1.25, 2, 33, 80)]
        result = single_note_bass(notes, tone, rate)
        self.assertEqual([n.pitch for n in result], [33, 33])
        self.assertAlmostEqual(result[0].end, 1, delta=.02)
        self.assertAlmostEqual(result[1].start, 1.25, delta=.02)

    def test_fast_tom_rolls(self):
        rate = 22050
        time = np.arange(rate // 2) / rate
        for interval, pitches in [(.05, [160] * 12), (.065, [220]*4 + [160]*4 + [110]*4)]:
            data = np.zeros(rate * 2)
            for index, hz in enumerate(pitches):
                start = round((.2 + index * interval) * rate)
                data[start:start+len(time)] += np.sin(2*np.pi*hz*time) * np.exp(-10*time)
            notes = estimate_drums(data, rate, drum_mapping(None))
            expected = [{110: 45, 160: 47, 220: 50}[hz] for hz in pitches]
            self.assertEqual([note.pitch for note in notes], expected)
            for index, note in enumerate(notes):
                self.assertAlmostEqual(note.start, .2 + index * interval, delta=.025)
                self.assertLess(note.end - note.start, interval)

    def test_key_detection_and_signature(self):
        drums = [Note(0, 1, pitch, 127) for pitch in (36, 38, 42)]
        self.assertIsNone(estimate_key({"drums": drums}))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "test.mid"
            for pitches, name, signature in [
                ((60, 64, 67), "C major", b"\x00\x00"),
                ((65, 68, 72), "F minor", b"\xfc\x01"),
            ]:
                tracks = {"drums": drums, "piano": [Note(0, 1, pitch, 90) for pitch in pitches]}
                key = estimate_key(tracks)
                self.assertEqual(key["name"], name)
                write_midi(path, tracks, 120, key=key)
                self.assertIn((0, 255, 89, signature), decode_midi(path)[0])

    def test_tempo_detection(self):
        rate = 22050
        self.assertIsNone(estimate_bpm(np.zeros(5 * rate), rate))
        for bpm in (75, 100, 120, 150):
            data = np.zeros(12 * rate)
            data[np.arange(0, len(data), rate * 60 / bpm).astype(int)] = 1
            self.assertAlmostEqual(estimate_bpm(data, rate), bpm, delta=1)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_automatic_tempo_export_and_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            inputs = root / "inputs"
            inputs.mkdir()
            path = inputs / "drums.wav"
            silence(path)
            cfg = Config(inputs, root / "exports", auto_bpm=True, bpm=93)
            project = transcribe(cfg, lambda _: None)
            self.assertEqual(json.loads((project / "manifest.json").read_text())["bpm"], 93)
            samples = np.zeros(22050 * 12, dtype="<i2")
            samples[::13230] = 30000
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, 22050, 0, "NONE", ""))
                wav.writeframes(samples.tobytes())
            project = transcribe(cfg, lambda _: None)
            bpm = json.loads((project / "manifest.json").read_text())["bpm"]
            self.assertAlmostEqual(bpm, 100, delta=1)
            for name in ("drums", "arrangement"):
                event = decode_midi(project / "midi" / f"{name}.mid")[0][0]
                self.assertEqual(int.from_bytes(event[3], "big"), round(60e6 / bpm))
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
