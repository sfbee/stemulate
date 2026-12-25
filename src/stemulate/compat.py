"""Compatibility for the StemScribe → Stemulate rename; never move user projects."""
from pathlib import Path

def default_output(home=None):
    home = Path.home() if home is None else Path(home)
    return home/"Stemulate"

def cache_directory(output):
    output = Path(output)
    current, old = output/".stemulate-cache", output/".stemscribe-cache"
    return old if old.is_dir() and not current.exists() else current

def migrate_output_default(settings, home=None):
    """One-time rewrite of the former default only; do not relocate any files."""
    home = Path.home() if home is None else Path(home)
    marker = "_migration/stemulateOutputDefault"
    if settings.value(marker, False, type=bool):
        return
    value = settings.value("output", "", type=str)
    if value and Path(value).expanduser() == home/"StemScribe":
        settings.setValue("output", str(default_output(home)))
    settings.setValue(marker, True)
    settings.sync()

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
