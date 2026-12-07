"""Background ambience: generated rain / waves / soft pad, or a track from your own music folder.

Generated sound is built in the frequency domain, so the loop repeats without an audible seam
and there are no third-party rights in it.
"""
from __future__ import annotations

import random
from pathlib import Path

import numpy as np

from .tts import write_wav

SR = 48000
LOOP_SECONDS = 120
MUSIC_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}


def _shaped_noise(rng: np.random.Generator, n: int, alpha: float, low: float, high: float) -> np.ndarray:
    """Periodic noise with a 1/f^alpha spectrum, band-limited to [low, high] Hz, unit RMS."""
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec = rng.normal(size=freqs.size) + 1j * rng.normal(size=freqs.size)
    f = np.maximum(freqs, 1.0)
    shape = f ** (-alpha / 2)
    shape /= np.sqrt(1 + (freqs / high) ** 4)            # gentle low-pass
    shape *= (freqs / low) ** 2 / (1 + (freqs / low) ** 2)  # gentle high-pass
    spec *= shape
    spec[0] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.sqrt(np.mean(x ** 2)) + 1e-12)


def _periodic_lfo(rng: np.random.Generator, n: int, max_hz: float) -> np.ndarray:
    """Slow random wobble in range 0..1 that also loops seamlessly."""
    x = _shaped_noise(rng, n, alpha=0.0, low=0.01, high=max_hz)
    x = (x - x.min()) / (x.max() - x.min() + 1e-12)
    return x


def _stereo(rng: np.random.Generator, n: int, **kw) -> np.ndarray:
    common = _shaped_noise(rng, n, **kw)
    left = 0.6 * _shaped_noise(rng, n, **kw) + 0.8 * common
    right = 0.6 * _shaped_noise(rng, n, **kw) + 0.8 * common
    return np.stack([left, right], axis=1)


def make_ambient_loop(kind: str, out: Path, seed: int) -> None:
    rng = np.random.default_rng(seed)
    n = SR * LOOP_SECONDS
    t = np.arange(n) / SR

    if kind == "rain":
        hiss = _stereo(rng, n, alpha=0.6, low=400, high=6500)
        body = _stereo(rng, n, alpha=1.6, low=60, high=900)
        swell = 0.75 + 0.25 * _periodic_lfo(rng, n, 0.08)
        sig = (0.75 * hiss + 0.45 * body) * swell[:, None]
    elif kind == "waves":
        surf = _stereo(rng, n, alpha=1.9, low=40, high=1400)
        k1, k2 = 12, 7  # whole number of cycles per loop keeps it seamless
        wave1 = 0.5 - 0.5 * np.cos(2 * np.pi * k1 * t / LOOP_SECONDS)
        wave2 = 0.5 - 0.5 * np.cos(2 * np.pi * k2 * t / LOOP_SECONDS + 1.3)
        env = 0.25 + 0.75 * (0.6 * wave1 ** 1.6 + 0.4 * wave2 ** 1.6)
        sig = surf * env[:, None]
    elif kind == "pad":
        base = [110.0, 164.81, 220.0, 277.18, 329.63, 440.0]
        left = np.zeros(n)
        right = np.zeros(n)
        for i, f in enumerate(base):
            amp = 1.0 / (1 + i * 0.6)
            for detune, pan in ((-2, 0.7), (2, 0.3)):
                freq = round(f * LOOP_SECONDS + detune) / LOOP_SECONDS  # exact cycles per loop
                cycles = rng.integers(2, 6)
                trem = 0.55 + 0.45 * np.sin(2 * np.pi * cycles * t / LOOP_SECONDS + rng.uniform(0, 6.28))
                tone = amp * trem * np.sin(2 * np.pi * freq * t + rng.uniform(0, 6.28))
                left += tone * pan
                right += tone * (1 - pan)
        pad = np.stack([left, right], axis=1)
        pad /= np.sqrt(np.mean(pad ** 2)) + 1e-12
        air = _stereo(rng, n, alpha=1.8, low=50, high=700)
        sig = pad + 0.25 * air
    else:
        raise ValueError(f"Nieznany typ tła: {kind}")

    sig = sig / (np.sqrt(np.mean(sig ** 2)) + 1e-12) * 0.1  # -20 dBFS RMS, same as narration
    sig = np.clip(sig, -0.95, 0.95)
    write_wav(out, sig.astype(np.float32), SR)


def pick_music(music_dir: str, root: Path) -> Path | None:
    if not music_dir:
        return None
    folder = Path(music_dir)
    folder = folder if folder.is_absolute() else root / folder
    if not folder.is_dir():
        return None
    files = [p for p in folder.iterdir() if p.suffix.lower() in MUSIC_EXT]
    return random.choice(files) if files else None
