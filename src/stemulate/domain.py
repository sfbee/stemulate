from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from .separation import DEFAULT, Separation
from .model_catalog import CATALOG

AUDIO_EXTS = {".wav", ".mp3", ".flac", ".aiff", ".aif", ".m4a", ".ogg", ".aac"}

def is_appledouble(path: Path) -> bool:
    """macOS AppleDouble sidecar names are metadata, not source audio."""
    return path.name.startswith("._")

MP3_BITRATES = (64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
DEVICES = ("auto", "cpu", "mps", "cuda")
STEMS = ("drums", "bass", "guitar", "piano", "vocals", "other")
PROGRAMS = {"bass": 33, "guitar": 27, "piano": 0, "vocals": 53, "other": 0}
GUITAR = (40, 45, 50, 55, 59, 64)
BASS = (28, 33, 38, 43)

@dataclass(frozen=True)
class Note:
    start: float
    end: float
    pitch: int
    velocity: int

    def __post_init__(self):
        if not (isfinite(self.start) and isfinite(self.end) and 0 <= self.start < self.end):
            raise ValueError("Invalid note times")
        if not (isinstance(self.pitch, int) and 0 <= self.pitch <= 127 and isinstance(self.velocity, int) and 1 <= self.velocity <= 127):
            raise ValueError("Invalid MIDI pitch or velocity")

@dataclass
class Config:
    source: Path
    output: Path
    bpm: float = 120
    device: str = "auto"
    separator: str = "htdemucs_6s"
    pitch_runtime: str = "cpu"
    guitar: tuple[int, ...] = GUITAR
    bass: tuple[int, ...] = BASS
    max_fret: int = 24
    drum_map: Path | None = None
    drum_adapter: Path | None = None
    groovee_dir: Path | None = None
    instruments: tuple[str, ...] = STEMS
    reuse_cache: bool = True
    stem_format: str = "both"
    auto_bpm: bool = False
    auto_guitar: bool = False
    auto_bass: bool = False
    auto_instruments: bool = False
    limit_playable_range: bool = False
    pitch_sensitivity: str = "standard"
    single_note_bass: bool = True
    split_sections: bool = False
    replace_project: Path | None = None

    separation: Separation = DEFAULT
    audio_format: str = "wav"
    mp3_bitrate: int = 320
    gpu_limit: int = 0

    def validate(self):
        self.separation.validate()
        if self.audio_format not in ("wav", "mp3") or self.mp3_bitrate not in MP3_BITRATES:
            raise ValueError("Choose WAV or MP3 with a supported bitrate.")
        if type(self.gpu_limit) is not int or not (self.gpu_limit == 0 or 10 <= self.gpu_limit <= 100):
            raise ValueError("Choose automatic GPU memory or a limit from 10 to 100 percent.")
        if self.replace_project is not None:
            if self.replace_project.parent.resolve() != self.output.resolve():
                raise ValueError("The replacement project must be inside the output library.")
            if self.source.resolve().is_relative_to(self.replace_project.resolve()):
                raise ValueError("Choose a different destination to preserve the source project.")
        if self.pitch_sensitivity not in ("low", "standard", "high"):
            raise ValueError("Choose low, standard or high pitch sensitivity.")
        if self.stem_format not in ("wav", "midi", "both"):
            raise ValueError("Choose WAV, MIDI or both.")
        if not self.instruments or len(set(self.instruments)) != len(self.instruments) or set(self.instruments) - set(STEMS):
            raise ValueError("Select at least one valid instrument.")
        if not self.source.exists():
            raise ValueError("Choose an existing local audio file or stem folder.")
        if self.source.is_file() and is_appledouble(self.source):
            raise ValueError("This is a macOS AppleDouble metadata file. Choose the actual audio file without the ._ prefix.")
        if self.source.is_file() and self.source.suffix.lower() not in AUDIO_EXTS:
            raise ValueError("Unsupported audio extension.")
        if not (self.source.is_file() or self.source.is_dir()):
            raise ValueError("Input must be a regular file or directory.")
        if not 20 <= self.bpm <= 300:
            raise ValueError("BPM must be between 20 and 300.")
        if self.device not in DEVICES or self.pitch_runtime not in ("auto", "cpu"):
            raise ValueError("Unknown device or pitch runtime.")
        if self.separator not in CATALOG:
            raise ValueError("Unknown separation model.")
        if not 1 <= self.max_fret <= 36:
            raise ValueError("Maximum fret must be 1–36.")
        for tuning in (self.guitar, self.bass):
            if not 1 <= len(tuning) <= 12 or any(not isinstance(x, int) or not 0 <= x <= 127 for x in tuning):
                raise ValueError("Tunings must contain 1–12 MIDI pitches from low to high.")
        if self.groovee_dir is not None and not self.groovee_dir.is_dir():
            raise ValueError("Groovee export folder must already exist.")
