"""Desktop job subprocess, intentionally isolated from the GUI process."""
import json
import sys
from pathlib import Path
from .domain import Config
from .separation import Separation
from .process import ChildFailure, run_child

def run_job(config, log, *, control=None, stem_ready=None):
    from dataclasses import asdict
    import tempfile
    with tempfile.TemporaryDirectory(prefix="stemulate-job-") as folder:
        request = Path(folder) / "request.json"
        response = Path(folder) / "response.json"
        request.write_text(json.dumps(asdict(config), default=str))
        from .progress import decode_stem
        def forward(message):
            event=decode_stem(message)
            if event is not None:
                if stem_ready is not None:stem_ready(*event)
            else:
                log(message)
        config.validate()
        config.output.mkdir(parents=True, exist_ok=True)
        # The parent owns staging so even a killed subprocess leaves no partial project.
        with tempfile.TemporaryDirectory(prefix=".stemulate-", dir=config.output) as staging:
            gate = Path(folder) / "pending"
            gate.touch()
            if control is not None:
                control.set_publication_gate(gate)
            try:
                run_child("stemulate.job_worker", [request, response, staging, gate], forward,
                          label="Transcription worker", control=control)
            except ChildFailure as exc:
                if control is not None and control.cancelled:
                    raise InterruptedError("Transcription cancelled") from exc
                raise
        return Path(json.loads(response.read_text())["project"])

def main():
    from .pipeline import transcribe
    request, response, staging, gate = map(Path, sys.argv[1:])
    params = json.loads(request.read_text())
    for key in ("source", "output", "drum_map", "drum_adapter", "groovee_dir", "replace_project"):
        if params.get(key) is not None:
            params[key] = Path(params[key])
    params["separation"] = Separation(**params.get("separation", {}))
    for key in ("guitar", "bass", "instruments"):
        params[key] = tuple(params[key])
    from .progress import encode, encode_stem
    project = transcribe(Config(**params), staging=staging, publish_gate=gate,
                         log=lambda msg: print(msg, flush=True),
                         progress=lambda pct,stage,eta: print(encode(pct,stage,eta), flush=True),
                         stem_ready=lambda *event:print(encode_stem(*event),flush=True))
    response.write_text(json.dumps({"project": str(project)}))

if __name__ == "__main__":
    main()
