# QA fix plan

Branch: `feature/song-deconstruction-poc`. Source: QA review of 2026-12-30. Findings 1, 2, 3, 5 and 9 were reproduced again after the later uncommitted changes (overwrite support, new bass tracker). The others come from the earlier review.

## Rules

- Read `CLAUDE.md` first and follow its constraints.
- Keep the existing uncommitted changes. Do not reset, stash or revert them. Do not commit unless asked.
- Do one task at a time, in order. For each: write a failing test, run it and see it fail, fix, then run `make test` (63 tests passed before this plan).
- Tests must run with numpy and FFmpeg only: no PySide6, torch, demucs or basic_pitch at import time.
- **On macOS, do not run `tests/gui_*_smoke.py` or any script that starts the GUI and clicks Transcribe.** It overwrites the user's real preferences, because `QSettings.setPath` does not redirect native settings there.
- Never weaken or delete an existing test to make a change pass. If one conflicts with a task, stop and ask.
- Report what you ran and what you could not verify. Do not claim anything works in Ableton Live unless it was opened there.

## Task 1: section failure must not discard a finished transcription

`pipeline.transcribe` calls `export_sections` before publishing. With `split_sections=True`, format `wav` or `both`, and supplied stems that differ by one sample, `inspect_stems` raises and nothing is saved.

Fix: publish the project anyway. Skip the section clips, and record the reason in the log and in the manifest `warnings`. Do not trim or pad stems, and leave no partial `section-clips/`.

Done when: for `wav`, `both` and `midi`, the project is published with its normal outputs. Matching stems still produce section clips.

## Task 2: WAV section export must not drop audio

`sections.export_sections` sets `midi_only` when the source folder merely contains a named `.mid`. A folder with `bass.wav`, `drums.wav` and `bass.mid` exports only `bass.mid` clips and reports success.

Fix: a loose `.mid` selects MIDI-only mode only when there are no named WAV stems. `live_midi=True` and a manifest with `stem_format: "midi"` keep their current behavior.

Done when: that folder exports both WAV stems, and a MIDI-only folder still works.

## Task 3: single-note bass must keep repeated notes

`models.single_note_bass` splits a same-pitch repeat only if energy after the onset exceeds 1.4 times the energy before it. Slowly decaying repeats merge, and the option is on by default.

Reproduction: at 22050 Hz, one pluck is `0.5*sin(82.41 Hz) + 0.2*sin(164.82 Hz)`, times `exp(-t/decay)`, with a 4 ms fade-in. Tile it 8 times and pass 8 matching `Note(i*spacing, (i+1)*spacing, 40, 90)`.

| spacing (s) | decay (s) | expected | actual |
|---|---|---|---|
| 0.25 | 0.6 or 1.2 | 8 | 1 |
| 0.125 | 0.3, 0.6 or 1.2 | 8 | 1 |

Done when: all cases with decay 0.15, 0.3, 0.6 and 1.2 at both spacings give 8 notes. A sustained note reported as several overlapping or adjacent detections, with no new attack in the audio, stays one note. The existing bass tests pass. Also check four separate 50 ms notes, which an earlier version dropped entirely.

## Task 4: auto tempo must not halve fast songs

`models.estimate_bpm` returns 92.5 for a 185 BPM click track, 100.06 for 200 and 109.89 for 220. The weighting centered on 120 BPM is a likely cause, but confirm it.

Done when: click tracks at 60, 90, 120, 160, 185, 200 and 220 BPM are each within 1 BPM, and silence still returns `None`. Do not special-case these values.

## Task 5: moving a project must not break audio Live Sets

`ableton._clip` writes absolute sample paths (`RelativePathType=0`), so renaming or moving the folder leaves the media offline.

Absolute paths were introduced to fix media not being found, so do not simply revert. Determine the relative-reference format from a set that Live 12 saved itself; do not guess the XML values. Ask the user for such a file if you need one.

Done when: the set still refers to its audio after the whole folder is moved, and the user has confirmed in Live that it loads both before and after the move. Until then, report it as unverified. If you cannot do this, document the limitation in `docs/SONG_DECONSTRUCTION.md` instead.

## Task 6: smaller fixes

- **Deconstruct dialog** (`gui.py`, `SectionDialog.load_project`): "MIDI clips only" stays selected after switching to a WAV project. Reset to audio clips on each load before applying the MIDI detection.
- **CLI tuning errors** (`cli.py`): `--guitar "E2 X9"` prints `invalid <lambda> value`. Show the message from `parse_tuning`, for example by raising `argparse.ArgumentTypeError`.
- **Tuning analysis** (`analysis.py`): `prepare_stems` imports torch in the GUI process, against the process isolation in `CLAUDE.md`. Propose an approach and wait for approval before changing it.

## Task 7: documentation

- `README.md`: the statement that all stems remain in the project is false for WAV-only and MIDI-only output.
- `docs/SONG_DECONSTRUCTION.md`: it still describes a CLI-only proof of concept, unverified GUI integration and old test counts.
- `docs/VERIFICATION.md`: add an entry for this branch listing only what was actually run.

## Not yet reviewed

The new overwrite support (`output.py`, `Config.replace_project`, `export_sections(overwrite=...)`, the confirm dialog) was written after the review. Do not extend it as part of this plan.
