# Stemulate open-source components

Stemulate uses Demucs to separate recordings into WAV stems and Basic Pitch to estimate notes for MIDI. Stemulate’s own code handles drum estimation, MIDI export, guitar and bass tablature, section splitting, and Ableton Live Set creation.

## Main components

| Component | License | Purpose |
| --- | --- | --- |
| [Python](https://www.python.org/) | PSF License 2.0 | Runs the desktop app, command-line tools, and background workers. |
| [NumPy](https://numpy.org/) | BSD-3-Clause | Processes audio samples, measures energy, and detects drum onsets and section boundaries. |
| [Demucs](https://github.com/facebookresearch/demucs) | MIT | Separates a mixed recording into four or six stems. The six-stem model adds guitar and piano. |
| [PyTorch](https://pytorch.org/) | BSD-3-Clause | Runs Demucs on the CPU or, when supported, Apple Silicon’s GPU through MPS. |
| [TorchAudio](https://github.com/pytorch/audio) | BSD-2-Clause | Provides audio loading and processing for Demucs. |
| [Spotify Basic Pitch](https://github.com/spotify/basic-pitch) | Apache-2.0 | Estimates note pitch, timing, and velocity from pitched stems such as bass, guitar, and vocals. |
| [ONNX Runtime](https://onnxruntime.ai/) | MIT | Runs the Basic Pitch model on the CPU. |
| [FFmpeg](https://ffmpeg.org/) | LGPL-2.1-or-later by default. GPL builds vary. | Decodes audio, converts it to PCM WAV, and adjusts sample rates and channel counts. |
| [PySide6 / Qt for Python](https://doc.qt.io/qtforpython-6/) | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | Provides the desktop interface, file dialogs, progress displays, and background threads. |
| [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) | MIT | Connects Stemulate’s optional command-line integration to external Model Context Protocol servers. |

## Supporting tools and libraries

| Component | License | Purpose |
| --- | --- | --- |
| [librosa](https://librosa.org/) | ISC | Loads and analyzes audio for pitch detection. |
| [SciPy](https://scipy.org/) | BSD-3-Clause | Supplies numerical and signal processing routines. |
| [Numba](https://numba.pydata.org/) | BSD-2-Clause | Compiles numerical routines used by the audio libraries. |
| [resampy](https://github.com/bmcfee/resampy) | ISC | Resamples audio in the transcription libraries. |
| [SoundFile](https://github.com/bastibe/python-soundfile) | BSD-3-Clause | Provides Python access to audio files through libsndfile. |
| [libsndfile](https://github.com/libsndfile/libsndfile) | LGPL-2.1-or-later | Reads and writes sampled audio data. |
| [pretty_midi](https://github.com/craffel/pretty-midi) | MIT | Represents MIDI notes and instruments in Basic Pitch. |
| [Mido](https://github.com/mido/mido) | MIT | Reads and writes MIDI messages for pretty_midi. |
| [Shiboken6](https://doc.qt.io/qtforpython-6/shiboken6/) | LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only | Connects PySide6’s Python bindings to Qt’s C++ libraries. |
| [Homebrew](https://brew.sh/) | BSD-2-Clause | Installs macOS dependencies. |
| [uv](https://github.com/astral-sh/uv) | Apache-2.0 OR MIT | Provisions the Python environment. |
| [pip](https://pip.pypa.io/) | MIT | Installs Python packages and builds wheels. |
| [setuptools](https://setuptools.pypa.io/) | MIT | Builds the Stemulate Python package. |
| [wheel](https://github.com/pypa/wheel) | MIT | Supports Python wheel packaging. |
| [pytest](https://pytest.org/) | MIT | Runs automated tests during development. |

## Dependencies and licensing

Stemulate’s own code is MIT-licensed. The pretrained model weights have separate upstream terms. Check the installed FFmpeg license with `ffmpeg -L`. [FFmpeg licensing](https://ffmpeg.org/legal.html) · [Stemulate license](../LICENSE) · [Upstream licensing notes](../README.md#upstream-projects)

The tables cover the main components and selected supporting libraries. The macOS requirements file includes pinned versions of direct and transitive Python dependencies for Apple Silicon. [Project dependencies](../pyproject.toml) · [macOS requirements](requirements-macos-arm64.txt)
