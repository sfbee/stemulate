import os
import sys
from pathlib import Path
import tempfile
import threading
import time
import unittest
from stemulate.process import JobControl, run_child

def until(predicate, seconds=5):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if predicate():return True
        time.sleep(.02)
    return False

@unittest.skipUnless(JobControl.supported,"POSIX job control required")
class PauseTests(unittest.TestCase):
    def test_cancel_paused_job_and_protect_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            gate = Path(folder) / "pending"
            gate.touch()
            control = JobControl()
            control.set_publication_gate(gate)
            child = control.spawn([sys.executable, "-c", "import time; time.sleep(30)"])
            try:
                control.pause()
                self.assertTrue(control.cancel())
                self.assertFalse(gate.exists())
                self.assertFalse(control.paused)
                self.assertLess(child.wait(timeout=5), 0)
                with self.assertRaises(InterruptedError):
                    control.spawn([sys.executable, "-V"])
            finally:
                child.kill()
                child.wait()
                control.release(child)
            publishing = JobControl()
            gate.touch()
            publishing.set_publication_gate(gate)
            gate.unlink()
            self.assertFalse(publishing.cancel())
            self.assertFalse(publishing.cancelled)

    def test_process_and_grandchild_suspend_resume(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); heartbeat=root/"heartbeat"; stop=root/"stop"
            (root/"nested.py").write_text("""import pathlib,sys,time
beat,stop=map(pathlib.Path,sys.argv[1:])
while not stop.exists():
    with beat.open('ab') as f: f.write(b'x')
    time.sleep(.03)
""")
            (root/"parent.py").write_text("""import subprocess,sys
subprocess.run([sys.executable,'-m','nested',*sys.argv[1:]],check=True)
""")
            control=JobControl();errors=[]
            def run():
                try:run_child("parent",[heartbeat,stop],lambda _:None,label="test",env=dict(os.environ,PYTHONPATH=d),control=control)
                except Exception as exc:errors.append(exc)
            control.pause() # also prove that pausing before spawn gates startup
            thread=threading.Thread(target=run,daemon=True);thread.start()
            try:
                time.sleep(.15);self.assertFalse(heartbeat.exists())
                control.resume()
                self.assertTrue(until(lambda:heartbeat.exists() and heartbeat.stat().st_size>=2))
                control.pause();time.sleep(.12)
                count=heartbeat.stat().st_size
                time.sleep(.25)
                self.assertEqual(heartbeat.stat().st_size,count)
                self.assertTrue(control.paused)
                control.resume()
                self.assertTrue(until(lambda:heartbeat.stat().st_size>count))
            finally:
                stop.touch();control.resume();thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertFalse(errors)
