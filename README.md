# Stemulate

[Help index](docs/index.md) · [Settings](docs/SETTINGS.md) · [Model training](docs/MODEL_TRAINING.md)

**v0.1.11 • MIT • local song-to-MIDI and tablature workstation**

Stemulate transcribes audio data into midi files and individual instrument stems.

[Illustrated walkthrough](docs/WALKTHROUGH.md) · [Release 0.001 downloads](https://github.com/sfbee/stemulate/releases/tag/0.001)

## Install on an Apple Silicon Mac

Open Terminal in this repository. Install prerequisites (Homebrew assumed):

```bash
brew install ffmpeg libsndfile uv
uv python install 3.10
PYTHON="$(uv python find 3.10)" ./scripts/install-macos.sh
.venv/bin/stemulate
```

Use native ARM64 Python, not Rosetta. Python 3.10 is the upstream Basic Pitch Apple Silicon compatibility target; it is end-of-life and should be isolated in this local venv. The app's core works on newer Python but the model extras may not. For model compatibility this release pins Torch/Torchaudio 2.5.1 and Basic Pitch 0.4.0. Do not load untrusted Torch checkpoints; use the upstream Demucs named models only. The Mac dependency set was resolved, **not installed on actual macOS hardware**. See [verification](docs/VERIFICATION.md).

On Linux, use Python 3.10, system FFmpeg and libsndfile, and install with:

```bash
python3.10 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[desktop,models,mcp,test]'
python -m pip check
stemulate-cli doctor
stemulate
```

On Linux the default PyPI Torch wheels may pull large GPU libraries; install matching official CPU Torch/Torchaudio 2.5.1 wheels first if desired. On macOS auto uses MPS if PyTorch reports it available, with per-operation CPU fallback enabled unless explicitly overridden. A failed MPS separation retries on CPU, and the desktop uses CPU for subsequent Auto jobs in the same session. Both pitch runtime choices use the bundled isolated ONNX CPU network; pitch faults retry using shorter windows.

For a no-model core/test install (no transcription of non-silent pitched audio), use `pip install -e '.[desktop,test]'`.

## Desktop workflow

1. Choose a local audio file (WAV, MP3, FLAC, AIFF, M4A, OGG or AAC) or a folder of already isolated stems.
2. Pick an output folder (e.g. `/Volumes/beef stew/Stemulate`).
3. Choose separation model: six stems (guitar/piano experimental) or standard four stems. Choose CPU if you encounter MPS issues.
4. Leave **Project Tempo** and both **Tunings** on **Auto** for estimates, or enter a BPM and choose presets or custom notes. The fallback tempo defaults to 120 BPM. **Detect instruments** previews available parts. **Stemulate → Save Preset…** and **Load Preset…** store and restore the main window settings in JSON. The CLI tempo equivalent is `transcribe --auto-bpm --bpm 120`.
5. Select the instruments to transcribe. Enable **Limit MIDI to playable range** to exclude guitar and bass pitches outside the configured strings and maximum fret. **Pitch sensitivity** defaults to Standard. Try Low to reduce unwanted notes or High to pick up quieter ones. The CLI equivalents are `--limit-playable-range` and `--pitch-sensitivity low`. Optionally select a custom drum map, a trusted external drum adapter, or an existing Groovee MIDI import folder.
   **Single-note bass** is enabled by default. It tracks the fundamental across short detection gaps while preserving clear new attacks and rests. For chords or layered bass, disable it or use `--polyphonic-bass`.
   Stemulate estimates a single major or minor key from the transcribed pitched notes. It displays the result and saves it in the project manifest and MIDI key signatures. Drum-only or ambiguous material can leave the key undetermined.
6. Stem cache is on by default: matching source bytes and separation model reuse verified local WAV stems from the output folder's hidden .stemulate-cache directory. Uncheck the cache to force a fresh separation. All stems remain in the project, even if you select only some for MIDI/tab.
7. Click **Transcribe**. The desktop stays responsive; progress is stage-based and indeterminate. Current release has no mid-job cancellation; wait for completion. Click **Open output** to find the exports.

Stem folder filenames must be `drums`, `bass`, `guitar`, `piano`, `vocals`, or `other` with a supported audio extension. Use only the stems you actually have; missing stems are not reconstructed. Stems should share the same start time. Multiple guitars must be transcribed as separate jobs using separately supplied stems if needed; the app cannot distinguish rhythm and lead reliably from a mix.

## CLI

```bash
source .venv/bin/activate
stemulate-cli doctor
stemulate-cli transcribe "/path/to/your-recording.wav" \
  --output "$HOME/Stemulate" --bpm 185 --device auto

stemulate-cli transcribe "/path/to/my-stems" \
  --output "/Volumes/beef stew/Stemulate" --pitch-runtime cpu \
  --guitar 38,45,50,55,59,64 --bass 26,33,38,43 \
  --drum-map docs/drum-map.example.json
```

The second example configures drop-D guitar and bass. Standard six-string tuning is 40,45,50,55,59,64; standard bass is 28,33,38,43. See `stemulate-cli transcribe --help`.

## Output

Each run creates a new uniquely named project. A failed run does not overwrite earlier results.

```text
your-recording-YYYYMMDD-HHMMSS-xxxxxxxx/
  manifest.json
  stems/
    guitar.wav
    bass.wav
    drums.wav
    ...
  midi/
    guitar.mid
    bass.mid
    drums.mid
    arrangement.mid
    ...
  events/
    guitar.csv
    bass.csv
    drums.csv
    ...
  tabs/
    guitar.txt
    guitar.tsv
    bass.txt
    bass.tsv
```

The manifest identifies each detected stem, model, note count, device, tunings, file paths, and limitations. CSV events store detected start/end seconds, MIDI pitch and velocity. TXT tab is string/fret-oriented and labeled with onset seconds; TSV retains exact durations and marks unplaceable notes with empty string/fret fields. The MIDI export retains those notes even if no available string/fret fits. Pitch bends are not exported. Repeated overlapping same-pitch events are shortened/collapsed for valid MIDI note-off handling.

### Ableton Live 12

Drag `arrangement.mid` into Arrangement View (or individual files onto dedicated MIDI tracks). Import audio stems at the same start position. Each pitched track is on a separate MIDI channel; drums are on General MIDI channel 10. Assign your instrument plugins or Drum Rack. This is a file workflow, not a guarantee that the DAW automatically loads any particular instrument. A constant tempo is embedded, so use the same BPM in Live to preserve absolute event timing.

For the optional Ableton MCP bridge, see [integrations](docs/INTEGRATIONS.md). It discovers the actual available tools before any explicit tool call. No Ableton server command names are guessed.

### Experimental song deconstruction

Export synchronized WAV and optional MIDI clips from an existing Stemulate project without rerunning models:

```bash
stemulate-cli sections "/path/to/completed-project"
```

Supports automatic energy-based section candidates, fixed-length bar loops and editable named markers. See [Song Deconstruction](docs/SONG_DECONSTRUCTION.md) for examples, the scene manifest and manual Ableton import.

### Groovee and Roland V-Drums

Supply an existing Groovee import/reference folder in the UI or pass `--groovee-dir` to export a uniquely named copy of the drum MIDI. Existing copies are not overwritten. This is a filesystem adapter, not a verified Groovee API integration.

See [integrations](docs/INTEGRATIONS.md) for drum-map JSON and the external model adapter. Adjust mapping to your Roland module's configured note assignments; no hardware-specific map is assumed.

## Feature status

| Capability | Status |
|---|---|
| Desktop GUI, CLI, local file/stem ingest | Implemented; GUI smoke-tested |
| Individual Standard MIDI and format-1 multi-track export | Implemented; tested |
| Tab string/fret assignment, custom tuning, text and TSV | Implemented; heuristic; tested |
| FFmpeg PCM conversion and project manifest | Implemented; tested |
| Demucs four/six-stem separation and MPS → CPU retry | Adapter implemented; actual model inference not tested here |
| Basic Pitch instrument-specific frequency/threshold profiles | Implemented; real ONNX load and silence inference tested |
| Default drum detection (kick, snare, three tom ranges, closed/open hat, crash, ride) | Experimental multiband onset and decay estimator |
| External dedicated drum transcription model | Configured JSON/argv interface; no bundled trained drum model |
| Groovee file copy | Implemented; test passes |
| Ableton manual MIDI import | Implemented as standard MIDI export; Live not tested |
| Ableton MCP stdio discovery/call | Optional generic CLI adapter; live server not tested |
| Synchronized song-section WAV/MIDI export | Experimental CLI; energy/constant-grid candidates and manual markers; Live not tested |
| Automatic downbeat and semantic section recognition, multi-guitar identification, Guitar Pro/MusicXML export, embedded playback | Not implemented |

The six-source model is upstream experimental; piano and isolated guitar may be poor. Basic Pitch is instrument-agnostic: profiles tailor detection thresholds/ranges but are not separately trained models. Distortion, layered chords, bleed, transients, unusual tunings and polyphonic drums are difficult. Tabs approximate fingering; validate by ear. No claims of note accuracy on real songs have been made.

## Developer workflow

```bash
python -m pip install -e '.[test]'
python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen python tests/gui_smoke.py  # desktop extra installed
```

See [BMAD-style plan](docs/BMAD.md), [architecture](docs/ARCHITECTURE.md), [verification](docs/VERIFICATION.md) and [integration contracts](docs/INTEGRATIONS.md). The core workflow tests Linux and macOS on pushes and pull requests.

### Desktop build archives

On GitHub, open **Actions → Desktop builds → Run workflow** and select the branch containing the build scripts. Pushing a tag starting with `v` also triggers a build. Each job builds on its native runner, installs the archive into a clean folder and checks the CLI, model imports, ONNX loading, a silent stem transcription and the offscreen desktop. Download the verified platform ZIP from the run's **Artifacts** section. The workflow does not publish a GitHub Release.

The archives target Apple Silicon macOS, Linux x64 and Windows x64. Each includes a launcher, the Stemulate wheel and its Python dependencies. Use native Python 3.10 with venv and pip, and install FFmpeg and ffprobe on PATH. Extract the entire ZIP to a writable location and follow `INSTALL.txt`. The first launch creates a local environment from the bundled wheels. Demucs may download model weights on first use. The Linux and Windows archives use CPU builds of PyTorch.

To build locally on a supported system with Python 3.10 and network access, run `python packaging/desktop/build.py` and then `python packaging/desktop/verify.py` with a single archive in `dist/`. The existing macOS installer and local test app use separate build scripts.

## Upstream projects

- [Demucs](https://github.com/facebookresearch/demucs) — MIT source, pretrained weights subject to upstream terms.
- [Basic Pitch](https://github.com/spotify/basic-pitch) — Apache-2.0 source and upstream model distribution.
- [PySide6 / Qt for Python](https://doc.qt.io/qtforpython-6/) — upstream licensing applies.
- [ONNX Runtime](https://onnxruntime.ai/) and [PyTorch](https://pytorch.org/).
- FFmpeg — license depends on installed build; executed separately.

The MIT license covers this application's own code, not dependencies, model checkpoints, or the supplied recordings.

## v0.1.2 workflow improvements

- Settings, checkboxes, paths, tuning and cache preference persist with Qt settings.
- **Stemulate → Load Project…** opens a saved workspace or a completed project’s manifest. Choose **Reuse these stems** to bypass Demucs. Selected missing stems are reported and skipped; selecting only unavailable stems yields an error.
- The automatic cache matches SHA-256 of supplied input bytes, separation model and cache schema. Complete stem sets are stored atomically and verified against their WAV checksums when reused. Cache is local to the chosen output folder and uses additional disk space; with Stemulate closed, remove the hidden .stemulate-cache directory if you want to free that space. This does not remove exported project stems. Cache off neither reads nor writes the cache.
- Progress assigns estimated weight to separation (45%), selected stems (50%) and export (5%); Demucs progress and completed pitch windows refine the estimate. ETA is rough and may be recalculated, especially during retry or model initialization.
- Known optional-runtime warnings and intermediate progress noise are hidden from the desktop, but the full raw diagnostics are captured in app.log when launched by the macOS app launcher.
- CLI example: stemulate-cli transcribe "/path/to/song.wav" --instruments drums bass guitar --device cpu. Pass --no-cache to bypass automatic reuse; use a project directory as input to reuse its stems.

## v0.1.3 — Stemulate (formerly StemScribe)

The app, distribution, Python package and CLI are now Stemulate: use
`stemulate`, `stemulate-cli`, and `python -m stemulate.gui`. The new desktop launcher is Stemulate.app.
Existing StemScribe projects remain compatible with stem folder input and
Reuse these stems. As of v0.1.4, the default output is always ~/Stemulate. A saved previous default of ~/StemScribe migrates once to ~/Stemulate; custom paths remain unchanged. The first GUI launch copies missing
preferences from the legacy Qt settings once, without changing the old
preferences. Existing .stemscribe-cache directories are reused if present;
new caches use .stemulate-cache. The manifest schema and cache key are unchanged.

## v0.1.4 — WAV batch processing and navigation

- Click **WAV batch folder…**, choose a local folder, confirm settings, and click
  **Transcribe**. Each directly contained .wav/.WAV file is treated as a separate
  mixed recording, in case-insensitive alphabetical order. Nested folders and
  non-WAV files are not included; **Stem folder…** retains its existing meaning.
- The queue displays per-file status, errors, and unique result project paths.
  Select a saved row to inspect its tracks, open it, or reuse its stems. The
  **Open batch output** button opens the destination folder.
- Jobs run sequentially, in separate worker processes, using the selected
  settings for every song. A failure does not prevent later songs from running.
  Auto device switches to CPU for later files if MPS fails. Progress is
  file-weighted, not duration-weighted; no batch ETA is claimed.
- **Stop after current file** allows the current job to finish and marks the
  rest not processed. Already published outputs are preserved. Re-running a
  batch creates new projects and may reuse the separation cache.
- Each Saved path in the transcription log is clickable and opens that folder
  using the system file manager (Finder on macOS).
- The previous default output path migrates once to ~/Stemulate, without
  moving existing files. The old per-output-directory stem cache remains
  available if you explicitly select the old output folder.
- CLI: `stemulate-cli transcribe "/path/to/wav folder" --batch --output ~/Stemulate --device cpu`.
  The command returns nonzero if any file fails; successful projects remain.

## v0.1.5 — animated signal-flow preloader

During a job, the disabled transcription settings temporarily give way to
an animated signal-flow diagram. The schematic mixed waveform fans out into
color-coded instrument lanes during separation. Actual transcription events
highlight the currently processed instrument and mark only reported completed
tracks; export events animate the paths toward MIDI and tablature. Cached and
supplied stems skip the separation animation if the pipeline skips separation.
The diagram resets for each batch job, and the normal results view returns
when processing finishes or fails.

The waveform glyphs and moving particles are illustrative, not extracted
waveforms, detected notes, audio playback, or a second progress estimate.
The existing progress bar and status remain the sources of actual job progress.
The drawing uses Qt's painter and a 20 fps timer active only while the
preloader is visible and processing. As of v0.1.6 the timer follows transcription pause/resume. No new dependencies are needed.

## v0.1.6 — album organization, transcription pause and Finder navigation

When choosing a WAV batch folder, Stemulate checks local container tags using
the existing FFprobe command (up to eight WAV files sampled across the batch).
Consistent album-artist tags take precedence over track artists; conflicting
sampled tags are left blank for manual input. Untagged fields fall back to the
folder name or hierarchy (for example Artist - Album, Artist/Album, or a CD
subfolder). This is a heuristic, not an online metadata lookup.

In batch mode, **Album library root** is independent of **Save projects**;
it defaults to ~/Stemulate. Artist and Album can be edited, and the suggested
directory is root/artist/album. The default/root or a previously applied
suggestion is prefilled when both fields can be inferred; custom save paths
are not replaced. **Use suggested path** applies edited names or overrides
a custom save path. Illegal path characters are sanitized; no directories
are created until a transcription starts. Each song still gets a separate
uniquely named project folder within the selected destination.

**Pause transcription** suspends the isolated POSIX job process group
(including ordinary child inference processes) on macOS/Linux; **Resume
transcription** continues the same job without restarting it. It also gates
the batch between files. The GUI remains active, active elapsed time excludes
pauses, and an inaccurate ETA is suppressed after pausing. The animation
freezes automatically; the old animation-only pause button is removed.
Pause is in-memory and not a checkpoint: RAM remains allocated, already
submitted GPU work may finish, and the app must remain open. Resume before
closing; Stop after current file resumes a paused job so it can finish.

Double-click any saved batch row or track result to open its project folder.
During transcription, completed instrument rows in the animation show an
arrow and can be double-clicked to reveal their processed WAV in Finder
(macOS) or open its containing directory on Linux. The WAV, MIDI and any
tab/event outputs have been written at that point; the WAV is in temporary
staging until the full project is atomically published. If the overall job
fails, staging files are removed. Published completed projects stay intact.

## v0.1.7 — graphical macOS setup and conservative Automatic device

The downloadable installer is now a ZIP containing **Install Stemulate.app**.
Open it in Finder and choose Full install / repair or Quick offline update
(when a v0.1.6 installation is detected). The graphical setup uses the system
JavaScript for Automation bridge and AppKit, rather than requiring Python or
Qt before it can open. Installation stages and a live log are displayed;
the success button opens the installed app. The previous Terminal installer
is retained as an explicit fallback. If native Homebrew is missing, its
official password / Command Line Tools step runs in Terminal and the GUI
continues after it succeeds. Setup is provided unsigned and not notarized.

For the pinned macOS PyTorch 2.5.1 / Demucs stack, **Automatic** now selects
CPU instead of repeatedly attempting MPS separation. The reported
`NotImplementedError: Output channels > 65536 not supported at the MPS device`
was caught by the existing fallback but still wasted a failed separation
attempt. Explicit MPS remains available with CPU retry. This is a compatibility
workaround, not a repair to PyTorch or proof of successful MPS inference.

The packaging source and instructions are in `packaging/macos-gui/`.
Build the wheel and supply the v0.1.6 wheel for offline rollback, then run:
```bash
python packaging/macos-gui/build_installer.py --wheel /path/stemulate-0.1.7-py3-none-any.whl --previous-wheel /path/stemulate-0.1.6-py3-none-any.whl --output /path/dist
```

## v0.1.8 — visual refresh

Stemulate's original fragmented-wave icon is now bundled in the desktop package,
the graphical setup app and the installed macOS application. **View → Theme**
offers Midnight, Daybreak and Sepia. The initial choice follows the system light or dark preference.
The chosen theme is saved locally, and each instrument has its own accent color.
The transcription engine, project paths and file formats are unchanged.

Use the graphical setup bundle for a quick offline update from 0.1.7, or full
install/repair for older versions. No new runtime dependencies are required
for the visual refresh.

## v0.1.9 — macOS metadata sidecar filter

WAV batch discovery now ignores macOS AppleDouble files whose names begin
with `._`. These are filesystem metadata, not recordings, and may be
present beside their real WAV files on external drives and network shares.
They are excluded from the queue, album-tag sampling and batch totals.
Explicit selection of a sidecar produces a clear validation error instead
of attempting inference. Original audio and sidecars remain untouched.
The GUI installer supports an offline update from v0.1.8.

## v0.1.10 — force clean installation and cache recovery

The graphical installer now offers **Force clean install / repair** in
addition to normal repair and the offline v0.1.9 upgrade. Force mode creates
a separate uv-managed Python, venv, dependency download cache, fresh Demucs
checkpoint directory and new stem-cache generation. It does not import the
old Python environment or reuse old separated-stem cache entries. It validates
the new release before switching the launcher and retains old releases, caches,
settings, WAVs and completed projects. Internet access and several GB of
additional disk space are required. Existing active transcription processes
and installation locks still block setup for safety. Force mode cannot repair
corrupt source audio itself.

In ordinary jobs, damaged content-addressed cache entries are quarantined
without deletion and regenerated by fresh separation. Subsequent jobs can
reuse the newly validated cache. Uncheck **Reuse cached separation** to
force a fresh separation without reinstalling.

## v0.1.11 — stop stuck jobs during force repair

Force clean install now recognizes the current account's installed Stemulate
and StemScribe GUI, job and pitch worker processes (including old releases).
It lists their PIDs in the setup log, sends TERM and CONT to resume any
paused processes, waits briefly, and sends KILL only if a verified process
fails to exit. It also handles dedicated job-group members and descendants,
without signaling unrelated Python or entire GUI/Terminal process groups.
Before each signal it rechecks account, command line and start time. Setup
rechecks for restarted workers before committing the new release. A normal
install still requires the application to be closed. Unfinished jobs may
be lost in force mode; completed projects and input files are preserved.
The installer lock and unknown development-process guard remain in place.
