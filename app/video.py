"""Assembles the final MP4 with ffmpeg: still images with slow crossfades + narration + ambience.

Each image is encoded as its own short clip (with the crossfade from the previous image at its start),
then the clips are joined without re-encoding and the audio is mixed in. This keeps memory use flat
no matter how long the video is.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Callable

X264 = ["-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-crf", "21", "-pix_fmt", "yuv420p",
        "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709"]


def ffmpeg_exe() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg  # ships its own ffmpeg build

    return imageio_ffmpeg.get_ffmpeg_exe()


def plan_segments(starts: list[float], min_len: float) -> list[int]:
    """Indices of image starts to keep so every image stays on screen at least min_len seconds."""
    keep = [0]
    for i in range(1, len(starts)):
        if starts[i] - starts[keep[-1]] >= min_len:
            keep.append(i)
    return keep


def _run(cmd: list[str], total: float | None = None, progress: Callable[[float], None] | None = None) -> None:
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert proc.stdout is not None
    for line in proc.stdout:
        if progress and total and line.startswith("out_time_us="):
            try:
                progress(min(1.0, int(line.split("=", 1)[1]) / 1e6 / total))
            except ValueError:
                pass
    err = proc.stderr.read() if proc.stderr else ""
    if proc.wait() != 0:
        raise RuntimeError(f"ffmpeg zakończył się błędem: {err.strip()[-800:]}")


def _still(index: int, seconds: float, fps: int) -> str:
    return (f"[{index}:v]scale=out_range=tv:out_color_matrix=bt709,format=yuv420p,fps={fps},"
            f"trim=duration={seconds:.4f},setpts=PTS-STARTPTS,settb=AVTB,setsar=1")


def _clip(ff: str, prev: Path | None, cur: Path, frames: int, fps: int, crossfade: float,
          fade_in: float, fade_out: float, out: Path) -> None:
    seconds = frames / fps
    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats"]
    filters = []
    if prev is not None:
        cmd += ["-loop", "1", "-framerate", "1", "-t", f"{crossfade + 1:.3f}", "-i", str(prev)]
        cmd += ["-loop", "1", "-framerate", "1", "-t", f"{seconds + 1:.3f}", "-i", str(cur)]
        filters.append(_still(0, crossfade, fps) + "[a]")
        filters.append(_still(1, seconds, fps) + "[b]")
        filters.append(f"[a][b]xfade=transition=fade:duration={crossfade:.3f}:offset=0[v]")
    else:
        cmd += ["-loop", "1", "-framerate", "1", "-t", f"{seconds + 1:.3f}", "-i", str(cur)]
        filters.append(_still(0, seconds, fps) + "[v]")
    last = "v"
    if fade_in:
        filters.append(f"[{last}]fade=t=in:st=0:d={fade_in:.3f}[fi]")
        last = "fi"
    if fade_out:
        filters.append(f"[{last}]fade=t=out:st={max(0.0, seconds - fade_out):.3f}:d={fade_out:.3f}[fo]")
        last = "fo"
    cmd += ["-filter_complex", ";".join(filters), "-map", f"[{last}]", *X264,
            "-r", str(fps), "-g", str(fps * 10), "-frames:v", str(frames), "-an", str(out)]
    _run(cmd)


def assemble(
    images: list[Path],
    starts: list[float],
    total: float,
    narration: Path,
    narration_offset: float,
    ambient: Path | None,
    ambient_db: float,
    out: Path,
    fps: int = 24,
    crossfade: float = 4.0,
    progress: Callable[[float], None] | None = None,
) -> None:
    """images[k] starts fading in at starts[k] (starts[0] must be 0) and stays until the next one."""
    ff = ffmpeg_exe()
    work = out.parent / "clips"
    work.mkdir(exist_ok=True)
    n = len(images)
    bounds = [*starts, total]
    frame_marks = [round(b * fps) for b in bounds]
    clips: list[Path] = []
    for k in range(n):
        frames = frame_marks[k + 1] - frame_marks[k]
        clip = work / f"clip_{k:03d}.mp4"
        _clip(ff, images[k - 1] if k else None, images[k], frames, fps, crossfade,
              fade_in=2.5 if k == 0 else 0.0, fade_out=6.0 if k == n - 1 else 0.0, out=clip)
        clips.append(clip)
        if progress:
            progress(0.9 * (k + 1) / n)

    listing = work / "clips.txt"
    listing.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")

    cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
           "-f", "concat", "-safe", "0", "-i", str(listing), "-i", str(narration)]
    if ambient:
        cmd += ["-stream_loop", "-1", "-i", str(ambient)]
    delay_ms = int(narration_offset * 1000)
    parts = [f"[1:a]aresample=48000,pan=stereo|c0=c0|c1=c0,adelay={delay_ms}:all=1,apad[voice]"]
    if ambient:
        parts.append(
            f"[2:a]aresample=48000,aformat=channel_layouts=stereo,volume={ambient_db:.1f}dB,"
            f"afade=t=in:st=0:d=4,afade=t=out:st={max(0.0, total - 12):.3f}:d=12[amb]"
        )
        parts.append(f"[voice][amb]amix=inputs=2:duration=longest:normalize=0,atrim=duration={total:.3f},"
                     f"alimiter=limit=0.95[aout]")
    else:
        parts.append(f"[voice]atrim=duration={total:.3f}[aout]")
    cmd += ["-filter_complex", ";".join(parts), "-map", "0:v", "-map", "[aout]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart",
            "-t", f"{total:.3f}", str(out)]
    _run(cmd, total, (lambda f: progress(0.9 + 0.1 * f)) if progress else None)
    shutil.rmtree(work, ignore_errors=True)
