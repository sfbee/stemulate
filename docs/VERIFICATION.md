# Verification report — v0.1.0

## Executed in the Linux build workspace

- Python 3.12.16: 15 core unit/integration tests passed, including real FFmpeg silent WAV conversion, individual/combined MIDI structure, channels and timing, tab assignment and held strings, duplicate stem detection, custom drum map and external adapter validation, silent projects, atomic failure, Groovee copy.
- Python 3.10.22 with NumPy 1.26.4: core tests also executed.
- Qt for Python / PySide6-Essentials 6.8.3: offscreen GUI test actually selected a local silent drum stem, clicked Transcribe, waited for the background worker, verified the result table and MIDI output; exited successfully.
- Basic Pitch 0.4.0 with ONNX Runtime 1.23.2: installed in a separate Python 3.10 environment. Real bundled ONNX model loaded and predicted no notes on a one-second silent WAV.
- Basic Pitch's resampy dependency requires pkg_resources; newer setuptools removed it. Reproduction failed before pinning setuptools below 81, succeeded after adding the constraint.
- uv resolved the full desktop/model/mcp/test package set for Python 3.10, aarch64-apple-darwin. See requirements-macos-arm64.txt. This is a resolver snapshot, not a native Mac installation test.
- Upstream API references checked: https://github.com/spotify/basic-pitch (predict, Model, supported runtimes); https://github.com/facebookresearch/demucs (named models, CLI, device, stem names and six-stem limits).

## Not executed

- Full Demucs separation with model weights; no Torch/Demucs installation or model run in this workspace.
- Actual macOS native installation, MPS fallback on Apple hardware, CoreML execution.
- Pitched song transcription accuracy, drum accuracy, multiple overlapping guitars, or tab accuracy against ground truth.
- Ableton Live or Groovee application integration beyond filesystem copy and generic bridge implementation.
- GitHub Actions on hosted runners.
- Commercial recordings or generated musical test passages: none supplied or bundled.

## Repeat locally

```bash
.venv/bin/python -m unittest discover -s tests -v
QT_QPA_PLATFORM=offscreen .venv/bin/python tests/gui_smoke.py
.venv/bin/stemulate-cli doctor
.venv/bin/python -m pip check
```

Next, run a real supplied stem and a supplied mix on your Mac and inspect the manifest, individual MIDI and arrangement in Live. Compare transcription against the original stem by ear. If auto device fails, choose CPU for separation and pitch. Install-time resolution and silent inference cannot measure musical fidelity.

## v0.1.1 stability hotfix

Reported Mac log stopped at Basic Pitch prediction on bass without a Python traceback. Root signal not confirmed. Desktop jobs and pitched stems are now isolated subprocesses with faulthandler and streamed logs. Both pitch runtime choices select ONNX CPU, with constrained threads, 45-second core windows and 2 seconds of context, and a shorter 10-second retry with Numba JIT disabled. This can alter estimated durations around boundaries. The pinned Basic Pitch 0.4.0 ONNX adapter is initialized directly to avoid its generic model constructor probing CoreML.

19 tests pass, including simulated signal termination, retry behavior, window ownership and actual job subprocess handling of silence. Real Basic Pitch ONNX child inference returned no events on silence. The fix is not tested on Apple Silicon or on the user's source recording.

## v0.1.2 workflow update

23 core tests pass on Python 3.10 with NumPy 1.26.4, including existing crash isolation and MIDI tests plus cache reuse, content/model invalidation, corrupted cache bypass, selected tracks, prior-project reuse, progress events, and simulated MPS failure with automatic per-operation fallback enabled and actual failure details logged. Offscreen PySide6 6.8.3 workflow smoke verifies instrument choices, persisted preferences, 100% progress, retaining unselected stems, and a second reuse job. No actual Demucs or MPS hardware run was performed for this release. ETA is a stage-weighted approximation and not a benchmark.

## v0.1.3 Stemulate rebrand

25 core tests pass, including preservation and migration of legacy Qt
preferences, project defaults and model-cache selection. Offscreen Qt workflow
passed under the new identity, including legacy preference migration.
An offline wheel upgrade in a Linux test environment confirmed that the
old and new distributions coexist and the new CLI is available.
The updater and full installer passed shell syntax checks and simulated
macOS installer lifecycle checks, including application replacement and
failure preservation. The full installer was not run on actual macOS hardware.

## v0.1.4 batch and navigation update

