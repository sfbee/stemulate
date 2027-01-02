"""Pre-transcription measurements. No MIDI or project is written."""
from pathlib import Path
import tempfile

import numpy as np

from .domain import Config
from .models import estimate_bpm, key_from_weights, load_mono, normalize
from .pipeline import discover, prepare_stems
from .progress import Progress
from .tunings import BASS_PRESETS, GUITAR_PRESETS, format_tuning


def pitch_histogram(data, rate, low=21, high=96):
    """Measure persistent fundamentals, discounting isolated harmonics."""
    size = round(rate * .24)
    if len(data) < size or np.max(np.abs(data)) < 1e-4:
        return {}
    frames = np.lib.stride_tricks.sliding_window_view(data, size)[::round(rate * .10)]
    fft_size = 1 << (size * 2 - 1).bit_length()
    window = np.hanning(size)
    pitches = np.arange(low, high + 1)
    fundamentals = 440 * 2 ** ((pitches - 69) / 12)
    bins = np.rint(fundamentals[:, None] * np.arange(1, 6) * fft_size / rate).astype(int)
    bins = np.minimum(bins, fft_size // 2)
    counts = np.zeros(len(pitches), dtype=int)
    floor = max(.0001, np.max(np.abs(data)) * .01)
    for start in range(0, len(frames), 128):
        block = frames[start:start+128]
        spectrum = np.abs(np.fft.rfft(block * window, n=fft_size))
        harmonics = spectrum[:, bins]
        scores = harmonics @ np.array([1, .8, .65, .45, .3])
        # A subharmonic needs evidence beyond the loudest partial.
        scores *= np.minimum(1, harmonics[:, :, 0] / np.maximum(1e-9, harmonics.max(axis=2)) * 4)
        peaks = scores.argmax(axis=1)
        active = np.sqrt(np.mean(block**2, axis=1)) > floor
        counts += np.bincount(peaks[active], minlength=len(pitches))
    return {int(p): int(n) for p, n in zip(pitches, counts) if n}


def tuning_suggestion(histogram, instrument, strings):
    if not histogram:
        return None
    minimum = max(2, sum(histogram.values()) * .01)
    stable = [pitch for pitch, count in histogram.items() if count >= minimum]
    if not stable:
        return None
    lowest = min(stable)
    presets = BASS_PRESETS if instrument == "bass" else GUITAR_PRESETS
    candidates = [(name, pitches) for name, pitches in presets.items()
                  if len(pitches) == strings and min(pitches) <= lowest]
    if not candidates:
        return lowest, None, None
    name, pitches = max(candidates, key=lambda item: min(item[1]))
    return lowest, name, pitches


def active_instruments(sources):
    """Reject silent or very faint separated stems, retaining available named inputs."""
    levels = {}
    for name, path in sources.items():
        data, _ = load_mono(path)
        levels[name] = float(np.sqrt(np.mean(data**2))) if len(data) else 0
    threshold = max(.0001, max(levels.values(), default=0) * .02)
    return [name for name, level in levels.items() if level >= threshold]


def detect_tuning(data, rate, instrument, strings):
    low, high = (21, 67) if instrument == "bass" else (30, 88)
    return tuning_suggestion(pitch_histogram(data, rate, low, high), instrument, strings)


def analyze(cfg: Config, mode, *, instrument=None):
    """Analyze one song or a folder of named stems using temporary audio."""
    cfg.validate()
    if mode not in ("tempo", "pitch", "tuning", "instruments"):
        raise ValueError("Choose tempo, pitch, tuning or instruments.")
    with tempfile.TemporaryDirectory(prefix="stemulate-analysis-") as temp:
        work = Path(temp)
        if cfg.source.is_dir():
            sources = discover(cfg.source)
        elif mode in ("tuning", "instruments"):
            sources, _, _, _ = prepare_stems(cfg, work, lambda _: None, Progress(lambda *_: None))
        else:
            sources = {"mix": cfg.source}

        def audio(name, rate):
            wav = work / f"analysis-{name}.wav"
            normalize(sources[name], wav, mono=True, rate=rate)
            return load_mono(wav)

        if mode == "instruments":
            if cfg.source.is_dir():
                names = list(sources)
            else:
                names = active_instruments(sources)
            if not names:
                return "No active instrument stems detected. Choose instruments manually.", {}
            return "Available stems · " + ", ".join(n.capitalize() for n in names), {"instruments": names}

        if mode == "tempo":
            for name in sorted(sources, key=lambda name: name != "drums"):
                bpm = estimate_bpm(*audio(name, 22050))
                if bpm is not None:
                    return f"Estimated tempo · {bpm:g} BPM", {"bpm": bpm}
            return "No clear pulse detected. Enter the tempo manually.", {}

        if mode == "tuning" and instrument and instrument not in sources:
            return f"No {instrument} stem found. Choose a {instrument} stem or a compatible separation model.", {}
        results = []
        suggestions = {}
        combined = np.zeros(12 * 11, dtype=int)
        for name in sources:
            if name == "drums" or (mode == "tuning" and name not in ("guitar", "bass")):
                continue
            if instrument and name != instrument:
                continue
            if mode == "pitch" and name != "mix" and name not in cfg.instruments:
                continue
            low, high = {"bass": (21, 67), "guitar": (30, 88)}.get(name, (21, 96))
            histogram = pitch_histogram(*audio(name, 8000), low, high)
            if not histogram:
                continue
            if mode == "pitch":
                dominant = max(histogram, key=histogram.get)
                weights = np.zeros(12)
                for pitch, count in histogram.items():
                    weights[pitch % 12] += count
                    combined[pitch] += count
                key = key_from_weights(weights)
                results.append(f"{name.capitalize()} · Dominant pitch {format_tuning([dominant])} "
                               f"(MIDI {dominant}) · {key['name'] if key else 'Key undetermined'}")
            else:
                tuning = cfg.guitar if name == "guitar" else cfg.bass
                candidate = tuning_suggestion(histogram, name, len(tuning))
                if candidate:
                    lowest, preset, pitches = candidate
                    label = f"{name.capitalize()} · Lowest recurring pitch {format_tuning([lowest])}"
                    if pitches:
                        label += f" · One compatible preset {preset} ({format_tuning(pitches)})"
                        suggestions[name] = pitches
                    results.append(label)
        if not results:
            return "No stable pitched audio found. For tuning, use guitar or bass stems.", {}
        if mode == "pitch":
            dominant = int(combined.argmax())
            key = key_from_weights(combined.reshape(-1, 12).sum(axis=0))
            summary = f"{format_tuning([dominant])} (MIDI {dominant}) · {key['name'] if key else 'Key undetermined'}"
            return "\n".join(results), {"pitch": summary}
        if mode == "tuning":
            results.append("Several tunings may fit. The lowest played note cannot establish the open strings.")
        return "\n".join(results), suggestions
