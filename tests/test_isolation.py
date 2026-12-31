import json
import os
import signal
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from stemulate.models import PitchEngine
from stemulate.pitch_worker import chunk_ranges, owned_events
from stemulate.process import run_child, ChildFailure
from stemulate.job_worker import run_job
from stemulate.domain import Config

class IsolationTests(unittest.TestCase):
    def test_window_ownership(self):
        ranges = list(chunk_ranges(100, 10, seconds=4, overlap=1))
        self.assertEqual(ranges, [(0,40,0,50),(40,80,30,90),(80,100,70,100)])
        events = [(0.2,0.3,60,.8,None),(1.2,1.5,60,.8,None),(5.,7.,60,.8,None)]
        notes = owned_events(events,40,80,30,90,10)
        self.assertEqual(len(notes),1)
        self.assertAlmostEqual(notes[0].start,4.2)
    @unittest.skipUnless(os.name == "posix", "POSIX signal exit codes")
    def test_native_signal_contained(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder,"fault_module.py").write_text("import os,signal\nprint('native before crash',flush=True)\nos.kill(os.getpid(),signal.SIGTERM)\n")
            env = dict(os.environ, PYTHONPATH=folder)
            lines = []
            with self.assertRaises(ChildFailure) as ctx:
                run_child("fault_module", [], lines.append, label="test worker",env=env)
            self.assertEqual(ctx.exception.code,-signal.SIGTERM)
            self.assertIn("native before crash",str(ctx.exception))
    @patch("stemulate.models.require")
    @patch("stemulate.process.run_child")
    def test_retry(self, runner, require):
        calls = []
        def child(module, args, log, *, label, env):
            request = json.loads(args[0].read_text())
            calls.append((request["window_seconds"],env.get("NUMBA_DISABLE_JIT")))
            if len(calls) == 1:
                raise ChildFailure("worker",-signal.SIGSEGV,["inference crashed"])
            args[1].write_text("[]")
        runner.side_effect = child
        self.assertEqual(PitchEngine("cpu",lambda _:None).notes("bass", Path("local.wav")),[])
        self.assertEqual(calls,[(45,None),(10,"1")])
    def test_job_isolated_silence(self):
        import shutil
        if not shutil.which("ffmpeg"): self.skipTest("FFmpeg unavailable")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); source=root/"stems";source.mkdir()
            with wave.open(str(source/"bass.wav"),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(22050);w.writeframes(bytes(44100))
            events=[]
            project = run_job(Config(source,root/"out"),lambda _:None,stem_ready=lambda *x:events.append(x))
            self.assertTrue((project/"midi"/"bass.mid").exists())
            self.assertEqual(len(events),1)
            name,staged,published=events[0]
            self.assertEqual(name,"bass")
            self.assertEqual(Path(published),project/"stems"/"bass.wav")
            self.assertTrue(Path(published).is_file())
            self.assertFalse(Path(staged).exists())

if __name__ == "__main__":
    unittest.main()
