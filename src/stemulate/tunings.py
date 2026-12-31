"""Open-string tunings in sounding pitch, ordered from low to high."""
import re

from .domain import BASS, GUITAR


GUITAR_PRESETS = {
    "Standard · 6 strings": GUITAR,
    "Drop D": (38, 45, 50, 55, 59, 64),
    "D standard": (38, 43, 48, 53, 57, 62),
    "E♭ standard": (39, 44, 49, 54, 58, 63),
    "Drop C": (36, 43, 48, 53, 57, 62),
    "C standard": (36, 41, 46, 51, 55, 60),
    "Drop B": (35, 42, 47, 52, 56, 61),
    "Open G": (38, 43, 50, 55, 59, 62),
    "Open D": (38, 45, 50, 54, 57, 62),
    "Open E": (40, 47, 52, 56, 59, 64),
    "DADGAD": (38, 45, 50, 55, 57, 62),
    "Standard · 7 strings": (35, *GUITAR),
    "Standard · 8 strings": (30, 35, *GUITAR),
}
BASS_PRESETS = {
    "Standard · 4 strings": BASS,
    "Drop D": (26, 33, 38, 43),
    "D standard": (26, 31, 36, 41),
    "E♭ standard": (27, 32, 37, 42),
    "Drop C": (24, 31, 36, 41),
    "C standard": (24, 29, 34, 39),
    "B standard · 4 strings": (23, 28, 33, 38),
    "Standard · 5 strings": (23, *BASS),
    "High C · 5 strings": (*BASS, 48),
    "Standard · 6 strings": (23, *BASS, 48),
}
NAMES = ("C", "C♯", "D", "E♭", "E", "F", "F♯", "G", "A♭", "A", "B♭", "B")
NATURALS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def format_tuning(pitches):
    return " ".join(f"{NAMES[pitch % 12]}{pitch // 12 - 1}" for pitch in pitches)


def parse_tuning(value, instrument):
    """Read MIDI numbers or note names, using scientific pitch notation (C4 = 60)."""
    tokens = re.split(r"\s*,\s*|\s+", value.strip())
    if not 1 <= len(tokens) <= 12:
        raise ValueError("Enter 1–12 open strings, low to high.")
    presets = BASS_PRESETS if instrument == "bass" else GUITAR_PRESETS
    reference = BASS[0] if instrument == "bass" else GUITAR[0]
    pitches = []
    bare = True
    for token in tokens:
        if token.isdecimal():
            pitch = int(token)
            bare = False
        else:
            match = re.fullmatch(r"([A-Ga-g])([#♯b♭]?)(-?\d+)?", token)
            if not match:
                raise ValueError(f"Invalid tuning note {token!r}. Use E2, F#2, Bb2 or a MIDI number.")
            letter, accidental, octave = match.groups()
            pitch = NATURALS[letter.upper()]
            pitch += {"": 0, "#": 1, "♯": 1, "b": -1, "♭": -1}[accidental]
            if octave is not None:
                pitch += 12 * (int(octave) + 1)
                bare = False
            elif pitches:
                pitch = pitches[-1] + (pitch - pitches[-1] - 1) % 12 + 1
            else:
                pitch = reference + (pitch - reference + 6) % 12 - 6
        if not 0 <= pitch <= 127:
            raise ValueError("Open strings must be within MIDI notes 0–127.")
        pitches.append(pitch)
    if bare:
        for preset in presets.values():
            if tuple(p % 12 for p in preset) == tuple(p % 12 for p in pitches):
                return preset
    return tuple(pitches)
