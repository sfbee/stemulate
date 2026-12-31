"""Sequential folder transcription; each recording is its own isolated job."""
from dataclasses import dataclass, replace
from pathlib import Path
from .job_worker import run_job
from .domain import is_appledouble
from .progress import decode

def discover_wavs(folder: Path) -> tuple[Path, ...]:
    if not folder.is_dir():
        raise ValueError("Choose an existing WAV batch folder.")
    files = tuple(sorted((p for p in folder.iterdir() if not is_appledouble(p) and p.is_file() and p.suffix.casefold() == ".wav"),
                         key=lambda p: (p.name.casefold(), p.name)))
    if not files:
        raise ValueError("No WAV files found directly in this folder (macOS ._ metadata files are ignored).")
    return files

@dataclass(frozen=True)
class BatchItem:
    source: Path
    project: Path | None = None
    error: str | None = None

@dataclass(frozen=True)
class BatchResult:
    items: tuple[BatchItem, ...]
    total: int

    @property
    def succeeded(self):
        return sum(item.project is not None for item in self.items)

    @property
    def failed(self):
        return sum(item.error is not None for item in self.items)

    @property
    def skipped(self):
        return self.total - len(self.items)

    def summary(self):
        return f"{self.succeeded} saved · {self.failed} failed · {self.skipped} not processed"

def run_batch(config, files, log=print, *, progress=lambda *_: None,
              item_changed=lambda *_: None, stop_requested=lambda: False, runner=run_job,
              before_file=lambda:None):
    """Snapshot list, run one job at a time, continue after failure.

    Stop cooperatively between files; never interrupt an in-flight export.
    Progress weights each file equally, and ETA is intentionally unspecified.
    """
    config.validate()
    files = tuple(files)
    if not files:
        raise ValueError("No WAV files found directly in this folder.")
    total = len(files)
    items = []
    device = config.device
    last_pct = 0
    for index, source in enumerate(files):
        if stop_requested():
            break
        before_file()
        if stop_requested():
            break
        prefix = f"File {index+1}/{total}: {source.name}"
        item_changed(index, "Running", None)
        progress(last_pct, prefix, None)
        log(prefix)
        def forward(message):
            nonlocal device, last_pct
            parsed = decode(message)
            if parsed is not None:
                pct, stage, _ = parsed
                last_pct = max(last_pct, int((index + max(0, min(pct, 100))/100)*100/total))
                progress(last_pct, f"{prefix} · {stage}", None)
            else:
                if message.startswith(("MPS separation failed", "CUDA separation failed")) and device == "auto":
                    device = "cpu"
                log(message)
        try:
            project = runner(replace(config, source=source, device=device), forward)
        except Exception as exc:
            if stop_requested() and isinstance(exc, InterruptedError):
                break
            error = str(exc) or type(exc).__name__
            item = BatchItem(source, error=error)
            log(f"{source.name}: failed — {error}")
            item_changed(index, "Failed", item)
        else:
            item = BatchItem(source, project=project)
            item_changed(index, "Saved", item)
        items.append(item)
        last_pct = int((index+1)*100/total)
        progress(last_pct, prefix + " · finished", None)
    result = BatchResult(tuple(items), total)
    for index in range(len(items), total):
        item_changed(index, "Not processed", None)
    log("Batch: " + result.summary())
    return result
