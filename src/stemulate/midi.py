"""Standard MIDI File type 1; seconds preserved against user-supplied tempo."""
from math import isfinite
import struct
from pathlib import Path
from .domain import Note, PROGRAMS

PPQ = 480


def read_section_midi(path: Path):
    """Return notes in beats, duration in seconds and the recorded tempo."""
    from io import BytesIO

    def take(stream, size):
        data = stream.read(size)
        if len(data) != size:
            raise ValueError(f"Truncated MIDI file: {path.name}")
        return data

    def delta(stream):
        value = 0
        for _ in range(4):
            byte = take(stream, 1)[0]
            value = value * 128 + (byte & 127)
            if byte < 128:
                return value
        raise ValueError("Invalid MIDI variable-length integer.")

    stream = BytesIO(path.read_bytes())
    header, size, fmt, tracks, ppq = struct.unpack(">4sIHHH", take(stream, 14))
    if (header, size, fmt, tracks) != (b"MThd", 6, 1, 2) or not 0 < ppq < 32768:
        raise ValueError(f"Expected a Stemulate section MIDI file: {path.name}")
    notes = []
    tempo = None
    active = {}
    for index in range(tracks):
        tag, length = struct.unpack(">4sI", take(stream, 8))
        if tag != b"MTrk":
            raise ValueError("Missing MIDI track.")
        track = BytesIO(take(stream, length))
        tick = 0
        while True:
            tick += delta(track)
            status = take(track, 1)[0]
            if status == 255:
                kind = take(track, 1)[0]
                payload = take(track, delta(track))
                if kind == 81 and index == 0:
                    tempo = int.from_bytes(payload, "big")
                if kind == 47:
                    break
                continue
            if status >> 4 == 12:
                take(track, 1)
                continue
            if not index or status >> 4 not in (8, 9):
                raise ValueError("Unsupported section MIDI event.")
            pitch, velocity = take(track, 2)
            if pitch > 127 or velocity > 127:
                raise ValueError("Invalid MIDI pitch or velocity.")
            if status >> 4 == 9 and velocity:
                if pitch in active:
                    raise ValueError("Overlapping MIDI notes.")
                active[pitch] = (tick, velocity)
            else:
                if pitch not in active:
                    raise ValueError("Unmatched MIDI note end.")
                start, velocity = active.pop(pitch)
                if tick <= start:
                    raise ValueError("Invalid MIDI note duration.")
                notes.append(Note(start / ppq, tick / ppq, pitch, velocity))
        if active or track.read(1):
            raise ValueError("Invalid MIDI track ending.")
    if not tempo:
        raise ValueError("Missing MIDI tempo.")
    return sorted(notes, key=lambda note: (note.start, note.pitch)), tick * tempo / ppq / 1e6, 60e6 / tempo

def vlq(n: int) -> bytes:
    if not 0 <= n <= 0x0fffffff:
        raise ValueError("MIDI delta out of range")
    parts = [n & 127]
    while n > 127:
        n >>= 7
        parts.append((n & 127) | 128)
    return bytes(reversed(parts))

def chunk(events, *, end_tick=None):
    payload = bytearray()
    last = 0
    for tick, _, data in sorted(events, key=lambda e: (e[0], e[1])):
        payload.extend(vlq(tick - last) + data)
        last = tick
    payload.extend(vlq(0 if end_tick is None else end_tick - last) + b"\xff\x2f\x00")
    return b"MTrk" + struct.pack(">I", len(payload)) + payload

def meta(kind, payload):
    return bytes((255, kind)) + vlq(len(payload)) + payload

def write_midi(path: Path, tracks: dict[str, list[Note]], bpm: float, *, duration_seconds=None, key=None):
    tempo = round(60_000_000 / bpm)
    limit = None
    if duration_seconds is not None:
        if not isfinite(duration_seconds) or duration_seconds <= 0:
            raise ValueError("MIDI clip duration must be positive and finite.")
        limit = max(1, round(duration_seconds * 1_000_000 / tempo * PPQ))
    conductor = [(0, 0, meta(0x51, tempo.to_bytes(3, "big")))]
    if key:
        minor = key["mode"] == "minor"
        # The relative major has the same number of sharps or flats.
        major_root = (key["root"] + 3 * minor) % 12
        fifths = (0, -5, 2, -3, 4, -1, 6, 1, -4, 3, -2, 5)[major_root]
        conductor.append((0, 1, meta(0x59, struct.pack("bb", fifths, minor))))
    chunks = [chunk(conductor, end_tick=limit)]
    channels = iter([i for i in range(16) if i != 9])
    for name, notes in tracks.items():
        ch = 9 if name == "drums" else next(channels)
        events = [(0, -2, meta(3, name.encode("utf-8")))]
        if ch != 9:
            events.append((0, -1, bytes((0xc0 | ch, PROGRAMS.get(name, 0)))))
        # MIDI cannot represent overlapping repeats on one channel/pitch reliably.
        # Collapse simultaneous duplicates; end earlier note at next onset.
        by_pitch = {}
        for n in notes:
            s = round(n.start * 1_000_000 / tempo * PPQ)
            e = max(s + 1, round(n.end * 1_000_000 / tempo * PPQ))
            if limit is not None:
                if s >= limit:
                    continue
                e = min(e, limit)
            starts = by_pitch.setdefault(n.pitch, {})
            prev = starts.get(s, (0, 0))
            starts[s] = (max(e, prev[0]), max(n.velocity, prev[1]))
        for pitch, starts in by_pitch.items():
            ordered = sorted(starts.items())
            for i, (s, (e, v)) in enumerate(ordered):
                if i + 1 < len(ordered):
                    e = min(e, ordered[i + 1][0])
                events.extend([(s, 1, bytes((0x90 | ch, pitch, v))),
                               (e, 0, bytes((0x80 | ch, pitch, 0)))])
        chunks.append(chunk(events, end_tick=limit))
    path.write_bytes(b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), PPQ) + b"".join(chunks))
