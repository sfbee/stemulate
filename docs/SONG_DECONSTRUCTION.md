# Song Deconstruction — experimental CLI proof of concept

Use a completed Stemulate project containing the local WAV stems and event CSVs
you already generated. No additional models, separation, transcription, DAW
connection, or modified source files are required. Existing model-derived notes
are only edited/sliced; no missing musical material is reconstructed.

## Select regions on a waveform

In **Deconstruct song**, choose a completed audio project or a folder of aligned PCM WAV stems. Select **Split by → Waveform selections**, then **Edit selections…**. The editor displays each stem on a common timeline. Use the zoom slider and horizontal scroll bar to inspect a smaller interval.

1. Drag across a time range. Refine its boundaries using **Start** and **End** in seconds.
2. Name the section and check the instruments to include. Click **Add selection**.
3. Select a row to make changes and click **Update selected**, or remove the row. Ranges can leave gaps but must not overlap.
4. Click **OK**, choose an output folder and export clips or an Ableton Live Set. Unchecked parts leave empty clip slots. Audio is sliced at the nearest sample. MIDI clips use the original note timing within each range.

The exported `markers.json` includes each range's start, end and instrument list. Select **Markers file** to reuse it. MIDI-only projects have no audio waveform. Use the markers or bar options for those projects.

## Run it

From a source checkout with Stemulate's normal core dependencies installed:

```bash
stemulate-cli sections "/path/to/completed-project"
```

Or to test directly from this branch without replacing your installed app,
use a Python environment with NumPy and the other core dependencies:

```bash
PYTHONPATH=src python -m stemulate.cli sections "/path/to/completed-project"
```

The default destination is `PROJECT/section-clips`. For a raw directory of
named WAV stems without a project manifest, supply the known tempo:

```bash
stemulate-cli sections "/path/to/stems" --bpm 185
```

The automatic mode measures changes in per-stem log RMS energy on a constant
four-beat grid. It proposes strong contrasts between adjacent bar groups,
with four-bar minimum spacing between selected contrasts and a fallback that
splits long gaps into at most 16-bar sections (the last bar may be partial).
These are unnamed candidates, not reliable verse/chorus labels. Supply the
correct BPM for grid-based modes; a project defaults to the BPM originally
entered in Stemulate, **not** a detected BPM. The grid assumes time zero
is the first downbeat.

For predictable loops:

```bash
stemulate-cli sections "/path/to/completed-project" \
  --bars-per-clip 4 --output "/path/to/four-bar-clips"
```

For named sections, create or edit a markers JSON file, e.g.:

```json
[
  {"name": "Intro", "start_bar": 1},
  {"name": "Verse 1", "start_bar": 5},
  {"name": "Chorus 1", "start_bar": 21}
]
```

Each marker supplies exactly one of a one-based `start_bar` or
`start_seconds` within the recording. The first begins at time zero; the
last section extends to the end of the supplied stems. Times must increase.
Seconds can also mark pickups, off-grid transitions or tempo-changing
recordings accurately for *audio slicing* (MIDI still uses one fixed tempo).
Every export emits a reusable `markers.json` suggestion file that can be
edited and passed back in:

```bash
stemulate-cli sections "/path/to/completed-project" \
  --markers "/path/to/markers.json" --output "/path/to/named-clips"
```

Use a new destination for every export; existing destinations are rejected.

## Result

```text
section-clips/
  arrangement.json
  markers.json
  001-Intro/
    drums.wav
    drums.mid
    bass.wav
    bass.mid
    guitar.wav
    guitar.mid
    vocals.wav
  002-Verse-1/
    ...
  003-Chorus-1/
    ...
```

