"""Exercise real process recovery against isolated dummy workers, never audio."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HELPER = Path(__file__).resolve().parents[1]/"packaging"/"macos-gui"/"stop-workers.sh"

@unittest.skipUnless(os.name == "posix" and os.getuid() != 0, "requires non-root POSIX process control")
class ForceWorkerTests(unittest.TestCase):
    def test_paused_orphan_and_children_stopped_unrelated_process_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            # macOS can report the physical /private/var path for a /var symlink.
            home=Path(d).resolve()/"Mac home"; home.mkdir()
            package=Path(d)/"modules"/"stemulate";package.mkdir(parents=True)
            (package/"__init__.py").touch()
            (package/"gui.py").write_text("import time\ntime.sleep(60)\n")
            (package/"pitch_worker.py").write_text("import time\ntime.sleep(60)\n")
            # Ignore TERM to exercise the bounded escalation. Worker creates a
            # Python pitch subprocess and a non-Python child, same dedicated group.
            (package/"job_worker.py").write_text(
                "import os,sys,signal,subprocess,time,pathlib\n"
                "signal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
                "p=subprocess.Popen([sys.executable,'-u','-X','faulthandler','-m','stemulate.pitch_worker'])\n"
                "q=subprocess.Popen(['/bin/sleep','60'])\n"
                "pathlib.Path(os.environ['TEST_READY']).write_text(f'{p.pid} {q.pid}')\n"
                "time.sleep(60)\n")
            release=home/"Library"/"Application Support"/"Stemulate"/"releases"/"0.1.8.test123"/"venv"/"bin"
            release.mkdir(parents=True)
            # The framework launcher re-execs Python.app and replaces argv[0].
            # Run its interpreter directly so ps sees the simulated venv path.
            executable = Path(sys.executable)
            if sys.platform == "darwin":
                framework = Path(sys.base_prefix) / "Resources/Python.app/Contents/MacOS/Python"
                if framework.is_file():
                    executable = framework
            python=release/"python";python.symlink_to(executable)
            ready=Path(d)/"ready"
            env=dict(os.environ,HOME=str(home),PYTHONPATH=str(package.parent),TEST_READY=str(ready))
            gui=worker=unrelated=outside=None
            children=[]
            try:
                # GUI and unrelated executable share the test process group.
                # Recovery must never signal that entire group.
                gui=subprocess.Popen([str(python),"-m","stemulate.gui"],env=env)
                unrelated=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"],env=env)
                outside=subprocess.Popen([sys.executable,"-m","stemulate.pitch_worker"],env=env)
                worker=subprocess.Popen([str(python),"-u","-X","faulthandler","-m","stemulate.job_worker"],env=env,start_new_session=True)
                for _ in range(100):
                    if ready.exists(): break
                    time.sleep(.05)
                self.assertTrue(ready.exists(),"worker did not initialize")
                children=list(map(int,ready.read_text().split()))
                os.killpg(worker.pid,signal.SIGSTOP)
                listed=subprocess.check_output(["/bin/bash",str(HELPER),"--list"],env=env,text=True)
                targets={int(line.split()[0]) for line in listed.splitlines()}
                if targets != {gui.pid,worker.pid,*children}:
                    pids = ",".join(str(pid) for pid in (gui.pid,worker.pid,*children))
                    commands = subprocess.check_output(["/bin/ps","-ww","-p",pids,"-o","pid=,command="],text=True)
                    self.fail(f"Expected all fixture processes. Listed {listed!r}; ps reported {commands!r}")
                report=subprocess.run(["/bin/bash",str(HELPER)],env=env,text=True,capture_output=True,timeout=30)
                self.assertEqual(report.returncode,0,report.stdout+report.stderr)
                self.assertIn("force stopping",report.stdout)
                self.assertEqual(worker.wait(timeout=3),-signal.SIGKILL)
                gui.wait(timeout=3)
                for pid in children:
                    # Orphans may briefly be zombies; neither running nor
                    # stopped descendants are allowed to remain.
                    state=subprocess.run(["/bin/ps","-p",str(pid),"-o","stat="],text=True,capture_output=True).stdout.strip()
                    self.assertTrue(not state or state.startswith("Z"),(pid,state))
                self.assertIsNone(unrelated.poll())
                self.assertIsNone(outside.poll())
                self.assertEqual(subprocess.check_output(["/bin/bash",str(HELPER),"--list"],env=env,text=True).strip(),"")
            finally:
                if worker and worker.poll() is None:
                    try: os.killpg(worker.pid,signal.SIGKILL)
                    except ProcessLookupError: pass
                for p in (gui,worker,unrelated,outside):
                    if p is not None:
                        if p.poll() is None: p.kill()
                        p.wait(timeout=5)
