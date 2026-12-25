"""Adapters use supplied audio only. No song searching or downloading."""
import importlib.util
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import wave
import numpy as np
from .domain import Note, STEMS

PROFILES = {
    "bass": (24, 76, .45, .25, 80),
    "guitar": (36, 100, .50, .30, 80),
    "piano": (21, 108, .50, .30, 70),
    "vocals": (36, 96, .45, .30, 110),
    "other": (21, 108, .55, .35, 100),
}
GM_DRUMS = {"kick": 36, "snare": 38, "rim": 40, "closed_hat": 42, "pedal_hat": 44,
            "open_hat": 46, "low_tom": 45, "mid_tom": 47, "high_tom": 50,
            "crash": 49, "ride": 51, "ride_bell": 53}

def require(module, extra):
    if importlib.util.find_spec(module) is None:
        raise RuntimeError(f"Missing {module}. Install Stemulate with the [{extra}] extra.")

def run(args):
    try:
        p = subprocess.run([str(a) for a in args], check=False, capture_output=True, text=True)
    except OSError as e:
        raise RuntimeError(f"Could not run {args[0]}: {e}") from e
    if p.returncode:
        raise RuntimeError(f"{args[0]} failed: {p.stderr[-3000:] or p.stdout[-3000:]}")
    return p.stdout

def normalize(path, destination, mono=False, rate=44100):
    if not shutil.which("ffmpeg"):
        raise RuntimeError("FFmpeg not found. Install it and make sure it is on PATH.")
    run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", path,
         "-vn", "-ac", "1" if mono else "2", "-ar", str(rate), "-c:a", "pcm_s16le", destination])

def separate(path, stage, config, log):
    require("demucs", "models")
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    from .process import run_child, ChildFailure
    import torch
    mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
    device = "mps" if config.device == "mps" or (config.device == "auto" and mps) else "cpu"
    # The pinned PyTorch 2.5.1 MPS convolution implementation can reject
    # Demucs tensors even when PYTORCH_ENABLE_MPS_FALLBACK=1. Avoid a known
    # failed full separation attempt in Auto; explicit MPS remains opt-in.
    torch_version = str(getattr(torch, "__version__", "")).split("+", 1)[0]
    if config.device == "auto" and device == "mps" and platform.system() == "Darwin" and torch_version == "2.5.1":
        device = "cpu"
        log("Automatic device: using CPU for pinned PyTorch 2.5.1/Demucs on macOS; MPS convolution compatibility issue. Select MPS explicitly to experiment.")

    mix = stage / "mix.wav"
    normalize(path, mix)
    raw = stage / "separated"
    def call(d):
        log(f"Separating with {config.separator} on {d}; first run may fetch model weights.")
        run_child("demucs.separate", ["-n", config.separator, "-d", d, "-o", raw, mix], log,
                  label=f"Demucs {d}", env=os.environ.copy())
    try:
        call(device)
    except ChildFailure as exc:
        if device != "mps":
            raise
        log(f"MPS failure details: {exc}")
        log("MPS separation failed; retrying on CPU.")
        shutil.rmtree(raw, ignore_errors=True)
        device = "cpu"
        call(device)
    root = raw / config.separator / "mix"
    stems = {k: root / f"{k}.wav" for k in STEMS if (root / f"{k}.wav").is_file()}
    expected = {"drums", "bass", "vocals", "other"} | ({"guitar", "piano"} if config.separator == "htdemucs_6s" else set())
    if set(stems) != expected:
        raise RuntimeError(f"Demucs returned incomplete stems: {sorted(stems)}")
    return stems, device

def load_mono(path):
    with wave.open(str(path), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("Expected PCM16 WAV")
        rate = w.getframerate()
        count = w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32)
    return data.reshape(-1, count).mean(axis=1) / 32768, rate

