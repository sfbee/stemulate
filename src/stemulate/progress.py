"""Structured progress events forwarded across the job-process boundary."""
import json
import re
import time

PREFIX = "@@STEMULATE_PROGRESS@@"
STEM_PREFIX = "@@STEMULATE_STEM_READY@@"

def encode_stem(name, staged, published):
    return STEM_PREFIX + json.dumps({"name":name,"staged":str(staged),"published":str(published)})

def decode_stem(line):
    if not line.startswith(STEM_PREFIX):
        return None
    try:
        fields=json.loads(line[len(STEM_PREFIX):])
        if not all(isinstance(fields[k],str) for k in ("name","staged","published")):
            return None
        return fields["name"],fields["staged"],fields["published"]
    except (ValueError,KeyError,TypeError):
        return None

def encode(percent, stage, eta):
    return PREFIX + json.dumps({"percent": percent, "stage": stage, "eta": eta})

def decode(line):
    if not line.startswith(PREFIX):
        return None
    try:
        payload = json.loads(line[len(PREFIX):])
        return int(payload["percent"]), str(payload["stage"]), payload["eta"]
    except (ValueError, KeyError, TypeError):
        return None

class Progress:
    def __init__(self, callback):
        self.callback = callback
        self.started = time.monotonic()
        self.value = 0
        self.eta_started = self.started
        self.eta_baseline = 0
        self.stage = ""

    def reset_eta(self, baseline):
        # Cache hits or already-separated stems skip the expensive first phase.
        self.eta_started = time.monotonic()
        self.eta_baseline = baseline

    def update(self, percent, stage):
        self.value = max(self.value, min(100, int(percent)))
        elapsed = time.monotonic() - self.eta_started
        done = self.value - self.eta_baseline
        total = 100 - self.eta_baseline
        eta = round(elapsed * (total-done)/done) if done >= 5 and elapsed >= 2 and total > 0 else None
        if self.value == 100:
            eta = 0
        self.stage = stage
        self.callback(self.value, stage, eta)

def separation_percent(message):
    # tqdm from Demucs: may emit carriage-return updates rather than lines.
    m = re.search(r"(\d{1,3})%\s*\|", message)
    return min(int(m.group(1)), 100) if m else None

def pitch_window_end(message, name):
    m = re.match(rf"{re.escape(name)}: completed ONNX window \d+ \(([0-9.]+) s\)$", message)
    return float(m.group(1)) if m else None

def quiet_info(message):
    """Hide only known optional-runtime noise in GUI, not from app.log."""
    if message.startswith(("MPS failure details", "MPS separation failed", "Traceback", "RuntimeError", "Error")):
        return False
    prefixes = (
        "scikit-learn version ", "WARNING:root:tflite-runtime is not installed.",
        "WARNING:root:Tensorflow is not installed.", "WARNING:root:Coremltools is not installed.",
        "Predicting MIDI for ", "import pkg_resources",
    )
    return (message.strip().startswith(prefixes)
            or ("resampy/filters.py:" in message and "pkg_resources is deprecated" in message)
            or separation_percent(message) is not None)
