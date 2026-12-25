import tempfile
import unittest
from pathlib import Path
from stemulate.batch import discover_wavs, run_batch
from stemulate.domain import Config
from stemulate.progress import encode

class BatchTests(unittest.TestCase):
    def test_discovery_and_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            with self.assertRaisesRegex(ValueError, "No WAV"):
                discover_wavs(folder)
            for name in ("z.wav", "A.WAV", "bass.wav", "skip.mp3"):
                (folder/name).touch()
            (folder/"directory.wav").mkdir()
            (folder/"directory.wav"/"nested.wav").touch()
            self.assertEqual([p.name for p in discover_wavs(folder)], ["A.WAV", "bass.wav", "z.wav"])
            with self.assertRaisesRegex(ValueError, "folder"):
                discover_wavs(folder/"z.wav")
    def test_appledouble_sidecars_are_not_audio(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            # AppleDouble magic followed by dummy metadata; these are not WAVs.
            for name in ("._01 Song.wav", "._02 Song.WAV", "._orphan.wav"):
                (folder/name).write_bytes(bytes.fromhex("00051607") + bytes(32))
            with self.assertRaisesRegex(ValueError, "metadata files are ignored"):
                discover_wavs(folder)
            for name in ("01 Song.wav", "02 Song.WAV"):
                (folder/name).touch()
            files = discover_wavs(folder)
            self.assertEqual([p.name for p in files], ["01 Song.wav", "02 Song.WAV"])
            calls = []
            def runner(cfg, log):
                calls.append(cfg.source)
                return folder/"output"/cfg.source.stem
            result = run_batch(Config(folder, folder/"output"), files, lambda _: None, runner=runner)
            self.assertEqual(calls, list(files))
            self.assertEqual((result.total, result.succeeded, result.failed), (2, 2, 0))
            self.assertTrue((folder/"._orphan.wav").is_file())
            with self.assertRaisesRegex(ValueError, "AppleDouble metadata file"):
                Config(folder/"._01 Song.wav", folder/"output").validate()

    def test_failure_progress_fallback_and_settings(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ("a.wav", "b.wav", "c.WAV"): (root/name).touch()
            cfg=Config(root, root/"out", bpm=177, instruments=("bass",))
            calls=[]; updates=[]; states=[]
            def run(config, log):
                calls.append((config.source.name, config.device, config.bpm, config.instruments))
                log(encode(40, "Separating", 5))
                if config.source.name=="a.wav":
                    log("MPS separation failed; retrying on CPU.")
                    raise RuntimeError("bad file")
                log(encode(100,"Complete",0))
                return root/"out"/config.source.stem
            result=run_batch(cfg, discover_wavs(root), lambda _:None, runner=run,
                             progress=lambda *x:updates.append(x),
                             item_changed=lambda *x:states.append(x))
            self.assertEqual((result.succeeded,result.failed,result.skipped),(2,1,0))
            self.assertEqual([c[1] for c in calls], ["auto","cpu","cpu"])
            self.assertTrue(all(c[2:] == (177,("bass",)) for c in calls))
            self.assertEqual([s[1] for s in states],["Running","Failed","Running","Saved","Running","Saved"])
            self.assertEqual([u[0] for u in updates],sorted(u[0] for u in updates))
            self.assertEqual(updates[-1][0],100)
            self.assertEqual(cfg.device,"auto")
    def test_stop_between_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); files=[root/"a.wav", root/"b.wav"]
            for file in files: file.touch()
            calls=[]; statuses=[]
            def run(cfg,log):
                calls.append(cfg.source)
                return root/"saved"
            result=run_batch(Config(root,root/"out"),files,lambda _:None, runner=run,
                             stop_requested=lambda:bool(calls), item_changed=lambda *x:statuses.append(x))
            self.assertEqual(calls,files[:1])
            self.assertEqual((result.succeeded,result.failed,result.skipped),(1,0,1))
            self.assertEqual(statuses[-1],(1,"Not processed",None))
