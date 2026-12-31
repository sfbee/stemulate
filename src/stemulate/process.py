"""Process boundaries keep native inference faults out of the desktop."""
from collections import deque
import os
import signal
import subprocess
import sys
import threading

class ChildFailure(RuntimeError):
    def __init__(self, label, code, tail):
        self.code = code
        if code < 0:
            try:
                detail = signal.Signals(-code).name
            except ValueError:
                detail = f"signal {-code}"
        else:
            detail = f"exit status {code}"
        super().__init__(f"{label} stopped ({detail}).\n" + "\n".join(tail)[-5000:])

class JobControl:
    """Pause only a dedicated job session; nested subprocesses inherit its group."""
    supported = os.name == "posix" and all(hasattr(signal,n) for n in ("SIGSTOP","SIGCONT"))

    def __init__(self):
        self._condition=threading.Condition()
        self._paused=False
        self._child=None
        self._gate=None
        self.cancelled=False

    @property
    def paused(self):
        with self._condition:
            return self._paused

    def wait_until_running(self):
        with self._condition:
            while self._paused:
                self._condition.wait()

    def spawn(self, command, **kwargs):
        with self._condition:
            while self._paused:
                self._condition.wait()
            if self.cancelled:
                raise InterruptedError("Transcription cancelled")
            child=subprocess.Popen(command,start_new_session=self.supported,**kwargs)
            self._child=child
            return child

    def _signal(self,sig):
        child=self._child
        if child is not None and child.poll() is None:
            try:
                os.killpg(child.pid,sig)
            except ProcessLookupError:
                # Job finished between the poll and signal.
                pass

    def set_publication_gate(self, gate):
        with self._condition:
            if self.cancelled:
                raise InterruptedError("Transcription cancelled")
            self._gate = gate

    def cancel(self):
        """Claim the publication gate before stopping the entire job, including paused children."""
        with self._condition:
            if self._gate is not None:
                try:
                    self._gate.unlink()
                except FileNotFoundError:
                    return False
            self.cancelled = True
            self._paused = False
            self._condition.notify_all()
            if self.supported:
                self._signal(signal.SIGKILL)
            elif self._child is not None:
                self._child.kill()
            return True

    def pause(self):
        if not self.supported:
            raise RuntimeError("Process pause is supported on macOS and Linux.")
        with self._condition:
            if not self._paused:
                self._signal(signal.SIGSTOP)
                self._paused=True

    def resume(self):
        with self._condition:
            if self._paused:
                self._signal(signal.SIGCONT)
                self._paused=False
                self._condition.notify_all()

    def release(self,child):
        with self._condition:
            if self._child is child:
                self._child=None
                self._gate=None

def run_child(module, args, log, *, label, env=None, control=None):
    command = [sys.executable, "-u", "-X", "faulthandler", "-m", module, *map(str, args)]
    tail = deque(maxlen=50)
    spawn=control.spawn if control is not None else subprocess.Popen
    child=spawn(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors="replace", env=env or os.environ.copy())
    try:
        with child:
            try:
                for line in child.stdout:
                    line = line.rstrip()
                    if line:
                        tail.append(line)
                        log(line)
                code = child.wait()
            except BaseException:
                if control is not None:
                    control.resume()
                raise
    finally:
        if control is not None:
            control.release(child)
    if code:
        raise ChildFailure(label, code, tail)
