"""Experimental song section export from existing, synchronized PCM WAV stems.

No separation, transcription, time stretching or source modification.
"""
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import re
import tempfile
import wave

import numpy as np

from .domain import Note, STEMS
from .midi import read_section_midi, write_midi
from .output import publish_directory


@dataclass(frozen=True)
class Section:
    name: str
    start: int  # sample frame, inclusive
    end: int    # sample frame, exclusive
    instruments: tuple[str, ...] = ()


@dataclass(frozen=True)
class Stem:
    path: Path
    rate: int
    frames: int
    channels: int


def inspect_stems(project):
    folder = project / "stems" if (project / "stems").is_dir() else project
    found = {}
    for path in sorted(folder.iterdir()):
        name = path.stem.lower()
        if name not in STEMS or path.suffix.lower() != ".wav" or not path.is_file():
            continue
        if name in found:
            raise ValueError(f"Duplicate WAV stem: {name}")
        with wave.open(str(path), "rb") as wav:
            if wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
                raise ValueError(f"{path.name} must be 16-bit PCM WAV; use Stemulate's normalized stems.")
            stem = Stem(path, wav.getframerate(), wav.getnframes(), wav.getnchannels())
        if stem.frames <= 0:
            raise ValueError(f"Empty WAV stem: {path.name}")
        found[name] = stem
    if not found:
        raise ValueError("No named PCM WAV stems found (drums, bass, guitar, piano, vocals, other).")
    if len({(s.rate, s.frames) for s in found.values()}) != 1:
        raise ValueError("Stems must share sample rate and frame count. Align them before exporting sections.")
    return {name: found[name] for name in STEMS if name in found}


def bar_grid(frames, rate, bpm):
    # Use the same rounded SMF tempo as the existing MIDI exporter.
    seconds_per_bar = 4 * round(60_000_000 / bpm) / 1_000_000
    stride = seconds_per_bar * rate
    count = math.ceil(frames / stride)
    grid = [0]
    for i in range(1, count):
        frame = round(i * stride)
        if grid[-1] < frame < frames:
            grid.append(frame)
    return grid + [frames]


def read_exact(wav, frames):
    data = wav.readframes(frames)
    if len(data) != frames * wav.getnchannels() * wav.getsampwidth():
        raise ValueError("WAV data is truncated; export aborted.")
    return data


def bar_energies(stems, grid):
    """Per-stem log RMS per bar: simple contrast cues, not semantic labels."""
    values = np.empty((len(grid) - 1, len(stems)))
    for col, stem in enumerate(stems.values()):
        with wave.open(str(stem.path), "rb") as wav:
            for row, (start, end) in enumerate(zip(grid, grid[1:])):
                samples = np.frombuffer(read_exact(wav, end - start), dtype="<i2").astype(np.float32)
                rms = float(np.sqrt(np.mean((samples / 32768.0) ** 2)))
                values[row, col] = np.log10(max(rms, 0.0001))
    return values


def contrast_boundaries(energies, *, min_bars=4, max_bars=16):
    """Find strong changes between local averages; split long gaps evenly.

    Returns bar indices (zero-based, end-exclusive). No beat or label inference.
    """
    count = len(energies)
    candidates = []
    for i in range(1, count):
        if i < min_bars or count - i < min_bars:
            continue
        before = energies[max(0, i - 2):i].mean(axis=0)
        after = energies[i:min(count, i + 2)].mean(axis=0)
        score = float(np.sqrt(np.mean((before - after) ** 2)))
        candidates.append((score, i))
    boundaries = [0, count]
    if candidates:
        scores = np.array([score for score, _ in candidates])
        med = np.median(scores)
        threshold = max(0.15, med + 2.5 * np.median(np.abs(scores - med)))
        for score, i in sorted(candidates, key=lambda pair: (-pair[0], pair[1])):
            if score >= threshold and all(abs(i - b) >= min_bars for b in boundaries):
                boundaries.append(i)
    boundaries.sort()
    result = [0]
    for a, b in zip(boundaries, boundaries[1:]):
        pieces = math.ceil((b - a) / max_bars)
        result.extend(a + round((b - a) * j / pieces) for j in range(1, pieces + 1))
    return result


