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
from stemulate.domain import Config, STEMS
from stemulate.pipeline import transcribe
from stemulate.separation import PRESETS, Separation
from stemulate import models, cache
from stemulate.process import ChildFailure
from stemulate.progress import Progress, encode, decode, quiet_info

def silent(path, frames=2000):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        w.writeframes(bytes(2*frames))

@unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
class ReuseTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg unavailable")
    def test_mp3_export_preserves_pcm_section_clips(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "input"
            source.mkdir()
            silent(source / "bass.wav", 22050)
            project = transcribe(Config(source, root / "out", stem_format="wav", audio_format="mp3",
                                        mp3_bitrate=192, split_sections=True), lambda _: None)
            manifest = json.loads((project / "manifest.json").read_text())
            self.assertEqual(manifest["mp3_bitrate"], 192)
            self.assertEqual(manifest["tracks"]["bass"]["stem"], "stems/bass.mp3")
            self.assertTrue((project / "stems/bass.mp3").is_file())
            self.assertFalse((project / "stems/bass.wav").exists())
            clip, = (project / "section-clips").rglob("bass.wav")
            with wave.open(str(clip)) as wav:
                self.assertEqual(wav.getnframes(), 44100)

    def test_separation_settings_invalidate_cache(self):
        with tempfile.TemporaryDirectory() as folder:
            song = Path(folder) / "mix.wav"
            silent(song)
            default = cache.key_for(song, "htdemucs")
            self.assertEqual(default, cache.key_for(song, "htdemucs", Separation()))
            for settings in PRESETS.values():
                settings.validate()
            for settings in (PRESETS["Metal"], Separation(highpass_hz=20), Separation(overlap=40)):
                self.assertNotEqual(default, cache.key_for(song, "htdemucs", settings))
            with self.assertRaises(ValueError):
                Separation(segment=8).validate()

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
            (out/".stemulate-cache"/key/"bass.wav").write_bytes(b"broken")
            result2=transcribe(Config(song,out,instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual(len(calls),2)
            self.assertFalse(json.loads((result2/"manifest.json").read_text())["separation_reused"])
            quarantined=list((out/".stemulate-cache").glob(".corrupt-*"))
            self.assertEqual(len(quarantined),1)
            self.assertEqual((quarantined[0]/"bass.wav").read_bytes(),b"broken")
            result3=transcribe(Config(song,out,instruments=("bass",)),lambda _:None,separator=split)
            self.assertEqual(len(calls),2)
            self.assertTrue(json.loads((result3/"manifest.json").read_text())["separation_reused"])

class FallbackTests(unittest.TestCase):
    @patch("stemulate.models.require")
    @patch("stemulate.models.normalize")
    @patch("stemulate.process.run_child")
    def test_mps_fallback_and_log(self, run_child, normalize, require):
        fake_torch = types.SimpleNamespace(backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda:True)))
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules,{"torch": fake_torch}), patch.dict(os.environ,{},clear=True):
            root=Path(d); cfg=Config(root/"song.wav",root/"output", separation=Separation(shifts=3, overlap=50, segment=5, clip_mode="clamp"))
            calls=[]; log=[]
            def backend(module,args,logger,*,label,env):
                device=args[args.index("-d")+1];calls.append(device)
                self.assertEqual(env["PYTORCH_ENABLE_MPS_FALLBACK"],"1")
                self.assertEqual(args[6:-1], ["--shifts", 3, "--overlap", .5, "--clip-mode", "clamp", "--segment", 5])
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

    @patch("stemulate.models.platform.system",return_value="Darwin")
    @patch("stemulate.models.require")
    @patch("stemulate.models.normalize")
    @patch("stemulate.process.run_child")
    def test_pinned_macos_auto_skips_mps_explicit_still_attempts(self, run_child, normalize, require, system):
        fake = types.SimpleNamespace(__version__="2.5.1",backends=types.SimpleNamespace(mps=types.SimpleNamespace(is_available=lambda:True)))
        with tempfile.TemporaryDirectory() as d, patch.dict(sys.modules,{"torch":fake}):
            root=Path(d); calls=[]; logs=[]
            def backend(module,args,logger,*,label,env):
                device=args[args.index("-d")+1]; calls.append(device)
                if device=="mps": raise ChildFailure(label,1,["MPS conv1d unsupported"])
                target=Path(args[args.index("-o")+1])/"htdemucs_6s"/"mix";target.mkdir(parents=True)
                for name in STEMS:silent(target/f"{name}.wav")
            run_child.side_effect=backend
            auto=Config(root/"song.wav",root/"output")
            _,device=models.separate(auto.source,root,auto,logs.append)
            self.assertEqual(calls,["cpu"]);self.assertEqual(device,"cpu")
            self.assertIn("Automatic device: using CPU","\n".join(logs))
            manual=Config(root/"song.wav",root/"output",device="mps")
            _,device=models.separate(manual.source,root,manual,logs.append)
            self.assertEqual(calls,["cpu","mps","cpu"]);self.assertEqual(device,"cpu")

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
