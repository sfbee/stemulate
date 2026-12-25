"""Local artist/album suggestions for batches; no online lookups or writes."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import unicodedata

_GENERIC = {"", "music", "audio", "wav", "wavs", "wave", "albums", "album", "artists",
            "artist", "downloads", "desktop", "documents", "users", "home", "volumes",
            "media", "library", "tracks", "songs", "recordings", "stemulate", "stemscribe"}
_DISC = re.compile(r"^(?:cd|disc|disk)\s*[-_. ]?\s*\d{1,3}$", re.I)
_DELIMITER = re.compile(r"\s+[-–—]+\s+|---+")

@dataclass(frozen=True)
class AlbumSuggestion:
    artist: str = ""
    album: str = ""
    basis: str = ""
    warnings: tuple[str, ...] = ()

def _plausible(name):
    return bool(name.strip()) and name.strip().casefold() not in _GENERIC and not _DISC.fullmatch(name.strip())

def folder_names(folder):
    """Heuristics: Artist - Album, Artist/Album, optional CD/Disc subfolder."""
    folder=Path(folder).absolute()
    while (_DISC.fullmatch(folder.name) or folder.name.casefold() in {"wav","wavs","wave"}) and folder.parent != folder:
        folder=folder.parent
    name=folder.name.strip()
    if not _plausible(name):
        return "", "", ""
    parts=_DELIMITER.split(name,maxsplit=1)
    if len(parts)==2 and all(_plausible(p) for p in parts):
        return parts[0].strip(),parts[1].strip(),"Artist – Album folder name"
    parent=folder.parent
    is_home=parent==Path.home() or parent.parent.name.casefold() in {"users","home"}
    artist=parent.name.strip() if not is_home and _plausible(parent.name) else ""
    return artist,name,"Artist/Album folder hierarchy" if artist else "Album folder name only"

def probe_tags(path):
    """FFprobe reads container metadata only, with a short timeout per local file."""
    try:
        result=subprocess.run(["ffprobe","-v","error","-show_entries","format_tags",
                               "-of","json","-protocol_whitelist","file","-f","wav","-i",str(Path(path).absolute())],
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              text=True,encoding="utf-8",errors="replace",timeout=2.5,check=True)
        tags=json.loads(result.stdout).get("format",{}).get("tags",{})
        return {str(k).casefold().replace(" ","_"):str(v).strip() for k,v in tags.items() if v is not None}
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, AttributeError):
        return {}

def sample_files(files, limit=8):
    files=tuple(files)
    if len(files)<=limit:
        return files
    return tuple(files[i*(len(files)-1)//(limit-1)] for i in range(limit))

def _consistent(values):
    distinct={}
    for value in values:
        if value and value.strip():
            value=value.strip()
            distinct.setdefault(unicodedata.normalize("NFC",value).casefold(),value)
    if len(distinct)==1:
        return next(iter(distinct.values())),False
    return "",len(distinct)>1

def detect_album(folder, files, *, probe=probe_tags, cancelled=lambda:False):
    """Consistent sampled metadata takes priority; conflicts remain editable blanks."""
    guessed_artist, guessed_album, folder_basis=folder_names(folder)
    tags=[]
    for file in sample_files(files):
        if cancelled():
            return None
        tags.append(probe(file))
    # Album artist avoids treating compilation track performers as a shared artist.
    album_artists=[t.get("album_artist","") or t.get("albumartist","") for t in tags]
    artists=album_artists if any(album_artists) else [t.get("artist","") for t in tags]
    artist,artist_conflict=_consistent(artists)
    album,album_conflict=_consistent([t.get("album","") for t in tags])
    warnings=[]
    if artist_conflict:
        warnings.append("Sampled artist tags disagree; enter an artist.")
    if album_conflict:
        warnings.append("Sampled album tags disagree; enter an album.")
    metadata=bool(artist or album)
    used_folder=False
    if not artist and not artist_conflict:
        artist=guessed_artist; used_folder|=bool(artist)
    if not album and not album_conflict:
        album=guessed_album; used_folder|=bool(album)
    basis=" + ".join(p for p in ("WAV metadata" if metadata else "",folder_basis if used_folder else "") if p)
    return AlbumSuggestion(artist,album,basis or "No reliable match",tuple(warnings))

def safe_component(value):
    """Portable, non-traversing folder segment; preserves human-readable Unicode."""
    value=unicodedata.normalize("NFC",value.strip())
    value=re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]+',"-",value)
    value=re.sub(r"\s+"," ",value).strip(" .-")
    if not value:
        return ""
    # Bound UTF-8 length to leave headroom below common 255-byte segment limits.
    while len(value.encode("utf-8"))>180:
        value=value[:-1]
    return value.rstrip(" .-")

def suggested_path(root,artist,album):
    if not str(root).strip():
        return None
    artist,album=safe_component(artist),safe_component(album)
    if not artist or not album:
        return None
    return Path(root).expanduser()/artist/album