def selected_sections(markers, frames, rate):
    """Explicit ranges may leave gaps. Preserve source timing and reject overlaps."""
    sections = []
    for marker in markers:
        if not isinstance(marker, dict) or not isinstance(marker.get("name"), str) or not marker["name"].strip():
            raise ValueError("Name each selection.")
        start, end = marker.get("start_seconds"), marker.get("end_seconds")
        if any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end)):
            raise ValueError("Selections need start and end times in seconds.")
        if not 0 <= start < end <= frames / rate + .5 / rate:
            raise ValueError("Selection is outside the recording.")
        first, last = round(start * rate), min(frames, round(end * rate))
        if first >= last:
            raise ValueError("Selection must span at least one sample.")
        names = marker.get("instruments", [])
        if not isinstance(names, list) or any(name not in STEMS for name in names) or len(set(names)) != len(names):
            raise ValueError("Choose valid instruments for each selection.")
        sections.append(Section(marker["name"].strip(), first, last, tuple(names)))
    sections.sort(key=lambda item: item.start)
    if not sections or any(a.end > b.start for a, b in zip(sections, sections[1:])):
        raise ValueError("Add at least one selection and keep ranges from overlapping.")
    return sections


def manual_sections(path, frames, rate, bpm):
    markers = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(markers, list) or not markers:
        raise ValueError("Markers must be a nonempty array of named section starts.")
    if any(isinstance(marker, dict) and "end_seconds" in marker for marker in markers):
        return selected_sections(markers, frames, rate)
    starts, names = [], []
    seconds_per_bar = 4 * round(60_000_000 / bpm) / 1_000_000
    for marker in markers:
        if not isinstance(marker, dict) or not isinstance(marker.get("name"), str) or not marker["name"].strip():
            raise ValueError("Each marker needs a nonempty name.")
        if ("start_bar" in marker) == ("start_seconds" in marker):
            raise ValueError("Each marker needs exactly one of start_bar or start_seconds.")
        if "start_bar" in marker:
            bar = marker["start_bar"]
            if type(bar) is not int or bar < 1:
                raise ValueError("start_bar must be a positive, one-based integer.")
            seconds = (bar - 1) * seconds_per_bar
        else:
            seconds = marker["start_seconds"]
            if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
                raise ValueError("start_seconds must be a finite nonnegative number.")
        if seconds >= frames / rate:
            raise ValueError("Markers must be inside the recording.")
        frame = round(seconds * rate)
        if frame >= frames or (starts and frame <= starts[-1]):
            raise ValueError("Markers must be strictly increasing and inside the recording.")
        starts.append(frame)
        names.append(marker["name"].strip())
    if starts[0] != 0:
        raise ValueError("The first marker must start at zero seconds or bar 1.")
    return [Section(name, a, b) for name, a, b in zip(names, starts, starts[1:] + [frames])]


def plan_sections(stems, bpm, markers=None, bars_per_clip=None, *, midi_notes=None):
    if midi_notes is None:
        stem = next(iter(stems.values()))
        frames, rate = stem.frames, stem.rate
    else:
        frames, rate, notes = midi_notes
    if markers is not None:
        return manual_sections(Path(markers), frames, rate, bpm), "manual"
    grid = bar_grid(frames, rate, bpm)
    if bars_per_clip is not None:
        if type(bars_per_clip) is not int or bars_per_clip < 1:
            raise ValueError("Bars per clip must be a positive integer.")
        boundaries = list(range(0, len(grid) - 1, bars_per_clip)) + [len(grid) - 1]
        mode = "fixed-bars"
    elif midi_notes is not None:
        # Compare per-instrument note activity across bars without audio.
        activity = np.zeros((len(grid) - 1, len(notes)))
        for col, track in enumerate(notes.values()):
            for note in track:
                row = np.searchsorted(grid, note.start * rate, side="right") - 1
                if row < len(activity):
                    activity[row, col] += note.velocity / 127
        boundaries = contrast_boundaries(np.log1p(activity))
        mode = "midi-contrast"
    else:
        boundaries = contrast_boundaries(bar_energies(stems, grid))
        mode = "energy-contrast"
    return [Section(f"Section {i:02d}", grid[a], grid[b])
            for i, (a, b) in enumerate(zip(boundaries, boundaries[1:]), 1)], mode


