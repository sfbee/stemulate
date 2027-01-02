# Stemulate walkthrough

GitHub release 0.001 · Desktop version 0.1.8

## Install and choose an input

On an Apple Silicon Mac, quit Stemulate after any active job finishes. Download the [macOS installer ZIP](https://github.com/sfbee/stemulate/releases/tag/0.001), extract it and open **Install Stemulate.app**. Choose **Full install / repair** for a new installation. It needs internet access and free space for dependencies and model weights. If prompted, finish Homebrew setup in Terminal. Keep the installer open until **Open Stemulate** appears.

For an existing 0.1.7 installation, choose **Quick offline update**. Both paths install the app in `~/Applications`. If macOS blocks the unsigned installer, review the warning and verify the download before approving the individual app in Privacy & Security. For Linux and manual setup, see the [installation instructions](../README.md).

![Midnight theme with a single WAV selected and the default transcription settings](walkthrough/mix.png)

Use **View → Theme** to switch between Midnight, Daybreak and Sepia. Stemulate follows the system light or dark preference until you choose a theme. Choose **Choose input → Audio file…** for one local mix in WAV, MP3, FLAC, AIFF, AIF, M4A, OGG or AAC format. Set **Save projects** with **Browse…**. The default is `~/Stemulate`. Each run creates a separate project. The first mix may trigger a model download. Audio processing runs locally.

## Set up a mix or a stem folder

In the main window, choose **htdemucs** for drums, bass, vocals and other. Choose **htdemucs_6s** to estimate guitar and piano separately as well. The extra parts are experimental. Layered sounds can bleed into other stems. Start with **auto** for separation. On a supported Mac it can use MPS and retry on CPU after a failure. Choose **cpu** to avoid GPU separation. Both pitch runtime options use the isolated Basic Pitch ONNX CPU worker.

For isolated tracks, select **Stem folder…** and leave batch mode off. Put aligned files named `drums.wav`, `bass.wav`, `guitar.wav`, `piano.wav`, `vocals.wav` or `other.wav` in one folder. Any supported extension works. Include only the parts you have. For separate lead and rhythm guitars, run each guitar in a separate folder.

Before transcribing a single song, use **Detect Tempo** beside **Project Tempo** to estimate BPM from the mix or drum stem. Applying the estimate selects manual tempo. **Detect Pitch** reports the dominant pitch and estimated key for the mix or selected pitched stems. Use **Detect tuning** next to Guitar tuning or Bass tuning to find the lowest recurring pitch and suggest a compatible preset for that instrument. A mixed recording may require separation first. The lowest played pitch alone cannot identify the actual open strings. You can apply a tempo or tuning suggestion or keep your settings.

Check **Advanced settings** to show stem layout, fallback tempo, separation device, pitch sensitivity, single-note bass, stem cache, fret limits, drum mapping, and Groovee options. Collapsing the controls keeps their values.

**Stem layout** defaults to **Whole song**. Choose **Song sections** to also save aligned clips in `section-clips/`. After transcription, select **WAV** or **MIDI**, then click **Generate Ableton Set**. The available formats depend on the exported stems. A whole-song set contains one scene. A section set contains one scene per section. In batch mode, select a completed project first.

For a matching single-song project or existing section export, choose **Overwrite**, **Save as new**, or **Cancel**. Overwrite stages the new export first and keeps the previous folder beside it as a hidden `.stemulate-previous-…` recovery copy. Batch mode creates separate projects for each song.

Select a stem and click **View notes**, or double-click the stem. Right-click a note and choose **Play note** to hear its pitch as a short reference tone. Drum notes play their MIDI pitch, so use a drum instrument in Live to hear kit sounds.

![Daybreak settings with drums, bass and guitar selected and drop-D tunings entered](walkthrough/tuning.png)

**Stemulate → Settings → Separation** offers genre presets for Metal, Rock, Punk, EDM, Soft, Acoustic, Jazz, Hip-hop and Pop. These are starting points for experimentation. They use the same pretrained models. More Demucs shifts average multiple passes. Higher overlap blends more of each chunk boundary. Both increase processing time. Shorter segments reduce memory use. Rescale lowers peaks to fit the output range, while Clamp clips peaks.

TorchAudio Hann and Kaiser resampling apply when a mix needs conversion to 44.1 kHz. Filter width controls the resampling filter. The optional high-pass can reduce rumble but may also cut low bass. **Reset to defaults** restores FFmpeg resampling, no high-pass, one shift, 25% overlap, automatic segment length, Rescale and the six-stem model. Click **Save** to apply changes. Named stem folders bypass these settings.

**Project Tempo** defaults to **Auto**. Enter 20–300 BPM to override detection. MIDI uses a constant tempo and preserves note timing in seconds. Named stem folders select their available parts automatically. For a mix, click **Detect instruments** to preview the selection or let Stemulate check the separated stems when you transcribe. Changing a checkbox manually takes over instrument selection.

Use **Stemulate → Save Preset…** and **Load Preset…** to store and restore main window settings, including paths and advanced options, in a JSON file. **Stemulate → Settings…** sets default folders for projects, album libraries, input, presets, section exports, drum configurations and Groovee.

**View → Theme → Custom** previews changes as you enter colors or use the picker. Save a named theme or cancel to restore the previous palette. Stemulate writes the three default palettes to `~/.stemulate/themes/` when missing and rereads the directory when you open the theme menu. Copy a palette to a new `NAME.toml` file and edit the hex colors, or start with a partial override such as

```toml
base = "Midnight"
accent = "#64e1d0"

[stems]
bass = "#b4e28d"
```

Both tunings default to **Auto**. Stemulate estimates a compatible preset from the lowest recurring pitch and uses standard tuning when it cannot find one. Choose a guitar or bass preset, or enter 1–12 open strings from low to high in **Musical notes** or **MIDI notes**. Both fields update together. Press ▶ to hear each open string in order. Separate notes with commas or spaces. Standard guitar uses `E2 A2 D3 G3 B3 E4` or `40,45,50,55,59,64`. Four-string bass uses `E1 A1 D2 G2` or `28,33,38,43`. Stemulate uses C4 = MIDI 60. If you omit octaves, check the resolved MIDI numbers beside the entry. Set **Maximum fret** to 1–36. The default is 24.

Leave **Stem cache** checked to reuse verified separation for matching audio bytes, model and separation settings in the destination’s hidden `.stemulate-cache`. Uncheck it for fresh separation. Supplied stems skip separation entirely.

## Follow a transcription

Click **Transcribe**. The settings give way to the signal diagram. Follow the status, progress bar and log for actual job progress. The moving waveform and particles illustrate the stages. Cached and supplied stems can skip the separation stage.

![Demonstration of the signal diagram with drums complete and bass active](walkthrough/flow.png)

This demonstration uses example progress events. A completed lane gains an arrow. Double-click it to reveal the processed WAV in Finder or open its containing directory on Linux. During processing the file lives in temporary storage. Wait for **Saved** before relying on the final project path.

On macOS or Linux, **Pause transcription** suspends the job and freezes the animation. **Resume transcription** continues the same job. Memory stays allocated and submitted GPU work may finish. Keep the app open. Active elapsed time excludes pauses and the ETA disappears after a pause. Resume and wait for completion before closing.

## Inspect and reuse a project

![Daybreak results showing three silent stems, zero notes and a Saved link](walkthrough/results.png)

This run used three silent WAV fixtures. The zero counts and **silent stem** engine are expected. For a recording, compare **Notes** and **Transcription engine** against the source. **Unplaced tab notes** counts pitches that could not fit the specified tuning and fret range. Those notes stay in MIDI.

Click **Open output**, double-click a result row or follow the **Saved** link in the log. Each project has a timestamp and unique suffix. A failed job leaves earlier projects intact.

![Local input changed to the saved project after clicking Reuse these stems](walkthrough/reuse.png)

**Stemulate → Save Project…** saves the current settings and a link to the selected results in a `.stemulate` file. Keep the linked output folder in place. **Load Project…** opens that file or a completed project’s `manifest.json`. Click **Reuse these stems** to use the project’s WAVs as input.

Open **Clip player** after transcription. Select one clip per instrument and use **Play selected**, or press ▶ on a row to play the whole section. The player uses exported WAVs when present and a simple tone preview for MIDI-only parts. Whole-song projects have one row. **Stop** ends playback.

**Cancel transcription** stops the active job and discards its unfinished output. In a batch, completed projects remain available. **Stop after current file** lets the active file finish first.

Legacy StemScribe projects work as stem folders too. Change the tuning, instruments or drum map and click **Transcribe** to produce a new project without another separation pass.

## Process an album

Choose **Choose input → WAV batch folder…**. The input menu displays **WAV batch**. Each WAV directly inside the folder becomes a separate job, in case-insensitive alphabetical order. Nested folders and other formats are skipped. All songs share the same settings, including tempo.

![Batch settings with River and Sessions inferred from the folder name](walkthrough/album.png)

Stemulate samples up to eight files for local album and artist tags. It can also infer names from a folder such as `River - Sessions` or an artist/album hierarchy. Edit missing or conflicting fields, or click **Detect again**. **Album library root** controls the suggestion. Click **Use suggested path** to apply the root, artist and album to **Save projects**. Check the destination before starting, especially when using a custom path.

![Batch queue showing the first WAV running and the second queued](walkthrough/queue.png)

Click **Transcribe**. The screenshot illustrates a running queue using sample progress events. Jobs run sequentially. Each file contributes equally to progress. **Stop after current file** finishes the active file, resuming it if paused, and marks the rest unprocessed. A failed file leaves later files eligible to run.

Select a saved row to inspect its tracks or reuse its stems. Double-click it to open that project. **Open batch output** opens the parent folder. Running the batch again creates new projects.

## Read the exports and import into Live

Open the saved project to find these files. The folder below is from the three-stem example.

![Project folder containing events, manifest.json, midi, stems and tabs](walkthrough/project.png)

- **manifest.json** records the source, settings, available stems, engines, note counts, cache use, paths and warnings.
- **stems/** contains normalized WAVs. Align them at the same start position in your DAW.
- **midi/** contains one MIDI file per transcribed instrument and the multitrack `arrangement.mid`. The export uses a constant tempo and omits pitch bends. Overlapping repeats of one pitch may be shortened or combined.
- **events/** contains CSV rows with start and end seconds, MIDI pitch and velocity.
- **tabs/** contains guitar and bass TXT tabs with onset times and TSV files with exact durations. Blank string and fret fields indicate unplaced notes. Fingering is estimated.

In Ableton Live 12, set the project to the BPM in the manifest. Drag `arrangement.mid` into Arrangement View or place individual files on separate MIDI tracks. Align the WAVs with the MIDI start. Assign instruments to the pitched tracks and a Drum Rack to the drums. Pitched tracks use separate channels and drums use General MIDI channel 10. Compare the notes against the WAVs before editing.

## Configure drums and Groovee

![Drum map, trusted adapter and Groovee fields at the bottom of the settings panel](walkthrough/drums.png)

The built-in drum estimator detects drum and cymbal attacks independently. Check simultaneous hits, toms, cymbals and articulations by ear. For a Roland V-Drums module or Drum Rack, compare its assigned pitches with the [example drum map](drum-map.example.json). Edit a copy and select it under **Drum map JSON**. For example, `{"kick":36,"snare":38,"closed_hat":42}` sets those three pitches.

For a local percussion engine, select a **Trusted drum adapter JSON** file. Its `argv` array names the executable, arguments and `{audio}` placeholder. Use `{"argv":["/path/to/python","/path/to/adapter.py","{audio}"]}` with the placeholder as a separate argument. The wrapper receives a PCM WAV path and returns a JSON array on stdout. Each event needs start and end seconds, a supported class and integer velocity from 1 to 127. A valid response looks like this.

`[{"start":0.5,"end":0.6,"class":"kick","velocity":90}]`

An empty array indicates no hits. Send diagnostics to stderr. Adapter commands run with your permissions. See the [integration contract](INTEGRATIONS.md).

Choose an existing **Groovee folder** that Groovee scans for MIDI. A successful drum export copies the drum MIDI there under a unique name. Check the log for copy failures. The project remains saved even if the copy fails.

## Diagnose failures and use the CLI

![Two failed WAV jobs with worker errors in the project column](walkthrough/errors.png)

This example used a desktop-only installation without Demucs. The queue reports the worker exit. Read the log for the underlying error. For a missing model dependency, use **Full install / repair** or install the models extra in the active environment. On macOS, check `~/Library/Logs/Stemulate/app.log` and the installer’s **Open logs**. If a stem is missing, check its filename and the selected instruments.

From the repository’s activated virtual environment, run these commands with your own paths. The first checks dependencies. The next two show a single mix and a batch. The last copies existing drum MIDI to Groovee.

```sh
stemulate-cli doctor
stemulate-cli transcribe "$HOME/Music/Session.wav" --bpm 120 --device cpu
stemulate-cli transcribe "$HOME/Music/Album" --batch --output "$HOME/Stemulate"
stemulate-cli groovee-copy "/path/to/project" "/path/to/groovee"
```

For a stem folder or previous project, pass the folder without `--batch`. Use `--instruments drums bass guitar` to limit exports or `--no-cache` to force separation. Run `stemulate-cli transcribe --help` for tuning, fret, model and adapter options. A batch returns a nonzero exit code if files fail or are skipped.

For optional Ableton MCP access, configure the server and Live remote script separately. With the MCP extra installed, run `stemulate-cli mcp docs/ableton-mcp.example.json` to discover tools. Invoke a supported tool with `--tool` and `--arguments` using its advertised JSON schema. A tool can change the Live set. See the [bridge instructions](INTEGRATIONS.md).
