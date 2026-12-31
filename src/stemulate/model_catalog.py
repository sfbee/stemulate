"""Official Demucs 4 model families. Only verified filenames from the installed registry are used."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
from importlib.util import find_spec
import os
from pathlib import Path
import re
import tempfile
from urllib.request import urlopen


@dataclass(frozen=True)
class Model:
    description: str
    signatures: tuple[str, ...]
    dependency: str = ""


CATALOG = {
    "htdemucs_6s": Model("Six stems, including guitar and piano", ("5c90dfd2",)),
    "htdemucs": Model("Four stems · Hybrid Transformer", ("955717e8",)),
    "htdemucs_ft": Model("Fine-tuned ensemble · slower", ("f7e0c4bc", "d12395a8", "92cfc3b6", "04573f0d")),
    "hdemucs_mmi": Model("Hybrid Demucs · single model", ("75fc33f5",)),
    "mdx": Model("MDX ensemble", ("0d19c1c6", "7ecf8ec1", "c511e2ab", "7d865c68")),
    "mdx_extra": Model("MDX · additional training data", ("e51eebcc", "a1d90b5c", "5d2d6c55", "cfa93e08")),
    "mdx_q": Model("Quantized MDX · smaller download", ("6b9c2ca1", "b72baf4e", "42e558d4", "305bc58f"), "diffq"),
    "mdx_extra_q": Model("Quantized MDX Extra", ("83fc094f", "464b36d7", "14fc6a69", "7fd6ef75"), "diffq"),
}
BUILTIN = ("htdemucs_6s", "htdemucs")
SOURCE = "https://dl.fbaipublicfiles.com/demucs/"


def checkpoint_dir():
    base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "torch"
    return Path(os.environ.get("TORCH_HOME", base)).expanduser() / "hub" / "checkpoints"


@lru_cache(maxsize=1)
def registry():
    """Read the pinned package manifest without importing torch in the GUI."""
    spec = find_spec("demucs")
    if spec is None or not spec.origin:
        return {}
    root = Path(spec.origin).parent / "remote"
    files = {}
    folder = ""
    for line in (root / "files.txt").read_text().splitlines():
        line = line.strip()
        if line.startswith("root:"):
            folder = line.partition(":")[2].strip()
        elif folder in ("mdx_final/", "hybrid_transformer/") and re.fullmatch(r"[a-f0-9]{8}-[a-f0-9]{8}\.th", line):
            files[line[:8]] = folder + line
    return files


def checkpoints(name):
    model = CATALOG[name]
    files = registry()
    if not all(signature in files for signature in model.signatures):
        raise ValueError("This Demucs installation lacks the requested model registry.")
    return [files[signature] for signature in model.signatures]


def status(name):
    dependency = CATALOG[name].dependency
    if dependency and find_spec(dependency) is None:
        return "Requires " + dependency
    try:
        files = checkpoints(name)
        ready = sum((checkpoint_dir() / Path(file).name).is_file() for file in files)
    except (OSError, ValueError):
        return "Unavailable"
    if ready == len(files):
        return "Installed"
    return f"{ready} of {len(files)} downloaded" if ready else "Available"


def selectable_models():
    return [name for name in CATALOG if name in BUILTIN or status(name) == "Installed"]


def download(name, progress, cancelled):
    """Download only missing official weights, verifying each before atomic publication."""
    if status(name) in ("Unavailable", "Requires diffq"):
        raise ValueError(f"{name} · {status(name)}")
    root = checkpoint_dir()
    root.mkdir(parents=True, exist_ok=True)
    files = checkpoints(name)
    for index, file in enumerate(files, 1):
        destination = root / Path(file).name
        if destination.is_file():
            continue
        if cancelled():
            raise InterruptedError("Download cancelled.")
        digest = hashlib.sha256()
        with tempfile.TemporaryDirectory(dir=root, prefix=".stemulate-download-") as folder:
            temp = Path(folder) / destination.name
            with urlopen(SOURCE + file, timeout=20) as response, temp.open("wb") as out:
                total = int(response.headers.get("Content-Length", 0))
                received = 0
                while block := response.read(1024 * 256):
                    if cancelled():
                        raise InterruptedError("Download cancelled.")
                    out.write(block)
                    digest.update(block)
                    received += len(block)
                    progress(index, len(files), received, total)
            if not digest.hexdigest().startswith(destination.stem.split("-")[1]):
                raise ValueError("Checkpoint checksum mismatch. Please retry.")
            temp.replace(destination)