def load_notes(project, names, manifest):
    notes = {}
    for name in names:
        path = project / "events" / f"{name}.csv"
        if not path.is_file():
            if manifest.get("stem_format") != "wav" and name in manifest.get("tracks", {}):
                raise ValueError(f"Missing event CSV for transcribed {name}: {path}")
            continue
        with path.open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            if not {"start", "end", "pitch", "velocity"} <= set(reader.fieldnames or []):
                raise ValueError(f"Invalid event CSV: {path}")
            try:
                notes[name] = sorted(
                    [Note(float(row["start"]), float(row["end"]), int(row["pitch"]), int(row["velocity"]))
                     for row in reader], key=lambda n: (n.start, n.pitch))
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid event in {path}: {exc}") from exc
    return notes


def slice_notes(notes, section, rate, *, drums=False):
    start, end = section.start / rate, section.end / rate
    return [Note(max(n.start, start) - start, min(n.end, end) - start, n.pitch, n.velocity)
            for n in notes if n.start < end and n.end > start and (not drums or n.start >= start)]


def slice_wav(stem, section, destination):
    with wave.open(str(stem.path), "rb") as source, wave.open(str(destination), "wb") as target:
        target.setnchannels(stem.channels)
        target.setsampwidth(2)
        target.setframerate(stem.rate)
        source.setpos(section.start)
        remaining = section.end - section.start
        while remaining:
            count = min(remaining, 65536)
            target.writeframesraw(read_exact(source, count))
            remaining -= count


def next_section_folder(parent):
    folder = parent / "section-clips"
    number = 1
    while folder.exists():
        number += 1
        folder = parent / f"section-clips-{number}"
    return folder


def midi_source(folder):
    notes = {}
    duration = 0
    for name in STEMS:
        path = folder / f"{name}.mid"
        if not path.is_file():
            continue
        events, seconds, tempo = read_section_midi(path)
        notes[name] = [Note(n.start * 60 / tempo, n.end * 60 / tempo, n.pitch, n.velocity)
                       for n in events]
        duration = max(duration, seconds)
    if not notes or duration <= 0:
        raise ValueError("Choose a folder containing named Stemulate MIDI stems.")
    return notes, duration


