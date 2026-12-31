"""Publish a completed export without risking the previous folder on failure."""
import json
from pathlib import Path
import uuid


def matching_project(parent, source):
    """Find the newest matching export in a library, or an explicitly selected project."""
    if not parent.is_dir():
        return None
    if (parent / "manifest.json").is_file():
        return parent
    matches = []
    for child in parent.iterdir():
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        manifest = child / "manifest.json"
        if not manifest.is_file():
            continue
        try:
            if json.loads(manifest.read_text(encoding="utf-8")).get("source_name") == source.name:
                matches.append(child)
        except (OSError, ValueError, AttributeError):
            continue
    return max(matches, key=lambda p: (p / "manifest.json").stat().st_mtime_ns, default=None)


def publish_directory(stage, destination, *, overwrite=False, marker, source):
    """Keep the previous folder as a sibling recovery copy after an approved replacement."""
    destination = Path(destination)
    if destination.is_symlink():
        raise ValueError("Choose a regular output folder.")
    if not overwrite:
        if destination.exists():
            raise FileExistsError(f"Output already exists: {destination}")
        stage.rename(destination)
        return
    if not destination.is_dir() or not (destination / marker).is_file():
        raise ValueError(f"Expected an existing Stemulate export at {destination}.")
    if source.resolve().is_relative_to(destination.resolve()):
        raise ValueError("The output folder cannot contain the input. Choose a different destination.")
    previous = destination.with_name(f".stemulate-previous-{uuid.uuid4().hex}")
    destination.rename(previous)
    try:
        stage.rename(destination)
    except OSError:
        if not destination.exists():
            previous.rename(destination)
        raise
