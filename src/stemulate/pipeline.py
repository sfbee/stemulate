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

def prepare_stems(cfg, work, log, reporter, separator=models.separate):
    """Share separation and verified cache lookup with pre-transcription analysis."""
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
    return paths, device, reused, cache_key


def transcribe(cfg: Config, log=print, *, pitch_factory=models.PitchEngine,
               separator=models.separate, normalize=models.normalize, progress=lambda *_:None, stem_ready=lambda *_:None):
    cfg.validate()
    reporter = Progress(progress)
    reporter.update(0, "Preparing input")
    save_audio = cfg.stem_format != "midi"
    transcribe_notes = cfg.stem_format != "wav"
    mapping = models.drum_mapping(cfg.drum_map) if transcribe_notes else None
    cfg.output.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", cfg.source.stem).strip("-")[:60] or "song"
    final = cfg.output / f"{slug}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix=".stemulate-", dir=cfg.output) as temp:
        root = Path(temp)
        work, result = root / "work", root / "result"
        work.mkdir()
        result.mkdir()
        if save_audio:
            (result / "stems").mkdir()
        if transcribe_notes:
            for folder in ("midi", "tabs", "events"):
                (result / folder).mkdir()
        paths, device, reused, cache_key = prepare_stems(cfg, work, log, reporter, separator)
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
        bpm = cfg.bpm
        tempo_mode = "user specified"
        if cfg.auto_bpm and (transcribe_notes or cfg.split_sections):
            reporter.update(45, "Detecting tempo")
            source = paths.get("drums", paths[selected[0]])
            preview = work / "tempo.wav"
            normalize(source, preview, mono=True, rate=22050)
            detected = models.estimate_bpm(*models.load_mono(preview))
            if detected is None:
                tempo_mode = "automatic fallback"
                log(f"No clear pulse detected. Using fallback tempo of {bpm:g} BPM.")
            else:
                bpm = detected
                tempo_mode = "automatic"
                log(f"Detected tempo: {bpm:g} BPM.")
        # Export every available stem for future reuse, even if not transcribed this run.
        for name, source in paths.items():
            if cfg.stem_format == "both" and name not in selected:
                normalize(source, result/"stems"/f"{name}.wav")
        for index, name in enumerate(selected):
            start_pct = 45 + 50*index/len(selected)
            width = 50/len(selected)
            action = "Transcribing" if transcribe_notes else "Exporting"
            reporter.update(start_pct, f"{action} {name}")
            log(f"{action} {name}…")
            wav = (result / "stems" if save_audio else work) / f"{name}.wav"
            normalize(paths[name], wav)
            if save_audio:
                stem_ready(name, wav.absolute(), (final/"stems"/f"{name}.wav").absolute())
            if not transcribe_notes:
                info[name] = {"stem": f"stems/{name}.wav", "engine": "WAV"}
                reporter.update(start_pct+width, f"Completed {name}")
                continue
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
                    engine = "experimental multiband drum estimator"
            else:
                def pitch_log(message):
                    log(message)
                    end = pitch_window_end(message, name)
                    if end is not None and duration > 0:
                        reporter.update(start_pct + width*0.9*min(end/duration,1), f"Transcribing {name}")
                if pitch is None:
                    pitch = pitch_factory(cfg.pitch_runtime, pitch_log)
                tuning = cfg.guitar if name == "guitar" else cfg.bass if name == "bass" else None
                notes = pitch.notes(name, wav, tuning, sensitivity=cfg.pitch_sensitivity)
                engine = "Basic Pitch (isolated ONNX CPU; windowed)"
            # Never invent events after the recorded stem ends.
            notes = sorted([Note(n.start, min(n.end, duration), n.pitch, n.velocity)
                            for n in notes if n.start < duration], key=lambda n: (n.start, n.pitch))
            excluded = 0
            if cfg.limit_playable_range and name in ("guitar", "bass"):
                tuning = cfg.guitar if name == "guitar" else cfg.bass
                playable = [n for n in notes if any(0 <= n.pitch - string <= cfg.max_fret for string in tuning)]
                excluded = len(notes) - len(playable)
                notes = playable
                log(f"{name}: excluded {excluded} notes outside the playable range.")
            if name == "bass" and cfg.single_note_bass and notes:
                count = len(notes)
                notes = models.single_note_bass(notes, data, rate)
                log(f"Bass cleanup: {count} detected notes, {len(notes)} single-note events.")
                engine += " · single-note bass"
            tracks[name] = notes
            with (result / "events" / f"{name}.csv").open("w", newline="", encoding="utf-8") as out:
                writer = csv.DictWriter(out, fieldnames=["start", "end", "pitch", "velocity"])
                writer.writeheader()
                writer.writerows(asdict(n) for n in notes)
            info[name] = {"notes": len(notes), "engine": engine, "duration_seconds": duration,
                          "midi": f"midi/{name}.mid",
                          "events": f"events/{name}.csv"}
            if save_audio:
                info[name]["stem"] = f"stems/{name}.wav"
            if name in ("guitar", "bass"):
                tuning = cfg.guitar if name == "guitar" else cfg.bass
                info[name]["excluded_out_of_range"] = excluded
                info[name]["unplaced_tab_notes"] = export_tab(result / "tabs" / name, notes, tuning, cfg.max_fret)
                info[name]["tab"] = f"tabs/{name}.txt"
                info[name]["tab_events"] = f"tabs/{name}.tsv"
            reporter.update(start_pct+width, f"Completed {name}")
        reporter.update(95, "Writing multitrack MIDI and manifest" if tracks else "Writing manifest")
        if tracks:
            key = models.estimate_key(tracks)
            log(f"Estimated key: {key['name']}" if key else "Key undetermined.")
            for name, notes in tracks.items():
                write_midi(result / "midi" / f"{name}.mid", {name: notes}, bpm, key=key,
                           duration_seconds=info[name]["duration_seconds"] if not save_audio else None)
            write_midi(result / "midi" / "arrangement.mid", tracks, bpm,
                       key=key,
                       duration_seconds=max(t["duration_seconds"] for t in info.values()) if not save_audio else None)
        manifest = {"schema_version": 1, "source_name": cfg.source.name, "bpm": bpm,
                    "tempo_mode": f"{tempo_mode}, constant; no quantization", "separator": cfg.separator if cfg.source.is_file() else None,
                    "separation_device": device, "separation_reused": reused, "stem_cache_key": cache_key,
                    "stem_format": cfg.stem_format,
                    "split_sections": cfg.split_sections,
                    "selected_instruments": list(cfg.instruments),
                    "available_stems": list(paths) if cfg.stem_format == "both" else selected if save_audio else [],
                    "pitch_runtime_requested": cfg.pitch_runtime,
                    "pitch_sensitivity": cfg.pitch_sensitivity,
                    "single_note_bass": cfg.single_note_bass,
                    "limit_playable_range": cfg.limit_playable_range,
                    "pitch_runtime_used": ("onnx" if getattr(pitch, "using_cpu", False) else "default") if pitch else None,
                    "tracks": info,
                    "guitar_tuning": cfg.guitar, "bass_tuning": cfg.bass, "max_fret": cfg.max_fret,
                    "drum_map": mapping, "warnings": ["Transcription is an estimate; residual other may include multiple instruments.",
                    "String/fret positions are inferred; exact fingering cannot be recovered.",
                    "Pitch bends and tempo changes are not exported.",
                    "Long stems use overlapping pitch windows; notes crossing windows may vary in estimated duration."] }
        if tracks:
            manifest["key"] = key
            manifest["arrangement"] = "midi/arrangement.mid"
        else:
            manifest["warnings"] = []
        if cfg.source.is_file() and cfg.separator == "htdemucs_6s":
            manifest["warnings"].append("Six-stem separation is experimental, especially piano.")
        if "drums" in tracks and not cfg.drum_adapter:
            manifest["warnings"].append("Drum classes are estimated. Check toms, cymbals and simultaneous hits by ear.")
        (result / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        if cfg.split_sections:
            from .sections import export_sections
            reporter.update(97, "Exporting song sections")
            export_sections(result, instruments=selected)
        result.rename(final)
    if cfg.groovee_dir and "drums" in tracks:
        try:
            log(f"Groovee MIDI copy: {export_groovee(final, cfg.groovee_dir)}")
        except (OSError, ValueError) as exc:
            log(f"Groovee copy failed, project saved: {exc}")
    log(f"Saved {final}")
    reporter.update(100, "Complete")
    return final
