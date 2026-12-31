import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import sys
from .compat import default_output
from .batch import discover_wavs, run_batch
from .domain import Config, GUITAR, BASS, STEMS, DEVICES, MP3_BITRATES
from .model_catalog import CATALOG
from .pipeline import transcribe, export_groovee
from .tunings import parse_tuning

def doctor():
    print(f"Python {sys.version.split()[0]}")
    print(f"FFmpeg: {shutil.which('ffmpeg') or 'MISSING'}")
    for name in ("numpy", "PySide6", "torch", "torchaudio", "demucs", "basic_pitch", "onnxruntime", "mcp"):
        print(f"{name}: {'present (import not tested)' if importlib.util.find_spec(name) else 'MISSING'}")

def main(argv=None):
    parser = argparse.ArgumentParser(prog="stemulate-cli")
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("doctor")
    p = subs.add_parser("transcribe", help="Transcribe a local audio file or named stem directory")
    p.add_argument("source", type=Path)
    p.add_argument("--batch", action="store_true", help="Process each WAV directly in this folder as a separate song")
    p.add_argument("--output", type=Path, default=default_output())
    p.add_argument("--bpm", type=float, default=120)
    p.add_argument("--auto-bpm", action="store_true", help="Detect tempo per song, using --bpm as fallback")
    p.add_argument("--split-sections", action="store_true", help="Also export aligned song sections")
    p.add_argument("--audio-format", choices=["wav", "mp3"], default="wav")
    p.add_argument("--mp3-bitrate", type=int, choices=MP3_BITRATES, default=320)
    p.add_argument("--gpu-limit", type=int, default=0, help="GPU memory percentage, 0 for automatic")
    p.add_argument("--device", choices=DEVICES, default="auto")
    p.add_argument("--separator", choices=CATALOG, default="htdemucs_6s")
    p.add_argument("--pitch-runtime", choices=["auto", "cpu"], default="cpu")
    p.add_argument("--guitar", type=lambda value: parse_tuning(value, "guitar"), default=GUITAR,
                   help="Open strings low to high, e.g. D2,A2,D3,G3,B3,E4 or 38,45,50,55,59,64")
    p.add_argument("--bass", type=lambda value: parse_tuning(value, "bass"), default=BASS,
                   help="Open strings low to high, e.g. D1,A1,D2,G2 or 26,33,38,43")
    p.add_argument("--max-fret", type=int, default=24)
    p.add_argument("--limit-playable-range", action="store_true",
                   help="Keep guitar and bass notes within the tuning and maximum fret")
    p.add_argument("--pitch-sensitivity", choices=["low", "standard", "high"], default="standard")
    p.add_argument("--polyphonic-bass", action="store_false", dest="single_note_bass",
                   help="Allow overlapping bass notes instead of selecting one pitch at a time")
    p.add_argument("--drum-map", type=Path)
    p.add_argument("--drum-adapter", type=Path)
    p.add_argument("--groovee-dir", type=Path)
    p.add_argument("--instruments", nargs="+", choices=STEMS, default=STEMS)
    p.add_argument("--no-cache", dest="reuse_cache", action="store_false")
    s = subs.add_parser("sections", help="Experimentally export aligned section clips from existing stems")
    s.add_argument("project", type=Path, help="Completed project or aligned named PCM WAV stem folder")
    s.add_argument("--output", type=Path, help="New output directory (default: PROJECT/section-clips)")
    s.add_argument("--bpm", type=float, help="Constant tempo (default: project manifest)")
    mode = s.add_mutually_exclusive_group()
    mode.add_argument("--markers", type=Path, help="JSON list of named section start bars or seconds")
    mode.add_argument("--bars-per-clip", type=int, help="Use fixed-length clips instead of energy contrast detection")
    live = subs.add_parser("ableton-set", help="Export a Live 12 set from section clips")
    live.add_argument("folder", type=Path, help="Section folder containing arrangement.json")
    live.add_argument("--midi", action="store_true", help="Embed section MIDI clips instead of audio")
    live.add_argument("--template", type=Path, help="Live 12 DefaultLiveSet.als if not detected")
    g = subs.add_parser("groovee-copy")
    g.add_argument("project", type=Path)
    g.add_argument("target", type=Path)
    m = subs.add_parser("mcp", help="Explicit optional stdio MCP tool discovery/call")
    m.add_argument("config", type=Path)
    m.add_argument("--tool")
    m.add_argument("--arguments", default="{}", help="JSON object for chosen tool")
    args = parser.parse_args(argv)
    try:
        if args.command == "doctor":
            doctor()
        elif args.command == "transcribe":
            params = vars(args).copy()
            del params["command"]
            batch = params.pop("batch")
            cfg = Config(**params)
            if batch:
                files = discover_wavs(cfg.source)
                result = run_batch(cfg, files)
                return 1 if result.failed or result.skipped else 0
            transcribe(cfg)
        elif args.command == "sections":
            from .sections import export_sections
            print(export_sections(args.project, output=args.output, bpm=args.bpm,
                                  markers=args.markers, bars_per_clip=args.bars_per_clip))
        elif args.command == "ableton-set":
            from .ableton import export_ableton_set
            print(export_ableton_set(args.folder, template=args.template, midi=args.midi))
        elif args.command == "groovee-copy":
            print(export_groovee(args.project, args.target))
        else:
            import asyncio
            from .integration import mcp_request
            print(asyncio.run(mcp_request(args.config, args.tool, json.loads(args.arguments))))
        return 0
    except Exception as exc:
        print(f"Stemulate: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
