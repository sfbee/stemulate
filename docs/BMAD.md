# BMAD-style project plan

This is a BMAD-inspired, role/stage-based delivery, not a run of a separately installed BMAD framework.

## Discovery / analyst

**Problem:** musicians need editable instrument performances extracted from their own recordings, for practice, remix and DAW workflows.

**Users:** multi-instrument musician, recording engineer, developer running local Apple Silicon; CPU fallback for compatibility.

**Non-goals:** provide missing recordings, reconstruct missing parts, create new music, promise perfect note identification, replace the DAW.

## Product requirements / PM

| ID | User story | Acceptance |
|---|---|---|
| S1 | Select a song or stems from disk | Invalid or ambiguous input rejected; supplied stem folder skips separation |
| S2 | Separate a mix locally | Four/six stem names normalized; explicit errors; MPS failure retries CPU |
| S3 | Transcribe instruments | Pitch note records per stem; quiet samples yield empty results; adjustable drum map |
| S4 | Export for Ableton | Valid individual and multitrack SMF; drums on channel 10; consistent time base |
| S5 | Read playable guitar/bass tab | String/fret choice respects tuning, fret limit, simultaneous occupancy; unknown notes flagged |
| S6 | Use desktop without blocking | Background worker reports progress and result table, error message visible |
| S7 | Bridge existing tools | Groovee copy without replacement; MCP live discovery and explicit calls |
| S8 | Reproduce installation | Document dependencies and results; reproducible ARM64 resolver snapshot |

## Architecture / developer

Shared domain objects and injectable pipeline; GUI and CLI share one implementation. Use local models with explicit device selection. Write a new unique project transaction rather than mutate previous jobs. Export open file types before proprietary formats.

## Sprint delivered

- Epic 1: repository, CLI, domain, setup scripts, dependency resolution.
- Epic 2: FFmpeg ingest, Demucs adapter, Basic Pitch adapter, CPU fallback, experimental drums.
- Epic 3: MIDI files, tab assignment, manifests, Groovee copy.
- Epic 4: PySide6 interface, diagnostics, optional MCP bridge.
- Epic 5: unit, integration, GUI smoke tests, documentation and validation notes.

## QA release gate

Core tests and GUI smoke are required. Real model load and silence inference checked where possible. Real-song benchmark, Mac installation and MPS/CoreML inference are pending and **not** release claims for v0.1.0. No protected source recordings are bundled.

## Backlog (prioritized)

1. Test on native Apple Silicon with a supplied recording, quantify separation and note detection errors.
2. Validate dedicated drum model adapter with owned isolated kit recordings; multi-label hits and articulations.
3. Real-time progress/cancellation and subprocess streaming; keep exports transactional.
4. Beat tracking, tempo maps, quantization and editable transcription review.
5. More precise chord/fret ergonomics, Guitar Pro and MusicXML exporters.
6. Separate multiple guitars when separately supplied; improve pitch-bend support.
7. Check actual Groovee API and Ableton server import schemas; add tested GUI integrations.
8. Native signed macOS app packaging, model-cache management and a reproducible updated dependency stack.

## Definition of done for v0.1.0

Source in local Git; MIT license; documented constraints; named input routing; real MIDI/tab file outputs; no silent music invention; dependency-light tests pass; GUI smoke passes; model adapters tested to the extent explicitly recorded. No GitHub publication or production-quality claims.

## v0.1.4 story: batch folder and Finder navigation

- S9: As a musician, select a local folder of WAVs and process each as a
  separate project with shared settings, a queue, and failure isolation.
  Acceptance: sorted case-insensitive WAV discovery, no nested recursion,
  failed jobs do not block later files, stop between files preserves outputs.
- S10: As a returning user, click a Saved path to open its exact directory
  in the system file manager; migrate only the legacy default save directory.
  Acceptance: paths with spaces and ampersands are valid clickable links,
  custom destination remains unchanged, existing projects are not moved.

## v0.1.5 story: illustrative dissection preloader
- S11: During a transcription, visualize mixed audio splitting into instrument
  lanes and then passing through transcription and export. Acceptance:
  actual stage and active stem drive the visualization; batch resets per file;
  stop timer on hide, pause, completion or error; no additional model or audio
  dependency; no implication that decorative signals are measured waveforms.

## v0.1.6 stories
- S12: Suggest a destination by sampled WAV album metadata or folder hierarchy,
  with separately persisted library root and editable artist/album. Verify
  conflicts, fallback, path sanitation, and manual override.
- S13: Pause and resume active transcription through the real process group;
  keep GUI responsive, preserve the batch queue and avoid false ETA.
- S14: Double-click a saved batch row or completed instrument lane to navigate
  to the correct local output, without opening unprocessed files.

## v0.1.7 stories
- S15: Install or update from a Finder-launched graphical wizard with native
  progress status, logs and launch action. Bootstrap without Python/Qt; use
  Terminal only for required Homebrew authorization or explicit fallback.
- S16: Avoid repeatedly attempting the known incompatible MPS path on pinned
  macOS PyTorch while preserving explicit MPS experimentation and CPU retry.

## Experimental story: Song Deconstruction

- S17: As a musician with an already completed Stemulate project, export
  synchronized instrument clips by section so I can audition them as Live
  scenes without rerunning expensive models.
- Analyst/PM: POC scope is local files, manual markers, fixed-bar loops,
  and energy-contrast suggestions. No new transcription, beat detection,
  semantic labels, Live Set mutation, GUI changes or release build.
- Architecture: a standalone section exporter reuses PCM WAVs, event CSVs
  and the existing MIDI writer; all clips share a sample-frame boundary grid.
  Scene metadata contains relative paths and editable marker times.
- Acceptance: every source sample survives concatenated slices unchanged;
  MIDI events are rebased/clipped, with appropriate crossing-note behavior
  and original pitch/velocity; final partial bars and silence are supported;
  source disagreement and existing destinations fail safely.
- QA: synthetic fixtures and core regression suite; actual Live import,
  macOS, real supplied recording and section quality need manual validation
  before promoting this POC. See [feature notes](SONG_DECONSTRUCTION.md).
- Follow-up stories: beat/downbeat and repeated-section analysis, waveform
  editor and background GUI job, verified Ableton clip/scene adapter,
  Groovee interoperability.
