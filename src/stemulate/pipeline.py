"""Orchestrate local transcription and create a self-describing export."""
from dataclasses import asdict
from datetime import datetime, timezone
import csv
import json
from pathlib import Path
import re
import shutil
import tempfile
import uuid
import numpy as np
from .domain import Config, STEMS, AUDIO_EXTS, Note
from . import models, cache
from .compat import cache_directory
from .progress import Progress, separation_percent, pitch_window_end
from .midi import write_midi
from .tab import export_tab

def discover(folder):
    if (folder/"manifest.json").is_file() and (folder/"stems").is_dir():
        folder = folder/"stems"
    found = {}
    for path in sorted(folder.iterdir()):
        name = path.stem.lower()
        if path.is_file() and path.suffix.lower() in AUDIO_EXTS and name in STEMS:
            if name in found:
                raise ValueError(f"Duplicate stem: {name}")
            found[name] = path
    if not found:
        raise ValueError("No named stems found; use drums, bass, guitar, piano, vocals, other.")
    return found

def export_groovee(project, target):
    """File-based adapter; does not assume Groovee has a particular API."""
    source = project / "midi" / "drums.mid"
    if not source.is_file():
        raise ValueError("No drum MIDI in this project.")
    if not target.is_dir():
        raise ValueError("Choose an existing Groovee folder.")
    destination = target / f"{project.name}-drums.mid"
    with source.open("rb") as src, destination.open("xb") as out:
        shutil.copyfileobj(src, out)
    return destination

