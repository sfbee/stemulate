# Architecture

## Boundaries

```mermaid
flowchart TD
  UI[PySide6 desktop] --> Job[Config + pipeline]
  CLI[CLI] --> Job
  Job --> Input{Local file or folder}
  Input -->|Mix| FF[FFmpeg normalize]
  FF --> Sep[Demucs adapter]
  Input -->|Supplied stems| Stem[Stem discovery]
  Sep --> Stem
  Stem --> Norm[PCM WAV normalization]
  Norm --> Quiet{Silent?}
  Quiet -->|Yes| Empty[Empty notes]
  Quiet -->|Pitch stem| Pitch[Basic Pitch profile / ONNX fallback]
  Quiet -->|Drums| Drum[Estimator or explicit external adapter]
  Empty --> Events[Validated Note events]
  Pitch --> Events
  Drum --> Events
  Events --> MIDI[SMF writer]
  Events --> Tab[Tab solver]
  Events --> Manifest[CSV + JSON manifest]
  MIDI --> Output[Atomic new project folder]
  Tab --> Output
  Manifest --> Output
  Output --> Groovee[Optional drum MIDI copy]
```

## Modules

- domain.py: immutable Note event and validated Config; local input paths only.
- models.py: FFmpeg via argv subprocess (never shell), Demucs on requested device, Basic Pitch with reusable Model instance and pitch range, drum onset estimator, trusted external adapter contract.
- pipeline.py: stage isolation, named stem discovery, note clipping at recorded duration, output transaction in a temporary sibling directory, cleanup on failure.
- midi.py: dependency-light SMF type 1 writer; tempo in microseconds/quarter; PPQ 480. Conductor track first; separate program and channel per pitched instrument, zero-based channel 9 for percussion. MIDI note-off before same-tick re-trigger.
- tab.py: onset group tolerance 35 ms; dynamic programming over used-string bitmask. Candidate cost = movement + small fret penalty; unassignable notes incur a high penalty but never invent pitches. Reject strings already occupied by held notes. String 1 highest.
- batch.py: snapshots top-level WAV files and sequentially runs isolated per-file jobs, forwards weighted progress, records outcomes, and cooperatively stops between jobs.
- gui.py: desktop settings, worker thread (Qt signals), status log with escaped local-folder links, queue and results tables. No UI operations from the worker thread.
- cli.py: same shared Config and pipeline; diagnostic and integration commands.
- integration.py: explicit stdio MCP discovery and tool call using user-defined trusted argv.

## Stable output contract (schema version 1)

Time fields in seconds from local recording start; MIDI note 0–127, velocity 1–127. For SMF timing, round seconds × PPQ × 1e6 / tempo. Note offsets are at least one tick long. The transcription pipeline does not perform musical section inference or quantization. A separate experimental CLI section exporter provides energy-contrast suggestions and manual/fixed-grid slices. Silence yields empty events rather than fabricated notes.

All file paths in manifest are relative to project root, source_name is the basename only. Project directory is unique per run. A failure before publish discards staging. Groovee copy is a post-publish best-effort action; a copy error leaves the project intact and is logged.

## Extensibility

Add a dedicated pitch backend conforming to the PitchEngine constructor and notes(name, path, tuning) interface. Pipeline also accepts a replacement separator callable and normalize callable for dependency injection in tests. External drum backends receive one supplied stem and return the event schema in INTEGRATIONS.md. New instruments need an explicit source/stem name and profile; do not label a residual mix as a specific instrument.

## Known limits and operational risks

The app is batch oriented and currently blocks close during inference, with no hard cancel; batch mode supports stopping between files. Demucs subprocess logs are captured until completion; first download and long songs may take a while. FFT work is chunked but audio and spectra still occupy RAM, so very long songs may require more memory. Separation/model artifacts can result in missing or false notes. CoreML and MPS are independent runtimes; actual Mac support is not validated. The upstream model stack is old; use only official model artifacts and avoid exposing this application as an internet-facing service.

## Visual processing feedback (v0.1.5)

