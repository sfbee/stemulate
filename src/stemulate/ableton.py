"""Build a Live 12 Session View set beside a section export."""
from copy import deepcopy
from collections import defaultdict
import gzip
from itertools import count
import json
import math
import sys
from pathlib import Path
import tempfile
import wave
import xml.etree.ElementTree as ET
from .midi import read_section_midi


def default_live_template():
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        for app in sorted(folder.glob("Ableton Live 12*.app")):
            path = app / "Contents/App-Resources/Builtin/Templates/DefaultLiveSet.als"
            if path.is_file():
                return path
    for folder in Path("C:/ProgramData/Ableton").glob("Live 12*"):
        path = folder / "Resources/Builtin/Templates/DefaultLiveSet.als"
        if path.is_file():
            return path
    raise ValueError("Choose DefaultLiveSet.als from your Ableton Live 12 installation.")


def _values(parent, **fields):
    for key, value in fields.items():
        ET.SubElement(parent, key, Value=str(value))


def _clip_path(folder, filename, suffix):
    relative = Path(filename)
    path = (folder / relative).resolve()
    if relative.is_absolute() or not path.is_relative_to(folder) or path.suffix.lower() != suffix:
        raise ValueError(f"Invalid section clip path: {relative}")
    return path


def _clip(folder, published_folder, section, instrument, rate, color, follow, midi):
    source = section["clips"][instrument]
    if midi:
        path = _clip_path(folder, source["midi"], ".mid")
        notes, _, _ = read_section_midi(path)
        duration = float(source.get("duration_beats", section["duration_beats"]))
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid MIDI clip duration.")
        if notes:
            duration = max(duration, max(note.end for note in notes))
        clip = ET.Element("MidiClip", Id="0", Time="0")
    else:
        relative = Path(source["audio"])
        path = _clip_path(folder, relative, ".wav")
        with wave.open(str(path), "rb") as wav:
            frames = wav.getnframes()
            if wav.getframerate() != rate or frames != section["end_frame"] - section["start_frame"]:
                raise ValueError(f"Section length or sample rate mismatch: {relative}")
        duration = frames / rate
        clip = ET.Element("AudioClip", Id="0", Time="0")
    _values(clip, LomId=0, LomIdView=0, CurrentStart=0, CurrentEnd=duration)
    _values(ET.SubElement(clip, "Loop"), LoopStart=0, LoopEnd=duration, StartRelative=0,
            LoopOn="false", OutMarker=duration, HiddenLoopStart=0, HiddenLoopEnd=duration)
    _values(clip, Name=f'{section["name"]} - {instrument}', Annotation="", Color=color,
            LaunchMode=0, LaunchQuantisation=0)
    signatures = ET.SubElement(ET.SubElement(clip, "TimeSignature"), "TimeSignatures")
    _values(ET.SubElement(signatures, "RemoteableTimeSignature", Id="0"),
            Numerator=4, Denominator=4, Time=0)
    ET.SubElement(ET.SubElement(clip, "Envelopes"), "Envelopes")
    _values(ET.SubElement(clip, "ScrollerTimePreserver"), LeftTime=0, RightTime=duration)
    _values(ET.SubElement(clip, "TimeSelection"), AnchorTime=0, OtherTime=0)
    _values(clip, Legato="false", Ram="false")
    _values(ET.SubElement(clip, "GrooveSettings"), GrooveId=-1)
    _values(clip, Disabled="false", VelocityAmount=0)
    clip.append(deepcopy(follow))
    _values(ET.SubElement(clip, "Grid"), FixedNumerator=1, FixedDenominator=16,
            GridIntervalPixel=20, Ntoles=2, SnapToGrid="true", Fixed="false")
    _values(clip, FreezeStart=0, FreezeEnd=0, IsWarped=str(midi).lower(), TakeId=0)
    if midi:
        _midi_notes(clip, notes)
        return clip
    stat = path.stat()
    sample = ET.SubElement(clip, "SampleRef")
    # Section exports can sit outside a Live project. Use the final absolute
    # path even when the audio is still in the temporary export directory.
    _values(ET.SubElement(sample, "FileRef"), RelativePathType=0, RelativePath="",
            Path=(published_folder / relative).as_posix(), Type=2 if sys.platform == "darwin" else 1,
            LivePackName="", LivePackId="", OriginalFileSize=stat.st_size, OriginalCrc=0, SourceHint="")
    _values(sample, LastModDate=int(stat.st_mtime))
    ET.SubElement(sample, "SourceContext")
    _values(sample, SampleUsageHint=0, DefaultDuration=frames, DefaultSampleRate=rate)
    onsets = ET.SubElement(clip, "Onsets")
    ET.SubElement(onsets, "UserOnsets")
    _values(onsets, HasUserOnsets="false")
    _values(clip, WarpMode=0, GranularityTones=30, GranularityTexture=65, FluctuationTexture=25,
            TransientResolution=6, TransientLoopMode=2, TransientEnvelope=100,
            ComplexProFormants=100, ComplexProEnvelope=128, Sync="true", HiQ="true", Fade="false")
    _values(ET.SubElement(clip, "Fades"), FadeInLength=0, FadeOutLength=0,
            ClipFadesAreInitialized="true")
    _values(clip, PitchCoarse=0, PitchFine=0, SampleVolume=1)
    markers = ET.SubElement(clip, "WarpMarkers")
    ET.SubElement(markers, "WarpMarker", Id="0", SecTime="0", BeatTime="0")
    ET.SubElement(markers, "WarpMarker", Id="1", SecTime=str(duration),
                  BeatTime=str(source.get("duration_beats", section["duration_beats"])))
    ET.SubElement(clip, "SavedWarpMarkersForStretched")
    _values(clip, MarkersGenerated="false", IsSongTempoMaster="false")
    return clip