class PitchEngine:
    """Run each pitched stem in its own process; a crash cannot kill the UI."""
    def __init__(self, runtime, log):
        require("basic_pitch", "models")
        self.runtime = runtime
        self.log = log
        self.using_cpu = True

    def notes(self, name, path, tuning=None):
        import tempfile
        from .process import run_child, ChildFailure
        # Avoid oversubscribing native BLAS/Numba thread pools on long recordings.
        env = os.environ.copy()
        for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS", "NUMBA_NUM_THREADS"):
            env[key] = "1"
        with tempfile.TemporaryDirectory(prefix="stemulate-pitch-job-") as folder:
            request = Path(folder) / "request.json"
            response = Path(folder) / "response.json"
            for seconds, retry in ((45, False), (10, True)):
                request.write_text(json.dumps({"stem": name, "audio": str(path.resolve()),
                                               "tuning": tuning, "window_seconds": seconds}))
                if retry:
                    response.unlink(missing_ok=True)
                    # Bypass native LLVM/Numba JIT on machines where it fails.
                    env["NUMBA_DISABLE_JIT"] = "1"
                    self.log(f"{name}: retrying with 10-second ONNX windows and Numba JIT disabled.")
                try:
                    run_child("stemulate.pitch_worker", [request, response], self.log,
                              label=f"Basic Pitch {name}", env=env)
                except ChildFailure as exc:
                    self.log(str(exc))
                    if retry:
                        raise RuntimeError(f"Basic Pitch could not transcribe {name} after a CPU retry. "
                                           f"See the app log for the native error. {exc}") from exc
                    continue
                return [Note(**event) for event in json.loads(response.read_text())]
        raise RuntimeError("Pitch inference failed.")

def drum_mapping(path):
    mapping = GM_DRUMS.copy()
    if path:
        custom = json.loads(path.read_text())
        if not isinstance(custom, dict) or set(custom) - set(mapping):
            raise ValueError("Drum map must be a JSON object of supported class names.")
        if any(type(v) is not int or not 0 <= v <= 127 for v in custom.values()):
            raise ValueError("Drum pitches must be integer MIDI notes 0–127.")
        mapping.update(custom)
    return mapping

def estimate_drums(data, rate, mapping):
    """Experimental spectral-flux detector; at most one class per onset."""
    if len(data) < 1024 or float(np.max(np.abs(data))) < 1e-4:
        return []
    size, hop = 1024, 256
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(data, (size//2, size//2)), size)[::hop]
    window = np.hanning(size)
    # Block the FFT to bound temporary memory on longer files.
    spec = np.empty((len(frames), size//2+1), dtype=np.float32)
    for offset in range(0, len(frames), 2048):
        spec[offset:offset+2048] = np.abs(np.fft.rfft(frames[offset:offset+2048] * window))
    flux = np.maximum(0, np.diff(np.log1p(spec), axis=0, prepend=0)).sum(axis=1)
    threshold = max(float(np.median(flux) + 3 * np.median(np.abs(flux - np.median(flux)))),
                    float(np.max(flux)) * .11, .01)
    freqs = np.fft.rfftfreq(size, 1/rate)
    notes, last = [], -1.
    peak_flux = max(float(flux.max()), 1e-8)
    for i in range(1, len(flux)-1):
        t = i*hop/rate
        if flux[i] < threshold or flux[i] < max(flux[i-1], flux[i+1]) or t-last < .055 or t >= len(data)/rate:
            continue
        energy = spec[i]**2
        total = float(energy.sum()) + 1e-12
        low = float(energy[freqs < 180].sum())/total
        high = float(energy[freqs > 4500].sum())/total
        kind = "kick" if low > .50 else "closed_hat" if high > .42 else "snare"
        velocity = max(1, min(127, round(25 + 102 * flux[i]/peak_flux)))
        notes.append(Note(t, min(t+.09, len(data)/rate), mapping[kind], velocity))
        last = t
    return notes

def adapter_drums(config_path, wav, mapping):
    """A trusted, user-configured argv adapter accepts a local WAV and returns JSON events."""
    cfg = json.loads(config_path.read_text())
    argv = cfg.get("argv")
    if not isinstance(argv, list) or not argv or any(not isinstance(x, str) for x in argv) or "{audio}" not in argv:
        raise ValueError("Drum adapter config needs argv with a standalone {audio} argument.")
    events = json.loads(run([str(wav) if x == "{audio}" else x for x in argv]))
    if not isinstance(events, list):
        raise ValueError("Drum adapter must return a JSON array.")
    return [Note(float(e["start"]), float(e["end"]), mapping[e["class"]], e["velocity"]) for e in events]
