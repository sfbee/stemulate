"""Isolated Basic Pitch worker; no audio or model inference crosses process boundary."""
import json
from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import wave
from .domain import Note
from .models import PROFILES, normalize

def chunk_ranges(frames, rate, seconds=45, overlap=2):
    """Core ownership plus context on both sides; each onset belongs to one core."""
    step = max(1, round(rate * seconds))
    context = round(rate * overlap)
    for start in range(0, frames, step):
        end = min(frames, start + step)
        yield start, end, max(0, start-context), min(frames, end+context)

def owned_events(events, core_start, core_end, window_start, window_end, rate):
    start, end, offset, limit = (v/rate for v in (core_start, core_end, window_start, window_end))
    output = []
    for s, e, p, a, _ in events:
        s, e = offset + float(s), min(offset + float(e), limit)
        if start <= s < end and e > s:
            output.append(Note(s, e, int(p), max(1, min(127, round(float(a)*127)))))
    return output

def cpu_model():
    """Load explicitly the bundled ONNX model; never let CoreML become the default."""
    from basic_pitch import FilenameSuffix, build_icassp_2022_model_path
    from basic_pitch.inference import Model
    import onnxruntime as ort
    # Basic Pitch 0.4.0's generic Model constructor probes CoreML first even
    # when given an ONNX path. Instantiate its pinned ONNX adapter directly.
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    options.inter_op_num_threads = 1
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    model = Model.__new__(Model)
    model.model_type = Model.MODEL_TYPES.ONNX
    model.model = ort.InferenceSession(
        str(build_icassp_2022_model_path(FilenameSuffix.onnx)),
        sess_options=options, providers=["CPUExecutionProvider"])
    return model

def infer(name, input_file, tuning, seconds, sensitivity="standard"):
    from basic_pitch.inference import predict
    print("Loading bundled Basic Pitch ONNX CPU model.", flush=True)
    model = cpu_model()
    low, high, onset, frame, minimum = PROFILES[name]
    adjustment = {"low": .10, "standard": 0, "high": -.10}[sensitivity]
    onset += adjustment
    frame += adjustment
    if tuning:
        low = min(low, min(tuning))
    def hz(p): return 440 * 2 ** ((p - 69) / 12)
    notes = []
    with tempfile.TemporaryDirectory(prefix="stemulate-pitch-") as temp:
        mono = Path(temp)/"mono.wav"
        # Pre-resample to Basic Pitch's native sample rate, avoiding resampy at prediction time.
        normalize(input_file, mono, mono=True, rate=22050)
        with wave.open(str(mono), "rb") as wav:
            rate, frames = wav.getframerate(), wav.getnframes()
            chunk = Path(temp)/"chunk.wav"
            for i, (start, end, left, right) in enumerate(chunk_ranges(frames, rate, seconds)):
                print(f"{name}: ONNX window {i+1} ({start/rate:.1f}–{end/rate:.1f} s)", flush=True)
                wav.setpos(left)
                with wave.open(str(chunk), "wb") as segment:
                    segment.setparams(wav.getparams())
                    segment.writeframes(wav.readframes(right-left))
                events = predict(chunk, model, onset_threshold=onset, frame_threshold=frame,
                                 minimum_note_length=minimum, minimum_frequency=hz(low),
                                 maximum_frequency=hz(high))[2]
                notes.extend(owned_events(events, start, end, left, right, rate))
                print(f"{name}: completed ONNX window {i+1} ({end/rate:.1f} s)", flush=True)
    return sorted(notes, key=lambda n: (n.start, n.pitch))

def main():
    request, response = map(Path, sys.argv[1:])
    spec = json.loads(request.read_text())
    notes = infer(spec["stem"], Path(spec["audio"]), spec["tuning"], spec["window_seconds"],
                  spec.get("sensitivity", "standard"))
    response.write_text(json.dumps([asdict(n) for n in notes]))

if __name__ == "__main__":
    main()