def transcribe(cfg: Config, log=print, *, pitch_factory=models.PitchEngine,
               separator=models.separate, normalize=models.normalize, progress=lambda *_:None, stem_ready=lambda *_:None):
    cfg.validate()
    reporter = Progress(progress)
    reporter.update(0, "Preparing input")
    mapping = models.drum_mapping(cfg.drum_map)
    cfg.output.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", cfg.source.stem).strip("-")[:60] or "song"
    final = cfg.output / f"{slug}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix=".stemulate-", dir=cfg.output) as temp:
        root = Path(temp)
        work, result = root / "work", root / "result"
        work.mkdir()
        result.mkdir()
        for folder in ("stems", "midi", "tabs", "events"):
            (result / folder).mkdir()
        reused, cache_key = False, None
        if cfg.source.is_dir():
            paths, device = discover(cfg.source), "not used"
            reused = True
            log("Using supplied stems; no separation.")
        else:
            cached = None
            cache_root = cache_directory(cfg.output)
            if cfg.reuse_cache:
                reporter.update(2, "Checking stem cache")
                source_signature = cache.signature(cfg.source)
                cache_key = cache.key_for(cfg.source, cfg.separator)
                cached = cache.read_cache(cache_root, cache_key, cfg.separator, log)
                if cache.signature(cfg.source) != source_signature:
                    raise RuntimeError("Input file changed during cache lookup. Retry with a stable file.")
            if cached:
                paths, device = cached
                reused = True
            else:
                reporter.update(3, "Separating instruments")
                separating_stage = "Separating instruments"
                def separation_log(message):
                    nonlocal separating_stage
                    log(message)
                    if message.startswith("MPS separation failed"):
                        separating_stage = "Retrying separation on CPU"
                        reporter.update(reporter.value, separating_stage)
                    elif message.startswith("Separating with") and separating_stage != "Retrying separation on CPU":
                        separating_stage = "Separating instruments on " + ("MPS" if " on mps" in message else "CPU")
                        reporter.update(reporter.value, separating_stage)
                    pct = separation_percent(message)
                    if pct is not None:
                        reporter.update(3 + 40*pct/100, separating_stage)
                paths, device = separator(cfg.source, work, cfg, separation_log)
                if cfg.reuse_cache and cache.signature(cfg.source) == source_signature:
                    cache.write_cache(cache_root, cache_key, cfg.separator, paths, device, log)
        if reused:
            reporter.reset_eta(45)
        reporter.update(45, "Stems ready")
        pitch = None
        tracks, info = {}, {}
        selected = [name for name in STEMS if name in cfg.instruments and name in paths]
        unavailable = [name for name in cfg.instruments if name not in paths]
        if unavailable:
            log("Selected but unavailable stems: " + ", ".join(unavailable))
        if not selected:
            raise ValueError("None of the selected instruments are available in the source stems. Choose another stem or separation model.")
        # Export every available stem for future reuse, even if not transcribed this run.
        for name, source in paths.items():
            if name not in selected:
                normalize(source, result/"stems"/f"{name}.wav")
        for index, name in enumerate(selected):
            start_pct = 45 + 50*index/len(selected)
            width = 50/len(selected)
            reporter.update(start_pct, f"Transcribing {name}")
            log(f"Transcribing {name}…")
            wav = result / "stems" / f"{name}.wav"
            normalize(paths[name], wav)
            data, rate = models.load_mono(wav)
            duration = len(data)/rate
            engine = "silent stem"
            if not len(data) or np.max(np.abs(data)) < .0001:
                notes = []
            elif name == "drums":
                if cfg.drum_adapter:
                    notes = models.adapter_drums(cfg.drum_adapter, wav, mapping)
                    engine = "external drum adapter"
                else:
                    reduced = work / "drum-mono.wav"
                    normalize(wav, reduced, mono=True, rate=22050)
                    drum_data, drum_rate = models.load_mono(reduced)
                    notes = models.estimate_drums(drum_data, drum_rate, mapping)
                    engine = "experimental spectral-flux estimator"
            else:
                def pitch_log(message):
                    log(message)
                    end = pitch_window_end(message, name)
                    if end is not None and duration > 0:
                        reporter.update(start_pct + width*0.9*min(end/duration,1), f"Transcribing {name}")
                if pitch is None:
                    pitch = pitch_factory(cfg.pitch_runtime, pitch_log)
                tuning = cfg.guitar if name == "guitar" else cfg.bass if name == "bass" else None
                notes = pitch.notes(name, wav, tuning)
                engine = "Basic Pitch (isolated ONNX CPU; windowed)"
            # Never invent events after the recorded stem ends.
            notes = sorted([Note(n.start, min(n.end, duration), n.pitch, n.velocity)
                            for n in notes if n.start < duration], key=lambda n: (n.start, n.pitch))
            tracks[name] = notes
            write_midi(result / "midi" / f"{name}.mid", {name: notes}, cfg.bpm)
            with (result / "events" / f"{name}.csv").open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=["start", "end", "pitch", "velocity"])
                writer.writeheader()
                writer.writerows(asdict(n) for n in notes)
            info[name] = {"notes": len(notes), "engine": engine, "duration_seconds": duration,
                          "midi": f"midi/{name}.mid", "stem": f"stems/{name}.wav",
                          "events": f"events/{name}.csv"}
            if name in ("guitar", "bass"):
                tuning = cfg.guitar if name == "guitar" else cfg.bass
                info[name]["unplaced_tab_notes"] = export_tab(result / "tabs" / name, notes, tuning, cfg.max_fret)
                info[name]["tab"] = f"tabs/{name}.txt"
                info[name]["tab_events"] = f"tabs/{name}.tsv"
            stem_ready(name,wav.absolute(),(final/"stems"/f"{name}.wav").absolute())
            reporter.update(start_pct+width, f"Completed {name}")
        reporter.update(95, "Writing multitrack MIDI and manifest")
        if not tracks:
            raise RuntimeError("No recognized source stems returned.")
        write_midi(result / "midi" / "arrangement.mid", tracks, cfg.bpm)
        manifest = {"schema_version": 1, "source_name": cfg.source.name, "bpm": cfg.bpm,
                    "tempo_mode": "user specified, constant; no quantization", "separator": cfg.separator if cfg.source.is_file() else None,
                    "separation_device": device, "separation_reused": reused, "stem_cache_key": cache_key,
                    "selected_instruments": list(cfg.instruments), "available_stems": list(paths),
                    "pitch_runtime_requested": cfg.pitch_runtime,
                    "pitch_runtime_used": ("onnx" if getattr(pitch, "using_cpu", False) else "default") if pitch else None,
                    "tracks": info, "arrangement": "midi/arrangement.mid",
                    "guitar_tuning": cfg.guitar, "bass_tuning": cfg.bass, "max_fret": cfg.max_fret,
                    "drum_map": mapping, "warnings": ["Transcription is an estimate; residual other may include multiple instruments.",
                    "String/fret positions are inferred; exact fingering cannot be recovered.",
                    "Pitch bends and tempo changes are not exported.",
                    "Long stems use overlapping pitch windows; notes crossing windows may vary in estimated duration."] }
        if cfg.source.is_file() and cfg.separator == "htdemucs_6s":
            manifest["warnings"].append("Six-stem separation is experimental, especially piano.")
        if "drums" in tracks and not cfg.drum_adapter:
            manifest["warnings"].append("Drum estimator is experimental: one kick/snare/closed hat per onset; no tom/cymbal detail.")
        (result / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        result.rename(final)
    if cfg.groovee_dir and "drums" in tracks:
        try:
            log(f"Groovee MIDI copy: {export_groovee(final, cfg.groovee_dir)}")
        except (OSError, ValueError) as exc:
            log(f"Groovee copy failed, project saved: {exc}")
    log(f"Saved {final}")
    reporter.update(100, "Complete")
    return final
