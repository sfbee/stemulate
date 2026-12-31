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
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", path,
            "-vn", "-ac", "1" if mono else "2"]
    if rate is not None:
        args.extend(["-ar", str(rate)])
    run([*args, "-c:a", "pcm_s16le", destination])

def encode_mp3(source, destination, bitrate):
    run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n", "-i", source,
         "-vn", "-c:a", "libmp3lame", "-b:a", f"{bitrate}k", destination])


def separate(path, stage, config, log):
    require("demucs", "models")
    os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
    from .process import run_child, ChildFailure
    import torch
    mps = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())
    cuda = bool(getattr(torch, "cuda", None) and torch.cuda.is_available())
    device = config.device
    if device == "auto":
        device = "cuda" if cuda else "mps" if mps else "cpu"
    if (device == "mps" and not mps) or (device == "cuda" and not cuda):
        log(f"{device.upper()} unavailable; using CPU.")
        device = "cpu"
    # The pinned PyTorch 2.5.1 MPS convolution implementation can reject
    # Demucs tensors even when PYTORCH_ENABLE_MPS_FALLBACK=1. Avoid a known
    # failed full separation attempt in Auto; explicit MPS remains opt-in.
    torch_version = str(getattr(torch, "__version__", "")).split("+", 1)[0]
    if config.device == "auto" and device == "mps" and platform.system() == "Darwin" and torch_version == "2.5.1":
        device = "cpu"
        log("Automatic device: using CPU for pinned PyTorch 2.5.1/Demucs on macOS; MPS convolution compatibility issue. Select MPS explicitly to experiment.")

    from .model_catalog import BUILTIN, status
    if config.separator not in BUILTIN and status(config.separator) != "Installed":
        raise ValueError(f"{config.separator} is not installed. Download it in Settings → Models.")
    mix = stage / "mix.wav"
    from .separation import prepare_mix
    settings = config.separation
    settings.validate()
    log(f"Mix preparation: {settings.resampler}, high-pass {settings.highpass_hz} Hz. "
        f"Demucs: {settings.shifts} shifts, {settings.overlap}% overlap, "
        f"segment {settings.segment or 'auto'}, peaks {settings.clip_mode}.")
    prepare_mix(path, mix, settings)
    raw = stage / "separated"
    def call(d):
        log(f"Separating with {config.separator} on {d}; first run may fetch model weights.")
        args = ["-n", config.separator, "-d", d, "-o", raw, *settings.demucs_args(), mix]
        module = "demucs.separate"
        if d != "cpu" and config.gpu_limit:
            module = "stemulate.gpu_worker"
            args = [d, config.gpu_limit, *args]
        run_child(module, args, log, label=f"Demucs {d}", env=os.environ.copy())
    try:
        call(device)
    except ChildFailure as exc:
        if device == "cpu":
            raise
        log(f"{device.upper()} failure details: {exc}")
        log(f"{device.upper()} separation failed; retrying on CPU.")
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

    def notes(self, name, path, tuning=None, *, sensitivity="standard"):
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
                                               "tuning": tuning, "sensitivity": sensitivity,
                                               "window_seconds": seconds}))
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

