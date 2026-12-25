"""Desktop job subprocess, intentionally isolated from the GUI process."""
import json
import sys
from pathlib import Path
from .domain import Config
from .process import run_child

def run_job(config, log):
    from dataclasses import asdict
    import tempfile
    with tempfile.TemporaryDirectory(prefix="stemscribe-job-") as folder:
        request = Path(folder) / "request.json"
        response = Path(folder) / "response.json"
        request.write_text(json.dumps(asdict(config), default=str))
        run_child("stemscribe.job_worker", [request, response], log, label="Transcription worker")
        return Path(json.loads(response.read_text())["project"])

def main():
    from .pipeline import transcribe
    request, response = map(Path, sys.argv[1:])
    params = json.loads(request.read_text())
    for key in ("source", "output", "drum_map", "drum_adapter", "groovee_dir"):
        if params.get(key) is not None:
            params[key] = Path(params[key])
    for key in ("guitar", "bass", "instruments"):
        params[key] = tuple(params[key])
    from .progress import encode
    project = transcribe(Config(**params), log=lambda msg: print(msg, flush=True),
                         progress=lambda pct,stage,eta: print(encode(pct,stage,eta), flush=True))
    response.write_text(json.dumps({"project": str(project)}))

if __name__ == "__main__":
    main()
