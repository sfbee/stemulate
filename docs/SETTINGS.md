# Settings and model downloads

Open **Stemulate → Settings**. Click **Save** to apply the selected settings. Downloaded weights remain in the local cache even if you close Settings without saving.

## Models

Use **Models** to inspect the model description, training data and download status. Select a model and click **Download**. Stemulate fetches missing checkpoints from the official Demucs server, checks their filename hash prefixes and saves them in the active Torch cache. Cancelling keeps completed checkpoints. Click **Use model**, then **Save**. You can switch among available models in the main window.

- **htdemucs_6s** adds guitar and piano to drums, bass, vocals and other. It is the default.
- **htdemucs** separates four parts. **htdemucs_ft** is a slower fine-tuned ensemble that may improve separation.
- **hdemucs_mmi**, **mdx** and **mdx_extra** provide alternative four-part separation.
- **mdx_q** and **mdx_extra_q** need the optional `diffq` package in the active runtime.

The installed weights determine the training data. HT Demucs was trained on MUSDB18-HQ and additional recordings. MDX uses MUSDB18-HQ, while MDX Extra includes additional training data. Stemulate needs the checkpoint files for inference. See the [Demucs model guide](https://github.com/facebookresearch/demucs#available-models) and [training guide](MODEL_TRAINING.md).

## Separation

Choose a genre preset or edit individual values. More shifts average multiple passes. More overlap blends chunk boundaries. Both can increase processing time. Smaller segments reduce memory usage. TorchAudio resampling applies when converting a mix to 44.1 kHz. A high-pass filter can remove rumble and low bass. **Reset to defaults** restores the original separation settings and model.

## Hardware

**Auto** selects a compatible GPU when available. On macOS with the pinned PyTorch 2.5.1 runtime, Auto uses CPU to avoid a known MPS issue. Choose **mps** to try an Apple GPU or **cuda** for an NVIDIA GPU with a compatible PyTorch build. If the GPU is unavailable or separation fails, Stemulate uses CPU.

**GPU memory limit** sets the allocator budget as a percentage of the recommended working set on MPS or total device memory on CUDA. Automatic uses PyTorch defaults. This is a budget for the worker's allocator. Other programs and system allocations can still consume memory. Reduce the segment length if a job runs out of memory. See [PyTorch MPS](https://docs.pytorch.org/docs/stable/generated/torch.mps.set_per_process_memory_fraction.html) and [CUDA](https://docs.pytorch.org/docs/stable/generated/torch.cuda.memory.set_per_process_memory_fraction.html).

## Output

Choose **WAV** for lossless stems or **MP3** to reduce storage. MP3 defaults to 320 kbps. Stemulate analyzes uncompressed audio for MIDI. Section clips and Ableton audio sets use WAV for sample alignment. MIDI-only exports remain MIDI-only.

## Default folders

Set starting locations for input, projects, album libraries, presets, section exports, drum configurations and Groovee.