Only available stems are exported. Each section has identical boundaries and
frame counts across all WAV clips; original channels and sample rate are
preserved, with no fades, warp, resampling or normalization. Stems must be
aligned 16-bit PCM WAV files with a common sample rate and frame count (as
normally produced by Stemulate on a single mix); unequal lengths are rejected
instead of silently trimmed. MIDI appears only where the existing
`events/INSTRUMENT.csv` is available. If a manifest declares a transcribed
track but its event CSV is missing, export fails. MIDI notes are rebased to
zero and clipped to the section; sustained pitched notes crossing cuts
retrigger at the next section start, while drum tails are not retriggered.
MIDI end-of-track time preserves the section duration to the nearest SMF tick
(minimum one tick), even with trailing silence or no notes. This does not
guarantee that every DAW presents that exact loop length on import.

`arrangement.json` schema version 1 records the source name, constant BPM,
4/4 meter, sample rate, duration in sample frames, segmentation method,
instrument order, warnings, and ordered scenes. Each scene contains the
name, start/end frame (end exclusive), start/end seconds, duration, beat
offset and length (zero-based offset), and relative audio/MIDI paths grouped
by instrument. All paths are relative to the export directory.
`markers.json` contains editable named start times for reuse.

## Audition in Ableton Live

In **Deconstruct song**, choose a project or WAV stem folder and set the tempo
and split method. Use **Browse** beside **Output folder** to select a location.
Stemulate suggests a new `section-clips` folder inside that location. Select
**Export Ableton Live Set** to generate the clips and set together, then
**Open Live Set** to launch the file. To reuse existing clips, browse to the
folder containing their `arrangement.json`.

Choose **MIDI clips only** under **Ableton Live Set** to create
`Stemulate-MIDI.als`. Live gets one MIDI track per instrument with section
MIDI files and one scene per section. The notes are embedded in the set.
Assign an instrument to each track in Live to hear it. For a project with
only WAV stems, transcribe the instruments first to generate MIDI clips.

```bash
stemulate-cli ableton-set "/path/to/section-clips"
stemulate-cli ableton-set "/path/to/section-clips" --midi
```

Stemulate uses the blank template from a standard Live 12 installation. For a
custom installation, select `DefaultLiveSet.als` when prompted or pass its
path with `--template` on the command line.

Open `Stemulate.als` in Live 12 and switch to Session View. The set uses the
export BPM, one audio track per instrument and one named scene per section.
Keep the set beside the numbered WAV folders. Repeat exports use numbered
filenames. Each clip plays once with Warp disabled to preserve its timing.

1. Create separate MIDI tracks for editable instruments if wanted. Drag the
   corresponding MID into the matching scene, assign Drum Rack/Superior
   Drummer or another instrument, and check note mapping and clip length.
   For drum replacement, mute the original drum audio.
2. Launch a scene to audition its aligned instrument clips. The arrangement
   manifest also provides exact offsets for manual Arrangement View placement.

## Validation and next work

The tests use generated nonmusical PCM arrays and event fixtures. They
check exact audio reconstruction by concatenating section data, alignment,
manual/fixed/automatic boundaries, MIDI pitch/velocity/timing and percussion
channel, crossing-note handling, silent/trailing sections, reusable
markers, CLI and non-overwrite behavior, malformed input and transaction
cleanup. Run:

```bash
PYTHONPATH=src python -m unittest discover -s tests -p 'test_sections.py' -v
```

The seven focused tests and all 47 core unittest tests passed (including
the existing regression suite). This POC was exercised in Linux with
Python 3.12.16, NumPy 2.3.5
(the project's release pin is NumPy <2), and FFmpeg available. Native
macOS, the release dependency environment, real music segmentation, GUI
integration, Live import/launch behavior, and installer/release builds are
not yet verified. The section planner is a simple energy heuristic; it can
miss changes in melody/riff when energy stays similar.

Next: audition a supplied band recording; evaluate beat/downbeat and
recurrence-aware structural analysis; provide an editable waveform timeline
and background export in the GUI; test direct scene creation and clip
import in Live; optionally expose section metadata to Groovee with a
verified, rights-aware import contract.
