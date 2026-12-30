"""Standard MIDI File type 1; seconds preserved against user-supplied tempo."""
from math import isfinite
import struct
from pathlib import Path
from .domain import Note, PROGRAMS

PPQ = 480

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

def write_midi(path: Path, tracks: dict[str, list[Note]], bpm: float, *, duration_seconds=None):
    tempo = round(60_000_000 / bpm)
    limit = None
    if duration_seconds is not None:
        if not isfinite(duration_seconds) or duration_seconds <= 0:
            raise ValueError("MIDI clip duration must be positive and finite.")
        limit = max(1, round(duration_seconds * 1_000_000 / tempo * PPQ))
    chunks = [chunk([(0, 0, meta(0x51, tempo.to_bytes(3, "big")))], end_tick=limit)]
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
