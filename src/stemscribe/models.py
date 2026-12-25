"""Adapters use supplied audio only. No song searching or downloading."""
import importlib.util
import json
import os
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
        raise RuntimeError(f"Missing {module}. Install StemScribe with the [{extra}] extra.")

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
    import torch
    mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
    device = "mps" if config.device == "mps" or (config.device == "auto" and mps) else "cpu"
    mix = stage / "mix.wav"
    normalize(path, mix)
    raw = stage / "separated"
    def call(d):
        log(f"Separating with {config.separator} on {d}; first run may fetch model weights.")
        run([sys.executable, "-m", "demucs.separate", "-n", config.separator, "-d", d, "-o", raw, mix])
    try:
        call(device)
    except RuntimeError:
        if device != "mps":
            raise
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
    def __init__(self, runtime, log):
        require("basic_pitch", "models")
        from basic_pitch import ICASSP_2022_MODEL_PATH, FilenameSuffix, build_icassp_2022_model_path
        from basic_pitch.inference import Model, predict
        self.predict = predict
        self.cpu_path = build_icassp_2022_model_path(FilenameSuffix.onnx)
        self.log = log
        self.using_cpu = runtime == "cpu"
        try:
            self.model = Model(self.cpu_path if self.using_cpu else ICASSP_2022_MODEL_PATH)
        except Exception:
            if self.using_cpu:
                raise
            self.fallback(Model)
    def fallback(self, model_cls):
        self.log("Default pitch runtime failed; retrying with the bundled ONNX model.")
        self.model = model_cls(self.cpu_path)
        self.using_cpu = True
    def notes(self, name, path, tuning=None):
        low, high, onset, frame, minimum = PROFILES[name]
        if tuning:
            low = min(low, min(tuning))
        def hz(n): return 440 * 2 ** ((n - 69) / 12)
        def infer():
            return self.predict(path, self.model, onset_threshold=onset, frame_threshold=frame,
                                minimum_note_length=minimum, minimum_frequency=hz(low), maximum_frequency=hz(high))[2]
        try:
            events = infer()
        except Exception:
            if self.using_cpu:
                raise
            from basic_pitch.inference import Model
            self.fallback(Model)
            events = infer()
        return [Note(float(s), float(e), int(p), max(1, min(127, round(float(a)*127))))
                for s, e, p, a, _ in events if e > s >= 0]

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
