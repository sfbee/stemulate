"""Compatibility for the StemScribe → Stemulate rename; never move user projects."""
from pathlib import Path

def default_output(home=None):
    home = Path.home() if home is None else Path(home)
    current, old = home/"Stemulate", home/"StemScribe"
    # If a prior output folder exists, keep using it automatically.
    return old if old.is_dir() and not current.exists() else current

def cache_directory(output):
    output = Path(output)
    current, old = output/".stemulate-cache", output/".stemscribe-cache"
    return old if old.is_dir() and not current.exists() else current

def migrate_settings(current, legacy):
    """Copy missing settings once, leaving legacy settings and new choices intact."""
    marker = "_migration/fromStemScribe"
    if current.value(marker, False, type=bool):
        return
    for key in legacy.allKeys():
        if not current.contains(key):
            current.setValue(key, legacy.value(key))
    current.setValue(marker, True)
    current.sync()
