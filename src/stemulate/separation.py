"""Mix preparation and Demucs inference settings. No model imports at startup."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Separation:
    resampler: str = "ffmpeg"
    filter_width: int = 6
    highpass_hz: int = 0
    shifts: int = 1
    overlap: int = 25
    segment: int = 0
    clip_mode: str = "rescale"

    def validate(self):
        if self.resampler not in ("ffmpeg", "sinc_interp_hann", "sinc_interp_kaiser"):
            raise ValueError("Unknown mix resampler.")
        if self.clip_mode not in ("rescale", "clamp"):
            raise ValueError("Unknown peak handling mode.")
        for key, low, high in (("filter_width", 6, 32), ("highpass_hz", 0, 40),
                               ("shifts", 0, 10), ("overlap", 0, 75), ("segment", 0, 7)):
            value = getattr(self, key)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{key} must be an integer from {low} to {high}.")

    def demucs_args(self):
        options = ["--shifts", self.shifts, "--overlap", self.overlap / 100, "--clip-mode", self.clip_mode]
        if self.segment:
            options.extend(["--segment", self.segment])
        return options


DEFAULT = Separation()
# Starting points for different mix characteristics, all using the same pretrained models.
PRESETS = {
    "Default": DEFAULT,
    "Metal": Separation("sinc_interp_kaiser", 24, shifts=4, overlap=50),
    "Rock": Separation("sinc_interp_hann", 12, shifts=2, overlap=40),
    "Punk": Separation("sinc_interp_hann", 12, shifts=2, overlap=50, segment=5),
    "EDM": Separation("sinc_interp_kaiser", 24, shifts=3, overlap=50),
    "Soft": Separation("sinc_interp_hann", 16, shifts=2, overlap=35),
    "Acoustic": Separation("sinc_interp_kaiser", 20, shifts=2, overlap=40),
    "Jazz": Separation("sinc_interp_hann", 16, shifts=3, overlap=45),
    "Hip-hop": Separation("sinc_interp_kaiser", 16, shifts=3, overlap=40),
    "Pop": Separation("sinc_interp_hann", 12, shifts=2, overlap=35),
}


def prepare_mix(source, destination, settings):
    """Decode locally, then optionally process stereo PCM at the model's 44.1 kHz rate."""
    from .models import normalize
    if settings.resampler == "ffmpeg" and not settings.highpass_hz:
        normalize(source, destination)
        return
    import wave
    import numpy as np
    import torch
    from torchaudio import functional

    decoded = destination.with_name("decoded.wav")
    normalize(source, decoded, rate=44100 if settings.resampler == "ffmpeg" else None)
    with wave.open(str(decoded)) as wav:
        rate = wav.getframerate()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").reshape(-1, 2)
    audio = torch.from_numpy(samples.astype(np.float32).T.copy()) / 32768
    if rate != 44100:
        audio = functional.resample(audio, rate, 44100, lowpass_filter_width=settings.filter_width,
                                    resampling_method=settings.resampler)
    if settings.highpass_hz:
        audio = functional.highpass_biquad(audio, 44100, settings.highpass_hz)
    pcm = (audio.T.numpy() * 32768).round().clip(-32768, 32767).astype("<i2")
    with wave.open(str(destination), "wb") as wav:
        wav.setparams((2, 2, 44100, 0, "NONE", ""))
        wav.writeframes(pcm.tobytes())
