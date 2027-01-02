# Training and fine-tuning Demucs for your recordings

Stemulate uses pretrained models for separation. Changing a preset affects inference. To change the learned weights, run a separate training experiment using the upstream Demucs repository. This guide covers four-stem HT Demucs, with drums, bass, vocals and other.

## 1. Decide what to improve

Choose a measurable problem such as bass bleeding into distorted guitars. Keep several complete recordings aside and run the current model on them first. Save the results, settings and listening notes. Compare against this baseline after training.

For guitar and piano as isolated outputs, use a six-source training design with six labeled targets and a matching architecture. A four-output checkpoint cannot simply be loaded into a six-output network.

## 2. Prepare the recordings

Use multitracks you have permission to train on. Export all parts from the same timeline with the same start, sample rate, channel layout and frame count. Use stereo 44.1 kHz WAVs. Keep the relative levels intact. Put guitars, keys and remaining accompaniment into `other.wav`. Make a silent file for an absent part.

Use a mix that is the sum of the four targets. If a master limiter or effect changes the mix independently, the targets may no longer add up. Check that the difference between the mixture and the sum is close to silence. Do not use separated estimates as ground truth when original session tracks are available.

Split by artist or recording session before cutting excerpts. Keep alternate mixes, live takes and remasters together. Use validation songs for tuning decisions and reserve a separate test group for the final comparison.

```text
my_music/
  train/
    session_001/
      mixture.wav
      drums.wav
      bass.wav
      vocals.wav
      other.wav
  valid/
    session_020/
      mixture.wav
      drums.wav
      bass.wav
      vocals.wav
      other.wav
```

Repeat this layout for multiple songs per split. The [Demucs WAV loader](https://github.com/facebookresearch/demucs/blob/main/demucs/wav.py) checks alignment and can synthesize missing mixtures from the targets.

## 3. Set up a separate training environment

Use a dedicated training environment, preferably a Linux machine with a CUDA GPU. Keep the desktop runtime intact. The upstream project is archived, so record the exact Git commit, dependencies and device configuration that work for your experiment.

```bash
git clone https://github.com/facebookresearch/demucs.git
cd demucs
git rev-parse HEAD
python3 -m venv .training
source .training/bin/activate
python -m pip install -r requirements.txt
python -c 'import torch; print(torch.__version__, torch.cuda.is_available())'
```

Follow the [upstream environment instructions](https://github.com/facebookresearch/demucs/blob/main/docs/training.md) for CUDA compatibility. The [MUSDB18-HQ dataset](https://zenodo.org/records/3338373) is optional for custom training, but the upstream solver uses its test split for final evaluation. Review the dataset terms and set `dset.musdb` to the extracted root for that evaluation. Never train on your held-out evaluation songs.

## 4. Start a short fine-tuning experiment

Use `955717e8`, the upstream single-model HT Demucs checkpoint. The `htdemucs` name resolves to a model bundle, while `continue_pretrained` expects a single matching network. The command below is a starting configuration for the upstream training tree. Replace both absolute paths. It uses your own training and validation splits, with MUSDB18-HQ available for upstream evaluation.

```bash
dora run model=htdemucs continue_pretrained=955717e8 \
  dset.use_musdb=false dset.wav=/data/my_music \
  dset.musdb=/data/musdb18hq \
  batch_size=1 epochs=2 max_batches=10 optim.lr=0.00001 \
  variant=music_smoke
```

Check that weights load, training and validation both contain examples, the loss stays finite, and the outputs sound plausible. If the model reports mismatched parameters, compare the checkpoint architecture with the selected configuration. Do not silently drop weights.

For a longer experiment remove `max_batches`, increase the epoch count and use a new variant name. Keep a run log and the Dora experiment signature. The same command resumes a matching run. Use fresh signatures when changing the dataset. If you update files in place, refresh the upstream metadata cache as described in the training guide.

Reference the [default configuration](https://github.com/facebookresearch/demucs/blob/main/conf/config.yaml), [training loop](https://github.com/facebookresearch/demucs/blob/main/demucs/solver.py) and [pretrained model notes](https://github.com/facebookresearch/demucs/blob/main/docs/training.md). These commands are examples for upstream Demucs and have not been run as a training job in Stemulate.

## 5. Export and compare

Use the experiment signature printed by Dora in place of `SIGNATURE`. Run both versions on identical held-out mixes with the same inference settings.

```bash
python -m tools.export SIGNATURE
python -m demucs.separate -n htdemucs -o baseline /data/test/mix.wav
python -m demucs.separate --repo ./release_models -n SIGNATURE -o candidate /data/test/mix.wav
```

Compare per-stem signal-to-distortion ratios against the aligned originals. Also listen at matched volume for missing attacks, leakage, low-end loss and vocal artifacts. Include songs outside the target genre to detect regressions. Keep the original model if your improvements disappear on held-out material.

Stemulate's **Settings → Models** lists supported official checkpoints. To use a custom model, run the external separation command and select its output folder with **Stem folder**. Stemulate can then transcribe those WAVs and export MIDI and section clips.
