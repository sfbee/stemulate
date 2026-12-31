# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Stemulate is a local desktop (PySide6) and CLI app that turns a song or a folder of stems into stems, MIDI, tablature and Ableton Live sets. Apple Silicon macOS is the main target; Linux is also supported.

## Commands

```bash
make test                      # all unit tests (PYTHONPATH=src, .venv, unittest)
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p test_core.py -v    # one file
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -k <test_name> -v     # one test

# GUI smoke tests are standalone scripts that discovery does not run (need PySide6).
# On macOS they can overwrite real Stemulate preferences: QSettings.setPath does not redirect native settings there.
QT_QPA_PLATFORM=offscreen PYTHONPATH=src .venv/bin/python tests/gui_smoke.py       # also tests/gui_*_smoke.py

PYTHONPATH=src .venv/bin/python -m stemulate.cli doctor
./scripts/launch-local-macos.sh   # run this checkout's GUI on the installed release's runtime and models
make build                        # numbered test .app in build/ (needs an installed Stemulate)
make clean                        # remove those test apps

# Installer scripts
bash packaging/macos-gui/test-recovery.sh
node packaging/macos-gui/test-setup.js
```

No linter or formatter is configured.

CI (`.github/workflows`) runs the unit tests on Linux and macOS, Python 3.10 and 3.11, after a plain `pip install -e .` (numpy and FFmpeg only). Tests and the modules they import must not require PySide6, torch, demucs or basic_pitch at import time; import these lazily, as `models.py` does.

## Architecture

`cli.py` and `gui.py` both build a `domain.Config` and run `pipeline.transcribe`. The pipeline writes everything into a temporary directory inside the output folder and renames it to the final project folder only on success. `separator`, `pitch_factory` and `normalize` are injectable, which is how tests avoid real models.

**Process isolation.** Native inference crashes must not take down the GUI, so work is layered in subprocesses, all launched through `process.run_child`:

GUI `Worker` thread → `job_worker` (one per song) → `demucs.separate` and `pitch_worker` (one per pitched stem, retried with shorter windows and Numba JIT off)

- `Config` crosses the job boundary as JSON. A new `Path` or tuple field must be added to the reconstruction lists in `job_worker.main`.
- Progress and stem-ready events travel back as prefixed stdout lines (`progress.py`); other lines are log output.
- Pause sends SIGSTOP/SIGCONT to the job's process group.
- `batch.run_batch` runs one job per WAV and continues after failures.

**Progress stage strings are an interface.** `visual_state.py` (which drives the `preloader.py` animation) matches the literal stage text emitted by `pipeline.py`, and `progress.py` parses Demucs and pitch worker log lines for percentages. Change both sides together.

**Postprocessing** works from a finished project without rerunning models: `sections.py` slices stems and event CSVs into scenes (`arrangement.json`), and `ableton.py` builds `.als` files from that using the user's Live 12 `DefaultLiveSet.als`. `analysis.py` is a pre-transcription measurement pass that shares `pipeline.prepare_stems`, so it uses the same stem cache.

**Stem cache** (`cache.py`) is keyed on input bytes and separation model, lives in the output folder, and is checksum-verified. Bump `CACHE_VERSION` if separation output changes.

## Constraints

- Never fabricate notes or stems: silence gives empty events, and notes are clipped to the stem's duration.
- Existing projects and exports are replaced only when the caller asks explicitly (`replace_project`, `overwrite=True`), through `output.publish_directory`, which keeps the old folder as a hidden recovery copy. Otherwise existing destinations are rejected.
- Manifest paths are relative to the project root (`schema_version` 1).
- External commands (FFmpeg, drum adapter, MCP server) are run as argv lists, never through a shell.
- Keep existing StemScribe projects, caches and settings working (`compat.py`), and never move user files.
- Model pins (Torch 2.5.1, Demucs 4.0.1, Basic Pitch 0.4.0, numpy <2, setuptools <81) are deliberate. Basic Pitch is loaded directly on ONNX CPU so CoreML is never probed, and Auto device picks CPU on macOS with Torch 2.5.1.
- `docs/VERIFICATION.md` records what was actually run and on which platform. Don't claim model accuracy, macOS behavior or Ableton import that was not exercised.

## Releasing

The version is repeated in `pyproject.toml`, `src/stemulate/__init__.py`, `README.md`, `packaging/macos-gui/build_installer.py` (`VERSION`, `PRIOR`, `CFBundleVersion`) and the window title in `packaging/macos-gui/setup.js`. The installer also needs the previous release's wheel for offline rollback; see the README.
