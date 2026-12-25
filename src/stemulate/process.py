"""Process boundaries keep native inference faults out of the desktop."""
from collections import deque
import os
import signal
import subprocess
import sys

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

def run_child(module, args, log, *, label, env=None):
    command = [sys.executable, "-u", "-X", "faulthandler", "-m", module, *map(str, args)]
    tail = deque(maxlen=50)
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", env=env or os.environ.copy()) as child:
        for line in child.stdout:
            line = line.rstrip()
            if line:
                tail.append(line)
                log(line)
        code = child.wait()
    if code:
        raise ChildFailure(label, code, tail)