29 core tests passed on Python 3.10; sequential discovery, failure
continuation, auto-device fallback, weighted progress, graceful stop,
and one-time default migration covered. Both offscreen GUI workflow tests
passed using isolated settings. The batch GUI smoke uses two real isolated
silent-WAV jobs with pre-seeded separation cache and one simulated invalid
file, verifies separate MIDI outputs, selected project details, hyperlink
targets with spaces/ampersands, and intercepts the OS URL-open call.
Native Finder opening and actual Apple Silicon separation remain untested.

The full installer passed simulated fresh-install, upgrade, checksum and
rollback checks. The offline updater passed simulated install/verify
rollback and both legacy and current installation root checks; the actual
0.1.3 to 0.1.4 wheel upgrade succeeded in the Linux test environment.

## v0.1.5 signal-flow preloader
31 core tests passed on Python 3.12 with NumPy 1.26.4. The Qt 6.8.3 offscreen
preloader test rendered the widget, checked timer pause/resume, active and
completed stem state, per-file reset, and timer stop on hide/completion.
The single and batch GUI workflow tests passed with the preloader active and
the result view restored after processing. No real audio or animation
benchmark on macOS was performed.

## v0.1.6 album organization, job pause and navigation
36 core tests passed, including real FFmpeg/FFprobe WAV metadata reading,
folder inference, conflict handling, path sanitation, and a real process
group with a nested heartbeat process that stops and resumes. Four offscreen
Qt smoke tests passed: single project, batch queue, preloader hit testing,
and album suggestion/manual override plus actual worker pause/resume and
final silent output. Linux OS-open dispatch was intercepted during the GUI
tests. No native Apple Silicon or MPS suspension benchmark was performed.

## v0.1.7 graphical setup and MPS compatibility
37 core tests passed, including the mocked macOS pinned-stack automatic CPU
selection and explicit MPS retry. The setup JavaScript passed Node syntax
and stage parser checks. The shell wrapper passed mocked exit-status and
spaced-path checks. The native AppKit window and Gatekeeper flow cannot run
in the Linux build workspace and remain unverified on a Mac. No claim of
native MPS operator repair is made.

## v0.1.8 visual refresh

- All 37 core unittest tests passed and all six offscreen Qt GUI smoke tests
  passed, including icon loading, both theme renders and the appearance preference.
- Dark and light screenshots were inspected in the Linux offscreen Qt environment.
- Wheel contains the new PNG asset; installer ZIP integrity, icon resource/plist,
  executable launcher, engine shell syntax and setup-stage JS tests verified.
- Native AppKit setup execution, macOS Dock rendering and real Apple Silicon
  inference remain unverified in this environment. No model changes were made.

## v0.1.9 — AppleDouble metadata exclusion

38 core unit tests passed, including paired and orphaned AppleDouble files,
uppercase WAV extensions, sidecar-only folders, explicit sidecar selection
and confirmation that sidecars remain untouched. The Qt GUI batch smoke test
passed with four sidecars, two valid cached silent WAV files and one corrupt
ordinary WAV; only the three ordinary WAVs entered the queue.
Installer bundle ZIP integrity, both wheel hashes, shell syntax and JS stage
parser passed. Native macOS installation and real model inference are not
verified in the Linux environment; inference code is unchanged.

## v0.1.10 — force clean install and cache repair

39 core tests and all six offscreen Qt GUI smoke tests passed.
Cache tests cover isolated generations, preservation of old cache files,
corrupted cache quarantine, a fresh separation, then successful cache reuse.
The shell recovery test simulates force environment setup, persistent
generation through later installs, launcher environment, stale/malformed
generation rejection, preservation of old Python and checkpoint files, and
GUI wrapper forwarding of `--force` and nonzero engine status. All shell
syntax and GUI mode-selection/stage parser tests passed. The installer ZIP,
bundled recovery helper and both wheel hashes were verified.
Native macOS installer execution, dependency downloads and actual AI
inference remain untested on Apple Silicon.

## v0.1.11 — force stop stuck workers

40 unittest tests passed. The new process-recovery integration test uses an
isolated fake installed path with spaces, a GUI, a paused job worker that
ignores TERM, its pitch and non-Python children, and two unrelated Python
processes. It verifies exact selection, TERM/CONT, bounded KILL escalation,
termination of the worker tree, and survival of unrelated processes.
Shell syntax, setup mode/dispatch, force environment and ZIP integrity tests
passed. Packaged process selector and shutdown helper match source and are
invoked twice by the force engine. No native macOS execution was performed;
the real process-control test ran on Linux.
