import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import wave
from stemscribe.domain import Config, STEMS
from stemscribe.pipeline import transcribe
from stemscribe import models, cache
from stemscribe.process import ChildFailure
from stemscribe.progress import Progress, encode, decode, quiet_info

def silent(path, frames=2000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(bytes(2*frames))

@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
class ReuseTests(unittest.TestCase):
    def test_cache_selection_reuse_and_change(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); song = root/"song.wav"; silent(song)
            output = root/"output"
            count = []
            def split(path, stage, cfg, log):
                count.append(cfg.separator)
                return {k:path for k in cache.expected_stems(cfg.separator)}, "cpu"
            first = transcribe(Config(song,output,instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual({p.name for p in (first/"midi").glob("*.mid")},{"bass.mid","arrangement.mid"})
            self.assertEqual(len(list((first/"stems").glob("*.wav"))),6)
            progress = []
            second = transcribe(Config(song,output,instruments=("guitar",)),lambda _:None,separator=split,
                                progress=lambda pct,stage,eta:progress.append(pct))
            self.assertEqual(len(count),1)
            manifest=json.loads((second/"manifest.json").read_text())
            self.assertTrue(manifest["separation_reused"])
            self.assertEqual(set(manifest["tracks"]),{"guitar"})
            self.assertTrue((second/"tabs"/"guitar.tsv").exists())
            self.assertEqual(progress, sorted(progress))
            self.assertEqual(progress[-1],100)
            third = transcribe(Config(first,output,instruments=("drums",)),lambda _:None,separator=split)
            self.assertTrue((third/"midi"/"drums.mid").exists())
            self.assertEqual(len(count),1)
            # Same recording, different model is a distinct cache key.
            transcribe(Config(song,output,separator="htdemucs",instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual(len(count),2)
            # Same path but different file bytes must never use the old cache.
            silent(song,3000)
            transcribe(Config(song,output,instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual(len(count),3)
            transcribe(Config(song,output,instruments=("bass",),reuse_cache=False),lambda _:None,separator=split)
            self.assertEqual(len(count),4)
    def test_corrupt_cache_is_not_reused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); song=root/"song.wav"; silent(song)
            out=root/"out"
            calls=[]
            def split(path, stage, cfg, log):
                calls.append(1); return {k:path for k in STEMS},"cpu"
            result=transcribe(Config(song,out,instruments=("bass",)),lambda _:None,separator=split)
            key=json.loads((result/"manifest.json").read_text())["stem_cache_key"]
            (out/".stemscribe-cache"/key/"bass.wav").write_bytes(b"broken")
            result2=transcribe(Config(song,out,instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual(len(calls),2)
            self.assertFalse(json.loads((result2/"manifest.json").read_text())["separation_reused"])

class FallbackTests(unittest.TestCase):
    @patch("stemscribe.models.require")
    @patch("stemscribe.models.normalize")
    @patch("stemscribe.process.run_child")
    def test_mps_fallback_and_log(self, run_child, normalize, require):
        fake_torch = types.SimpleNamespace(backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda:True)))
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules,{"torch": fake_torch}), patch.dict(os.environ,{},clear=True):
            root=Path(d); cfg=Config(root/"song.wav",root/"output")
            calls=[]; log=[]
            def backend(module,args,logger,*,label,env):
                device=args[args.index("-d")+1];calls.append(device)
                self.assertEqual(env["PYTORCH_ENABLE_MPS_FALLBACK"],"1")
                if device=="mps":
                    raise ChildFailure(label,1,["mock native operator unsupported"])
                target=Path(args[args.index("-o")+1])/cfg.separator/"mix";target.mkdir(parents=True)
                for name in STEMS: silent(target/f"{name}.wav")
            run_child.side_effect=backend
            stems, device=models.separate(cfg.source,root,cfg,log.append)
            self.assertEqual(calls,["mps","cpu"])
            self.assertEqual(device,"cpu")
            self.assertEqual(set(stems),set(STEMS))
            self.assertIn("mock native operator unsupported","\n".join(log))

class ProgressTests(unittest.TestCase):
    def test_monotonic(self):
        events=[]
        p=Progress(lambda *a:events.append(a))
        p.update(20,"separation");p.update(10,"retry");p.update(100,"complete")
        self.assertEqual([e[0] for e in events],[20,20,100])
        self.assertEqual(decode(encode(45,"stems ready",60)),(45,"stems ready",60))
        self.assertIsNone(decode("normal log"))
        self.assertTrue(quiet_info("WARNING:root:Tensorflow is not installed."))
        self.assertFalse(quiet_info("RuntimeError: model crashed"))

if __name__ == "__main__": unittest.main()