def _midi_notes(clip, notes):
    data = ET.SubElement(clip, "Notes")
    keys = ET.SubElement(data, "KeyTracks")
    by_pitch = defaultdict(list)
    for note_id, note in enumerate(notes, 1):
        by_pitch[note.pitch].append((note_id, note))
    for index, pitch in enumerate(sorted(by_pitch)):
        key = ET.SubElement(keys, "KeyTrack", Id=str(index))
        events = ET.SubElement(key, "Notes")
        for note_id, note in by_pitch[pitch]:
            ET.SubElement(events, "MidiNoteEvent", Time=str(note.start),
                          Duration=str(note.end - note.start), Velocity=str(note.velocity),
                          VelocityDeviation="0", OffVelocity="64", Probability="1",
                          IsEnabled="true", NoteId=str(note_id))
        _values(key, MidiKey=pitch)
    ET.SubElement(ET.SubElement(data, "PerNoteEventStore"), "EventLists")
    ET.SubElement(data, "NoteProbabilityGroups")
    _values(ET.SubElement(data, "ProbabilityGroupIdGenerator"), NextId=1)
    _values(ET.SubElement(data, "NoteIdGenerator"), NextId=len(notes) + 1)
    _values(clip, BankSelectCoarse=-1, BankSelectFine=-1, ProgramChange=-1)


def _session(root, folder, published_folder, arrangement, midi):
    live = root.find("LiveSet")
    tracks = live.find("Tracks")
    scenes = live.find("Scenes")
    prototype = tracks.find("MidiTrack" if midi else "AudioTrack")
    scene = scenes.find("Scene")
    bpm = arrangement["bpm"]
    sections = arrangement["sections"]
    instruments = arrangement["instruments"]
    rate = arrangement["sample_rate"]
    if (arrangement["schema_version"] != 1 or arrangement["time_signature"] != [4, 4]
            or not 20 <= bpm <= 300 or not math.isfinite(bpm) or rate <= 0
            or not sections or not instruments or len(set(instruments)) != len(instruments)):
        raise ValueError("Invalid section arrangement.")
    if midi:
        instruments = [name for name in instruments
                       if any("midi" in section["clips"].get(name, {}) for section in sections)]
        if not instruments:
            raise ValueError("No MIDI section clips found. Export sections from a transcribed project.")
    key = arrangement.get("key")
    scale = live.find("ScaleInformation")
    if key and scale is not None:
        scale.find("Root").set("Value", str(key["root"]))
        scale.find("Name").set("Value", "1" if key["mode"] == "minor" else "0")
    main = live.find("MainTrack")
    tempo = main.find("DeviceChain/Mixer/Tempo")
    tempo.find("Manual").set("Value", str(bpm))
    target = tempo.find("AutomationTarget").get("Id")
    for envelope in main.findall("AutomationEnvelopes/Envelopes/AutomationEnvelope"):
        if envelope.find("EnvelopeTarget/PointeeId").get("Value") == target:
            for event in envelope.findall("Automation/Events/FloatEvent"):
                event.set("Value", str(bpm))

    scenes.clear()
    for index, section in enumerate(sections):
        row = deepcopy(scene)
        row.set("Id", str(index))
        row.find("Name").set("Value", section["name"])
        row.find("Tempo").set("Value", str(bpm))
        scenes.append(row)

    # Track and automation IDs share Live's global counter. Slot IDs are local.
    counter = live.find("NextPointeeId")
    ids = count(int(counter.get("Value")))
    for track in list(tracks):
        if track.tag in ("AudioTrack", "MidiTrack"):
            tracks.remove(track)
    for index, instrument in enumerate(instruments):
        track = deepcopy(prototype)
        track.set("Id", str(next(ids)))
        # Live stores MIDI controller targets as ControllerTargets.0 through
        # ControllerTargets.130, with global IDs just like automation targets.
        replacements = {}
        for node in track.iter():
            if "Id" in node.attrib and (node.tag == "Pointee" or node.tag.endswith("Target")
                                         or node.tag.startswith("ControllerTargets.")):
                old = node.get("Id")
                replacements[old] = str(next(ids))
                node.set("Id", replacements[old])
        for ref in track.iter("PointeeId"):
            if ref.get("Value") in replacements:
                ref.set("Value", replacements[ref.get("Value")])
        for field in ("UserName", "EffectiveName"):
            track.find(f"Name/{field}").set("Value", instrument)
        color = str((index * 7 + 20) % 70)
        track.find("Color").set("Value", color)
        main_slots = track.find("DeviceChain/MainSequencer/ClipSlotList")
        for slots in track.iter("ClipSlotList"):
            blank = slots.find("ClipSlot")
            slots.clear()
            for row, section in enumerate(sections):
                slot = deepcopy(blank)
                slot.set("Id", str(row))
                kind = "midi" if midi else "audio"
                if slots is main_slots and kind in section["clips"].get(instrument, {}):
                    clip = _clip(folder, published_folder, section, instrument, rate, color,
                                 scene.find("FollowAction"), midi)
                    if midi and key:
                        if instrument != "drums":
                            clip_scale = ET.SubElement(clip, "ScaleInformation")
                            _values(clip_scale, Root=key["root"], Name=1 if key["mode"] == "minor" else 0)
                        _values(clip, IsInKey=str(instrument != "drums").lower())
                    slot.find("ClipSlot/Value").append(clip)
                slots.append(slot)
        tracks.insert(index, track)
    counter.set("Value", str(next(ids)))
    live.find("HighlightedTrackIndex").set("Value", "0")