`visual_state.py` maps actual progress-stage messages to a small state machine
and tracks completed instrument names. `preloader.py` renders a silent
illustration on the GUI thread, with a 50 ms Qt timer and a pause control. The
GUI swaps the diagram for the result table during the job and restores it
on completion/error. The batch running signal resets the illustration before
each file. Model subprocesses and export logic are unchanged. No audio is
generated or read by the visualizer.

## Album suggestion and worker suspension (v0.1.6)

`album.py` samples local WAV metadata with bounded FFprobe calls on a Qt
background worker. Folder inference is a fallback, disagreements remain
editable, and the base library root persists separately from the final path.
No metadata is uploaded. Stale worker results are rejected using a token.

`JobControl` creates only the top-level desktop job in a dedicated POSIX
session. Nested model/FFmpeg processes inherit that process group; SIGSTOP
and SIGCONT target only that group. A condition gates new job launches and
batch file starts. Atomic project publishing remains unchanged. External
adapters that deliberately start a new session may escape group suspension.

A structured per-stem completion event emitted after all selected-stem
outputs are written carries staging and prospective published WAV paths.
The worker forwards it separately from log/progress, the GUI resets it
between files, and completed-lane hit testing uses the same geometry as
the drawing. Finder reveals the file rather than launching audio playback.

## Graphical setup and device selection (v0.1.7)

The standalone setup app bundles a JXA/AppKit frontend and the two existing
transactional shell engines. The launcher supplies a fresh per-session log
directory and infers an eligible prior distribution from the existing venv
metadata, while the update engine revalidates the installed version.
The shell wrapper publishes an atomic numeric exit-status record; the GUI
polls the bounded log tail for stage labels and never infers success from
log message text. The Homebrew bootstrap is isolated into an interactive
Terminal command because a GUI-launched noninteractive sudo must not prompt
for credentials. Full installation still validates dependencies and models
before updating the release pointer. The GUI does not force-kill a transaction.

On macOS the pinned PyTorch 2.5.1 stack now defaults to CPU in Auto mode
when MPS is available, due to the reported Metal conv1d limit. Explicit MPS
can still use the existing failure-to-CPU path.

## Visual identity (v0.1.8)

`appearance.py` owns the Qt palette, semantic instrument colors and stylesheet.
The packaged PNG is used by Qt; the macOS ICNS is generated from the same
artwork by `packaging/macos-gui/make_icon.py` and installed into both application
bundles. Pillow is needed only to regenerate the artwork, not to run Stemulate.
Appearance is an independent QSettings preference and does not affect inference.

## Force recovery (v0.1.10)

The setup GUI and Terminal fallback dispatch force mode to the full installer
with `--force`. The new release owns a fresh Python, venv and model cache.
`recovery.sh` records a validated generation identifier in the release and
configures launcher model paths and the cache namespace. A later conventional
update retains the generation. Force repair avoids scanning, changing or
deleting user project directories. The active-release pointer changes only
after package/model checks and staging; an existing valid installation stays
available if validation fails. The normal cache reader also quarantines
invalid hashed cache entries, allowing fresh separation to repopulate the key.

## Force shutdown (v0.1.11)

Force mode runs a standalone bash/awk process recovery helper, after payload
validation and installation-lock acquisition and again before launcher swap.
It enumerates same-account managed-release module entry points, follows
worker descendants and dedicated worker groups, individually revalidates
PID/start time/command before signaling, and uses bounded TERM/CONT then
KILL escalation. Unrecognized processes are not terminated. No project
directories are scanned or deleted.

## Experimental section export

`sections.py` is a separate postprocessing command, not a new transcription
pipeline stage. It inspects common PCM frame geometry, reads existing event
CSVs, plans intervals, streams exact WAV slices and reuses the SMF writer
with a bounded duration. The scene manifest and editable markers describe
the exported intervals. The output is staged in a new directory and
published only on success. No DAW API is invoked. See
[Song Deconstruction](SONG_DECONSTRUCTION.md) for commands and limitations.
