"""A short, isolated pitch reference for the note inspector."""
import numpy as np


def note_pcm(note, rate, channels=1):
    duration = min(1.5, max(.15, note.end - note.start))
    time = np.arange(round(duration * rate)) / rate
    frequency = 440 * 2 ** ((note.pitch - 69) / 12)
    envelope = np.minimum(1, np.minimum(time / .008, (duration - time) / .035))
    samples = np.sin(2 * np.pi * frequency * time) * envelope
    return np.repeat(samples * (9000 * note.velocity / 127), channels).astype("<i2").tobytes()