def export_sections(project, *, output=None, bpm=None, markers=None, bars_per_clip=None,
                    live_template=None, live_midi=False, instruments=None, overwrite=False, selections=None, _pcm=None):
    """Stage section clips before publishing a new or explicitly replaced directory."""
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        raise ValueError("Choose an existing Stemulate project or named WAV stem folder.")
    if sum(item is not None for item in (markers, bars_per_clip, selections)) > 1:
        raise ValueError("Choose one section method.")
    output = Path(output).expanduser() if output is not None else project / "section-clips"
    if output.is_symlink():
        raise ValueError("Choose a regular output folder.")
    output = output.resolve()
    if output.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {output}. Choose a new --output.")
    midi_folder = project / "midi" if (project / "midi").is_dir() else project
    manifest_path = project / "manifest.json"
    if project.name == "midi" and (project.parent / "manifest.json").is_file():
        manifest_path = project.parent / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    if not isinstance(manifest, dict) or not isinstance(manifest.get("tracks", {}), dict):
        raise ValueError("Expected a Stemulate manifest object with a track mapping.")
    if bpm is None:
        bpm = manifest.get("bpm")
    if type(bpm) not in (int, float) or not math.isfinite(bpm) or not 20 <= bpm <= 300:
        raise ValueError("Supply --bpm (20–300) or a project with a valid manifest BPM.")
    bpm = float(bpm)
    beats_per_second = 1_000_000 / round(60_000_000 / bpm)
    midi_only = live_midi or manifest.get("stem_format") == "midi" or midi_folder == project and any(
        (project / f"{name}.mid").is_file() for name in STEMS)
    if midi_only and any((midi_folder / f"{name}.mid").is_file() for name in STEMS):
        notes, duration = midi_source(midi_folder)
        if instruments is not None:
            notes = {name: notes[name] for name in instruments}
        for name in notes:
            duration = max(duration, manifest.get("tracks", {}).get(name, {}).get("duration_seconds", 0))
        rate = 1_000_000
        frames = round(duration * rate)
        stems = {}
        if selections is None:
            sections, mode = plan_sections(stems, bpm, markers, bars_per_clip, midi_notes=(frames, rate, notes))
    else:
        if _pcm is None and manifest.get("audio_format") == "mp3":
            from .models import normalize
            with tempfile.TemporaryDirectory(prefix="stemulate-pcm-") as folder:
                pcm = Path(folder)
                for name in STEMS:
                    source = project / "stems" / f"{name}.mp3"
                    if source.is_file() and (instruments is None or name in instruments):
                        normalize(source, pcm / f"{name}.wav")
                return export_sections(project, output=output, bpm=bpm, markers=markers,
                                       bars_per_clip=bars_per_clip, live_template=live_template,
                                       live_midi=live_midi, instruments=instruments, overwrite=overwrite,
                                       selections=selections, _pcm=pcm)
        stems = inspect_stems(_pcm or project)
        if instruments is not None:
            stems = {name: stems[name] for name in instruments}
        first = next(iter(stems.values()))
        rate, frames = first.rate, first.frames
        notes = load_notes(project, stems, manifest)
        if selections is None:
            sections, mode = plan_sections(stems, bpm, markers, bars_per_clip)
        if midi_only:
            if not notes:
                raise ValueError("No MIDI notes found. Transcribe the stems before exporting MIDI clips.")
            stems = {}
    if selections is not None:
        sections, mode = selected_sections(selections, frames, rate), "waveform"
    available = stems or notes
    for section in sections:
        if section.instruments and not set(section.instruments).intersection(available):
            raise ValueError(f"No available instruments in {section.name}.")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".stemulate-sections-", dir=output.parent) as temp:
        stage = Path(temp) / "sections"
        stage.mkdir()
        arrangement = {
            "schema_version": 1, "source_name": manifest.get("source_name", project.name),
            "bpm": bpm, "time_signature": [4, 4], "sample_rate": rate,
            "key": manifest.get("key"),
            "duration_frames": frames,
            "method": mode, "instruments": [], "sections": [],
            "warnings": [
                "Constant 4/4 tempo grid assumes the first downbeat is at zero. "
                "Automatic boundaries are suggestions, not verse/chorus recognition.",
                "MIDI is sliced from existing notes; pitched notes crossing boundaries are retriggered "
                "at the next clip start; drum tails are not retriggered.",
            ],
        }
        if stems:
            arrangement["warnings"].append("Audio is unwarped, sample-exact PCM. Verify clip length and Warp settings in Live.")
        for index, section in enumerate(sections, 1):
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", section.name).strip("-")[:64] or "section"
            folder = stage / f"{index:03d}-{slug}"
            folder.mkdir()
            duration = (section.end - section.start) / rate
            clips = {}
            for name in available:
                if section.instruments and name not in section.instruments:
                    continue
                clip = {}
                if name in stems:
                    wav = folder / f"{name}.wav"
                    slice_wav(stems[name], section, wav)
                    clip["audio"] = wav.relative_to(stage).as_posix()
                if name in notes:
                    midi = folder / f"{name}.mid"
                    write_midi(midi, {name: slice_notes(notes[name], section, rate, drums=name == "drums")},
                               bpm, duration_seconds=duration, key=arrangement["key"])
                    clip["midi"] = midi.relative_to(stage).as_posix()
                clips[name] = clip
            arrangement["sections"].append({
                "scene_index": index, "name": section.name,
                "start_frame": section.start, "end_frame": section.end,
                "start_seconds": section.start / rate, "end_seconds": section.end / rate,
                "duration_seconds": duration,
                "start_beat": section.start / rate * beats_per_second,
                "duration_beats": duration * beats_per_second,
                "clips": clips,
            })
        # Reusable suggestions: rename/move these and export again to a new folder.
        arrangement["instruments"] = [name for name in available if any(name in row["clips"] for row in arrangement["sections"])]
        (stage / "arrangement.json").write_text(json.dumps(arrangement, indent=2) + "\n", encoding="utf-8")
        editable = [{"name": s.name, "start_seconds": s.start / rate} for s in sections]
        has_gaps = (sections[0].start != 0 or sections[-1].end != frames or
                    any(a.end != b.start for a, b in zip(sections, sections[1:])))
        if selections is not None or has_gaps or any(s.instruments for s in sections):
            for item, section in zip(editable, sections):
                item["end_seconds"] = section.end / rate
                item["instruments"] = list(section.instruments)
        (stage / "markers.json").write_text(json.dumps(editable, indent=2) + "\n", encoding="utf-8")
        if live_template is not None:
            from .ableton import export_ableton_set
            export_ableton_set(stage, template=live_template, published_folder=output, midi=live_midi)
        publish_directory(stage, output, overwrite=overwrite, marker="arrangement.json", source=project)
    return output
