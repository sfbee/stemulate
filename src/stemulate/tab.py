"""Estimate playable string/fret choices without modifying detected pitches."""
from dataclasses import dataclass
from .domain import Note
import csv

@dataclass(frozen=True)
class Placement:
    note: Note
    string: int | None  # low-to-high index, zero based
    fret: int | None

def place(notes, tuning, max_fret=24, tolerance=.035):
    ordered = sorted(notes, key=lambda n: (n.start, n.pitch))
    result = []
    busy = {}
    position = 0
    i = 0
    while i < len(ordered):
        group = [ordered[i]]
        start = group[0].start
        i += 1
        while i < len(ordered) and ordered[i].start - start <= tolerance:
            group.append(ordered[i])
            i += 1
        busy = {s: end for s, end in busy.items() if end > start}
        # Dynamic programming over string occupancy; keep best assignment for each mask.
        states = {sum(1 << s for s in busy): (0.0, [])}
        for n in group:
            nxt = {}
            for mask, (cost, assignments) in states.items():
                choices = [(None, None, 1000.0)]
                for s, open_pitch in enumerate(tuning):
                    fret = n.pitch - open_pitch
                    if 0 <= fret <= max_fret and not mask & (1 << s):
                        choices.append((s, fret, abs(fret - position) + .15 * fret))
                for s, fret, extra in choices:
                    m = mask if s is None else mask | (1 << s)
                    candidate = (cost + extra, assignments + [Placement(n, s, fret)])
                    if m not in nxt or candidate[0] < nxt[m][0]:
                        nxt[m] = candidate
            states = nxt
        selected = min(states.values(), key=lambda x: x[0])[1]
        frets = []
        for p in selected:
            if p.string is not None:
                busy[p.string] = p.note.end
                frets.append(p.fret)
        if frets:
            position = sum(frets) / len(frets)
        result.extend(selected)
    return result

def export_tab(base, notes, tuning, max_fret):
    placements = place(notes, tuning, max_fret)
    with base.with_suffix(".tsv").open("w", newline="", encoding="utf-8") as out:
        writer = csv.writer(out, delimiter="\t")
        writer.writerow(["start_seconds", "end_seconds", "midi_pitch", "string", "fret"])
        for p in placements:
            writer.writerow([f"{p.note.start:.4f}", f"{p.note.end:.4f}", p.note.pitch,
                             "" if p.string is None else len(tuning) - p.string,
                             "" if p.fret is None else p.fret])
    # Time-labelled tab, paginated into blocks; simultaneous onset clusters share a column.
    groups = []
    for p in placements:
        if not groups or p.note.start - groups[-1][0].note.start > .035:
            groups.append([])
        groups[-1].append(p)
    lines = ["Estimated tablature — string 1 is highest; tuning (low to high): " + str(tuning),
             "Columns show onset seconds, not rhythmic spacing. Durations are in the TSV.",
             "Unplaced notes remain in MIDI and TSV.", ""]
    for i in range(0, len(groups), 8):
        block = groups[i:i+8]
        lines.append("time   " + "".join(f"{g[0].note.start:>9.2f}" for g in block))
        for s in reversed(range(len(tuning))):
            row = f"{len(tuning)-s:>2} |   "
            for g in block:
                fret = next((str(p.fret) for p in g if p.string == s), "-")
                row += fret.center(9, "-")
            lines.append(row)
        lines.append("")
    base.with_suffix(".txt").write_text("\n".join(lines), encoding="utf-8")
    return sum(p.string is None for p in placements)
