"""Content-addressed, local-only cache for complete Demucs stem sets."""
import hashlib
from dataclasses import asdict
from .separation import DEFAULT
import json
from pathlib import Path
import shutil
import tempfile
import uuid
import wave

CACHE_VERSION = "demucs-4.0.1-pcm-v1"

def expected_stems(model):
    return {"drums", "bass", "vocals", "other"} | ({"guitar", "piano"} if model == "htdemucs_6s" else set())

def hash_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()

def signature(path):
    st = path.stat()
    return (st.st_size, st.st_mtime_ns, st.st_ino)

def key_for(path, model, settings=DEFAULT):
    identity = f"{CACHE_VERSION}:{model}:{hash_file(path)}"
    if settings != DEFAULT:
        identity += ":" + json.dumps(asdict(settings), sort_keys=True)
    return hashlib.sha256(identity.encode()).hexdigest()

def read_cache(root, key, model, log):
    entry = root / key
    if not entry.exists() and not entry.is_symlink():
        return None
    try:
        if entry.is_symlink() or (entry/"cache.json").is_symlink():
            raise ValueError("cache symlink")
        meta = json.loads((entry/"cache.json").read_text())
        if not isinstance(meta, dict) or not isinstance(meta.get("stems"), dict):
            raise ValueError("invalid cache metadata")
        if meta.get("device") not in ("cpu", "mps"):
            raise ValueError("invalid cached device")
        if meta["key"] != key or meta["model"] != model or meta["version"] != CACHE_VERSION:
            raise ValueError("cache identity mismatch")
        if set(meta["stems"]) != expected_stems(model):
            raise ValueError("incomplete cache")
        stems = {}
        for name, digest in meta["stems"].items():
            path = entry / f"{name}.wav"
            if path.is_symlink() or not path.is_file() or hash_file(path) != digest:
                raise ValueError(f"invalid cached {name}")
            with wave.open(str(path),"rb") as w:
                frames = w.getnframes()
                if not frames:
                    raise ValueError(f"empty cached {name}")
                w.setpos(frames - 1)
                if len(w.readframes(1)) != w.getnchannels()*w.getsampwidth():
                    raise ValueError(f"truncated cached {name}")
            stems[name] = path
        log("Reusing verified separated stems; Demucs skipped.")
        return stems, meta["device"]
    except (OSError, ValueError, KeyError, TypeError, EOFError, wave.Error) as exc:
        log(f"Cache entry ignored: {exc}. Running fresh separation.")
        # Retain the damaged cache rather than repeatedly re-reading it. Only
        # quarantine content-addressed entries; never move the root or a source.
        if len(key) == 64 and all(c in "0123456789abcdef" for c in key):
            try:
                quarantine = root / f".corrupt-{key}-{uuid.uuid4().hex}"
                entry.rename(quarantine)
                log(f"Damaged stem cache quarantined: {quarantine}")
            except OSError as move_error:
                log(f"Could not quarantine cache; fresh transcription continues: {move_error}")
        return None

def write_cache(root, key, model, stems, device, log, *, staging=None):
    if set(stems) != expected_stems(model):
        return
    try:
        root.mkdir(parents=True, exist_ok=True)
        if (root/key).exists():
            return
        with tempfile.TemporaryDirectory(prefix=".pending-", dir=staging or root) as folder:
            stage = Path(folder)/"entry"
            stage.mkdir()
            hashes = {}
            for name, source in stems.items():
                target = stage/f"{name}.wav"
                shutil.copyfile(source, target)
                hashes[name] = hash_file(target)
            (stage/"cache.json").write_text(json.dumps({"key":key,"model":model,
                 "version":CACHE_VERSION,"device":device,"stems":hashes},indent=2))
            try:
                stage.rename(root/key)
            except OSError:
                if not (root/key).exists():
                    raise
                return
            log(f"Cached complete stems in {root/key}")
    except OSError as exc:
        log(f"Cache write unavailable; transcription continues: {exc}")