def export_project_set(project, *, midi=False, template=None):
    """Use the saved layout, including one full-length scene for whole songs."""
    project = Path(project).expanduser().resolve()
    manifest = json.loads((project / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("split_sections"):
        return export_ableton_set(project / "section-clips", midi=midi, template=template)
    if not midi and manifest.get("audio_format") == "mp3":
        from .sections import export_sections, next_section_folder
        folder = export_sections(project, output=next_section_folder(project),
                                 instruments=list(manifest["tracks"]), bars_per_clip=10**9,
                                 live_template=template or default_live_template())
        return folder / "Stemulate.als"
    bpm = manifest["bpm"]
    beats_per_second = 1_000_000 / round(60_000_000 / bpm)
    clips = {}
    rate, frames = 0, 0
    for name, track in manifest["tracks"].items():
        if midi and "midi" in track:
            clips[name] = {"midi": track["midi"], "duration_beats": track["duration_seconds"] * beats_per_second}
        elif not midi and "stem" in track:
            path = _clip_path(project, track["stem"], ".wav")
            with wave.open(str(path), "rb") as wav:
                if rate and (rate, frames) != (wav.getframerate(), wav.getnframes()):
                    raise ValueError("Full-song WAV stems must share a sample rate and frame count.")
                frames = wav.getnframes()
                rate = wav.getframerate()
            clips[name] = {"audio": track["stem"],
                           "duration_beats": frames / rate * beats_per_second}
    if not clips:
        raise ValueError("This project has no MIDI stems." if midi else "This project has no WAV stems.")
    section = {"name": "Whole song", "clips": clips, "start_frame": 0,
               "end_frame": frames,
               "duration_beats": max(c["duration_beats"] for c in clips.values())}
    arrangement = {"schema_version": 1, "bpm": bpm, "time_signature": [4, 4],
                   "sample_rate": rate or 1_000_000, "key": manifest.get("key"),
                   "instruments": list(clips), "sections": [section]}
    return _publish_set(project, arrangement, template, project, midi)


def export_ableton_set(folder, *, template=None, published_folder=None, midi=False):
    """Publish a new set without replacing a previous export."""
    folder = Path(folder).expanduser().resolve()
    arrangement = json.loads((folder / "arrangement.json").read_text(encoding="utf-8"))
    return _publish_set(folder, arrangement, template, published_folder or folder, midi)


def _publish_set(folder, arrangement, template, published_folder, midi):
    with gzip.open(template or default_live_template(), "rb") as stream:
        root = ET.parse(stream).getroot()
    if (not root.get("MinorVersion", "").startswith("12.")
            or root.find(".//Tracks//AudioClip") is not None
            or root.find(".//Tracks//MidiClip") is not None):
        raise ValueError("Select the blank Live 12 DefaultLiveSet.als template.")
    try:
        _session(root, folder, published_folder, arrangement, midi)
    except (AttributeError, KeyError, TypeError, IndexError, wave.Error, EOFError) as exc:
        raise ValueError(f"Invalid section clips or Live 12 template: {exc}") from exc
    name = "Stemulate-MIDI" if midi else "Stemulate"
    output = folder / f"{name}.als"
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        staged = Path(temp) / output.name
        with gzip.open(staged, "wb") as stream:
            ET.ElementTree(root).write(stream, encoding="UTF-8", xml_declaration=True)
        for number in count(2):
            try:
                output.hardlink_to(staged)
                return output
            except FileExistsError:
                output = folder / f"{name}-{number}.als"
