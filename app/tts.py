"""Narration with Kokoro TTS (free, runs locally on the CPU, Apache 2.0 licence)."""
from __future__ import annotations

import re
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .config import Config

_SENTENCE_RE = re.compile(r"[^.!?…]+(?:[.!?…]+[\"'”’)]*|$)")


def split_sentences(paragraph: str) -> list[str]:
    parts = [p.strip() for p in _SENTENCE_RE.findall(paragraph) if p.strip()]
    merged: list[str] = []
    for p in parts:
        # Very short fragments ("Sleep well.") sound better attached to the previous sentence.
        if merged and len(p.split()) < 3:
            merged[-1] = f"{merged[-1]} {p}"
        else:
            merged.append(p)
    return merged


def _trim(x: np.ndarray, sr: int, threshold: float = 0.003, keep: float = 0.04) -> np.ndarray:
    idx = np.flatnonzero(np.abs(x) > threshold)
    if idx.size == 0:
        return x[:0]
    pad = int(keep * sr)
    return x[max(0, idx[0] - pad): idx[-1] + pad]


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    channels = 1 if pcm.ndim == 1 else pcm.shape[1]
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


class Narrator:
    def __init__(self, cfg: Config):
        from kokoro_onnx import Kokoro  # heavy import, only when needed

        v = cfg.voice
        model, voices = cfg.path(v.model_file), cfg.path(v.voices_file)
        if not model.exists() or not voices.exists():
            raise FileNotFoundError(f"Brak plików modelu Kokoro ({model.name}, {voices.name}) - uruchom setup.ps1")
        self.kokoro = Kokoro(str(model), str(voices))
        self.voice = v.voice
        self.speed = float(v.speed)
        self.lang = "en-gb" if v.voice.startswith("b") else "en-us"
        self.sentence_pause = float(v.sentence_pause)
        self.paragraph_pause = float(v.paragraph_pause)
        self.scene_pause = float(v.scene_pause)
        self.sr = 24000

    def _say(self, text: str) -> np.ndarray:
        samples, sr = self.kokoro.create(text, voice=self.voice, speed=self.speed, lang=self.lang)
        self.sr = sr
        return _trim(np.asarray(samples, dtype=np.float32), sr)

    def narrate(
        self, scenes: list[str], out_wav: Path, progress: Callable[[float], None] | None = None
    ) -> tuple[float, list[float]]:
        """Reads all scenes into one WAV. Returns (duration_s, start time of each scene in seconds)."""
        chunks: list[np.ndarray] = []
        scene_starts: list[float] = []
        length = 0
        total_sentences = sum(len(split_sentences(p)) for s in scenes for p in s.split("\n\n")) or 1
        done = 0

        def silence(seconds: float) -> np.ndarray:
            return np.zeros(int(seconds * self.sr), dtype=np.float32)

        for si, scene in enumerate(scenes):
            if si > 0:
                chunks.append(silence(self.scene_pause))
                length += chunks[-1].size
            scene_starts.append(length / self.sr)
            paragraphs = [p for p in scene.split("\n\n") if p.strip()]
            for pi, para in enumerate(paragraphs):
                if pi > 0:
                    chunks.append(silence(self.paragraph_pause))
                    length += chunks[-1].size
                for ti, sentence in enumerate(split_sentences(para)):
                    if ti > 0:
                        chunks.append(silence(self.sentence_pause))
                        length += chunks[-1].size
                    audio = self._say(sentence)
                    chunks.append(audio)
                    length += audio.size
                    done += 1
                    if progress:
                        progress(done / total_sentences)

        audio = np.concatenate(chunks) if chunks else np.zeros(self.sr, dtype=np.float32)
        audio = normalize(audio)
        write_wav(out_wav, audio, self.sr)
        return audio.size / self.sr, scene_starts


def normalize(x: np.ndarray, target_rms: float = 0.1, peak: float = 0.89) -> np.ndarray:
    """Brings speech to about -20 dBFS RMS without clipping."""
    voiced = x[np.abs(x) > 0.01]
    if voiced.size == 0:
        return x
    rms = float(np.sqrt(np.mean(voiced ** 2)))
    gain = target_rms / max(rms, 1e-6)
    max_abs = float(np.max(np.abs(x)))
    gain = min(gain, peak / max(max_abs, 1e-6))
    return (x * gain).astype(np.float32)