def single_note_bass(notes, data, rate, low=24, high=76):
    """Track the bass fundamental across short gaps in the detected notes."""
    if not notes or not len(data):
        return []
    hop = max(1, round(rate * .02))
    size = round(rate * .16)
    fft_size = 1 << (2 * size - 1).bit_length()
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(data, size // 2), size)[::hop]
    pitches = np.arange(low, high + 1)
    hz = 440 * 2 ** ((pitches - 69) / 12)
    bins = np.rint(hz[:, None] * np.arange(1, 7) * fft_size / rate).astype(int)
    bins = np.minimum(bins, fft_size // 2)
    weights = np.array([1., 1., .95, .8, .7, .6])
    scores = np.empty((len(frames), len(pitches)))
    window = np.hanning(size)
    for start in range(0, len(frames), 128):
        spectrum = np.abs(np.fft.rfft(frames[start:start+128] * window, n=fft_size))
        scores[start:start+len(spectrum)] = spectrum[:, bins] @ weights
    scores /= np.maximum(scores.max(axis=1, keepdims=True), 1e-8)

    # Measure silence on short, unsmeared blocks. Only bridge brief gaps
    # between detections, and never extend past the last detected release.
    step = hop / rate
    blocks = np.pad(data, (0, hop * len(frames) - len(data))).reshape(-1, hop)
    energy = np.sqrt(np.mean(blocks**2, axis=1))
    active = energy > max(np.max(energy) * .025, .0001)
    support = np.zeros(len(frames), dtype=bool)
    for note in notes:
        support[round(note.start / step):round(note.end / step)] = True
    active &= np.convolve(support, np.ones(9), mode="full")[4:4+len(frames)] > 0

    # Find the best continuous pitch path. Penalize transitions, especially
    # octave jumps caused by a strong second harmonic.
    cost = .9 + .04 * np.abs(pitches[:, None] - pitches)
    np.fill_diagonal(cost, 0)
    best = np.zeros(len(pitches))
    back = np.empty(scores.shape, dtype=np.int16)
    for i, row in enumerate(scores):
        values = best[:, None] - cost
        back[i] = np.argmax(values, axis=0)
        best = np.max(values, axis=0) + row
        best -= best.max()
    chosen = np.empty(len(frames), dtype=int)
    column = int(np.argmax(best))
    for i in range(len(frames) - 1, -1, -1):
        chosen[i] = pitches[column] if active[i] else -1
        column = back[i, column]

    # Preserve distinct same-pitch attacks, but avoid retriggering on each
    # harmonic change. Use the original detected velocities for playback.
    attacks = {}
    width = max(1, round(.025 * rate))
    for note in notes:
        onset = round(note.start * rate)
        before = data[max(0, onset-width):onset]
        after = data[onset:onset+width]
        if np.linalg.norm(after) > 1.4 * np.linalg.norm(before):
            attacks[round(note.start / step)] = note.start
    changes = set(np.flatnonzero(np.diff(chosen)) + 1)
    changes.update(i for i in attacks if 0 < i < len(chosen))
    boundaries = [0, *sorted(changes), len(chosen)]
    result = []
    for start, end in zip(boundaries, boundaries[1:]):
        pitch = int(chosen[start])
        if pitch < 0:
            continue
        a = attacks.get(start, start * step)
        b = min(attacks.get(end, end * step), len(data) / rate)
        overlaps = [n for n in notes if n.start < b and n.end > a]
        if not overlaps:
            continue
        a = max(a, min(n.start for n in overlaps))
        b = min(b, max(n.end for n in overlaps))
        if b - a >= .06:
            result.append(Note(a, b, pitch, max(n.velocity for n in overlaps)))
    return result


def estimate_key(tracks):
    weights = np.zeros(12)
    for name, notes in tracks.items():
        if name == "drums":
            continue
        for note in notes:
            weights[note.pitch % 12] += (note.end - note.start) * note.velocity
    return key_from_weights(weights)


def key_from_weights(weights):
    """Match pitch classes against Krumhansl–Kessler profiles."""
    if np.count_nonzero(weights) < 3 or np.ptp(weights) == 0:
        return None
    profiles = {
        "major": [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88],
        "minor": [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17],
    }
    scores = []
    for mode, profile in profiles.items():
        for root in range(12):
            score = np.corrcoef(weights, np.roll(profile, root))[0, 1]
            scores.append((score, root, mode))
    scores.sort(reverse=True)
    best, root, mode = scores[0]
    if not np.isfinite(best) or best < .5 or best - scores[1][0] < .05:
        return None
    names = ("C", "D♭", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B")
    if mode == "minor":
        names = ("C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "G♯", "A", "B♭", "B")
    return {"root": root, "mode": mode, "name": f"{names[root]} {mode}"}


def estimate_bpm(data, rate):
    """Estimate a constant pulse from recurring spectral changes."""
    if len(data) < 3 * rate or np.max(np.abs(data)) < 1e-4:
        return None
    hop = round(rate / 100)
    frames = np.lib.stride_tricks.sliding_window_view(data, 1024)[::hop]
    window = np.hanning(1024)
    flux = np.empty(len(frames))
    previous = np.zeros(513)
    for start in range(0, len(frames), 1024):
        block = frames[start:start+1024]
        spectrum = np.log1p(np.abs(np.fft.rfft(block * window)))
        change = np.diff(spectrum, axis=0, prepend=previous[None, :])
        flux[start:start+len(block)] = np.maximum(change, 0).sum(axis=1)
        previous = spectrum[-1]
    flux = np.maximum(0, flux - np.median(flux))
    flux -= flux.mean()
    power = np.dot(flux, flux)
    if power < 1e-6:
        return None
    # Compare the beat against its neighbors and multiples to reduce octave errors.
    ac = np.fft.irfft(np.abs(np.fft.rfft(flux, n=2*len(flux)))**2) / power
    lags = np.arange(round(60*rate/hop/220), round(60*rate/hop/55)+1)
    tempos = 60 * rate / hop / lags
    # Allow one analysis frame of jitter at each repetition.
    nearby = np.maximum.reduce([ac[lags + offset] for offset in (-1, 0, 1)])
    double = np.maximum.reduce([ac[2*lags + offset] for offset in (-1, 0, 1)])
    score = nearby + .5 * double
    score *= np.exp(-.5 * (np.log2(tempos/120) / 1.1)**2)
    peak = int(np.argmax(score))
    lag = int(lags[peak] + np.argmax(ac[lags[peak]-1:lags[peak]+2]) - 1)
    if ac[lag] < .12 or score[peak] < .15:
        return None
    left, center, right = ac[lag-1:lag+2]
    if center > max(left, right):
        lag += .5 * (left-right) / (left-2*center+right)
    return round(60 * rate / hop / lag, 2)


def _drum_peaks(strength, hop_seconds, spacing=.085):
    """Pick the strongest attack in each short, instrument-specific window."""
    threshold = max(float(np.percentile(strength, 95)) * .55, float(strength.max()) * .12, .01)
    peaks = np.flatnonzero((strength[1:-1] >= threshold)
                           & (strength[1:-1] > strength[:-2])
                           & (strength[1:-1] >= strength[2:])) + 1
    selected = []
    for index in peaks:
        if selected and (index - selected[-1]) * hop_seconds < spacing:
            if strength[index] > strength[selected[-1]]:
                selected[-1] = index
        else:
            selected.append(index)
    return selected


def estimate_drums(data, rate, mapping):
    """Estimate drum and metal attacks separately so simultaneous hits can coexist."""
    if len(data) < 1024 or float(np.max(np.abs(data))) < 1e-4:
        return []
    size, hop = 1024, 256
    step = hop / rate
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(data, size // 2), size)[::hop]
    window = np.hanning(size)
    freqs = np.fft.rfftfreq(size, 1/rate)
    bands = [(30, 95), (95, 320), (320, 1500), (1500, 4200), (4200, rate / 2)]
    masks = [(freqs >= lo) & (freqs < hi) for lo, hi in bands]
    levels = np.empty((len(frames), len(bands)))
    tom_attack = np.zeros(len(frames))
    previous = np.zeros((2, masks[1].sum()), dtype=complex)
    resonance = np.empty(len(frames))
    for start in range(0, len(frames), 1024):
        fft = np.fft.rfft(frames[start:start+1024] * window)
        spectrum = np.abs(fft)
        rows = slice(start, start + len(spectrum))
        # Predict the phase of ringing partials and measure new energy
        # against it. A new strike can cancel an existing tom's tail.
        partials = np.vstack((previous, fft[:, masks[1]]))
        expected = partials[1:-1] * np.exp(1j * np.angle(partials[1:-1] * partials[:-2].conj()))
        tom_attack[rows] = np.linalg.norm(partials[2:] - expected, axis=1)
        previous = partials[-2:]
        for col, mask in enumerate(masks):
            levels[rows, col] = np.linalg.norm(spectrum[:, mask], axis=1)
        resonance[rows] = freqs[masks[1]][np.argmax(spectrum[:, masks[1]], axis=1)]
    low, body, mid, upper, metal = levels.T
    delay = max(1, round(.035 / step))
    def attack(signal):
        return np.maximum(0, signal - np.pad(signal[:-delay], (delay, 0)))

    def tail(signal, index, start, end):
        part = signal[index+round(start/step):index+round(end/step)]
        return float(np.median(part)) if len(part) else 0

    notes = []
    def add(index, kind, strength, duration=.09):
        t = index * step
        if t < len(data) / rate:
            velocity = min(127, round(25 + 102 * strength[index] / strength.max()))
            notes.append(Note(t, min(t + duration, len(data)/rate), mapping[kind], velocity))

    drum = attack(low + body + .6 * mid)
    drum *= np.minimum(1, (low + body + mid) / np.maximum(1e-8, metal + upper))
    hits = _drum_peaks(drum, step)
    candidates = {}
    for i in _drum_peaks(tom_attack, step, .030):
        j = min(i + 1, len(body) - 1)
        if body[j] < 3 * (mid[j] + upper[j]) or low[j] > .65 * body[j]:
            continue
        if tail(body, j, .025, .05) < .1 * body[j]:
            continue
        pitch = resonance[j]
        candidates[i] = "low_tom" if pitch < 135 else "mid_tom" if pitch < 190 else "high_tom"
    # Only relax the normal spacing for a run of resonant attacks.
    toms = {}
    for first, second in zip(candidates, list(candidates)[1:]):
        if (second - first) * step < .085:
            toms[first] = candidates[first]
            toms[second] = candidates[second]
    for i, kind in toms.items():
        add(i, kind, tom_attack, duration=.025)
    for i in hits:
        if any(abs(i - tom) * step < .045 for tom in toms):
            continue
        if low[i] > .65 * body[i]:
            kind = "kick"
        elif body[i] > 3.5 * (mid[i] + upper[i]) and tail(body, i, .06, .12) > .25 * body[i]:
            pitch = resonance[i]
            kind = "low_tom" if pitch < 135 else "mid_tom" if pitch < 190 else "high_tom"
        else:
            kind = "snare"
        add(i, kind, drum)

    brightness = metal + .45 * upper
    bright = attack(brightness)
    loud = np.percentile(metal, 95)
    for i in _drum_peaks(bright, step):
        peak = brightness[i]
        if peak < .05 * (body[i] + low[i]) or peak < .01 * brightness.max():
            continue
        sustain = tail(brightness, i, .10, .16) / max(peak, 1e-8)
        ringing = tail(brightness, i, .24, .32) / max(peak, 1e-8)
        # Snare wires have a bright attack but usually decay quickly.
        if any(abs(i - hit) * step < .045 and body[hit] > low[hit] for hit in hits):
            if sustain < .55 and ringing < .4:
                continue
        if ringing > .35 and sustain > .5:
            kind = "crash" if peak > loud else "ride"
        elif sustain > .35:
            kind = "open_hat"
        else:
            kind = "closed_hat"
        add(i, kind, bright)
    return sorted(notes, key=lambda n: (n.start, n.pitch))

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
