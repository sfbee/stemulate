"""State for the illustrative signal-flow animation, derived from real events."""
from dataclasses import dataclass, field
from .domain import STEMS

@dataclass
class SignalFlowState:
    lanes: tuple[str, ...] = STEMS
    selected: tuple[str, ...] = STEMS
    supplied: bool = False
    phase: str = "prepare"
    active: str | None = None
    completed: set[str] = field(default_factory=set)

    def begin(self, lanes=STEMS, selected=STEMS, supplied=False):
        self.lanes = tuple(lanes)
        self.selected = tuple(selected)
        self.supplied = supplied
        self.phase = "prepare"
        self.active = None
        self.completed.clear()

    def advance(self, stage):
        """Batch progress prepends a filename; only the final stage is interpreted."""
        if stage.startswith("File "):
            if " · " not in stage:
                return
            stage = stage.rsplit(" · ", 1)[-1]
        self.active = None
        if stage in ("Preparing input", "Checking stem cache"):
            self.phase = "prepare"
        elif stage.startswith(("Separating instruments", "Retrying separation")):
            self.phase = "separate"
        elif stage == "Stems ready":
            self.phase = "ready"
        elif stage.startswith("Transcribing "):
            name = stage.removeprefix("Transcribing ")
            if name in STEMS:
                self.phase = "transcribe"
                self.active = name
        elif stage.startswith("Completed "):
            name = stage.removeprefix("Completed ")
            if name in STEMS:
                self.phase = "transcribe"
                self.completed.add(name)
        elif stage.startswith("Writing multitrack"):
            self.phase = "export"
        elif stage == "Complete":
            self.phase = "complete"
        elif stage == "finished":
            self.phase = "between"
