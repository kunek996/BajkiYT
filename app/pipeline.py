"""One full production run: story -> narration -> images -> ambience -> video."""
from __future__ import annotations

import json
import logging
import shutil
import time
from datetime import datetime, timedelta
from pathlib import Path

from . import audio, video, visuals
from .config import Config
from .db import DB
from .story import Story, load_demo_story, write_story
from .tts import Narrator

log = logging.getLogger("studio")

THUMB = "thumbnail.jpg"
VIDEO = "video.mp4"
STORY = "story.json"


def video_folder(cfg: Config, video_id: int) -> Path:
    return cfg.videos_dir / f"{video_id:05d}"


def compose_description(cfg: Config, story: Story) -> str:
    parts = [story.description.strip(), cfg.channel.description_footer.strip()]
    return "\n\n".join(p for p in parts if p)


def next_publish_slot(cfg: Config, db: DB) -> str:
    hh, mm = (int(v) for v in str(cfg.schedule.publish_time).split(":"))
    now = datetime.now()
    earliest = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if earliest < now + timedelta(hours=2):
        earliest += timedelta(days=1)
    latest = db.latest_publish_at()
    slot = earliest
    if latest:
        try:
            prev = datetime.fromisoformat(latest).replace(hour=hh, minute=mm)
            slot = max(earliest, prev + timedelta(days=int(cfg.schedule.publish_every_days)))
        except ValueError:
            pass
    return slot.strftime("%Y-%m-%d %H:%M")


def produce(cfg: Config, db: DB, video_id: int) -> None:
    row = db.get(video_id)
    if row is None:
        raise ValueError(f"Brak filmu {video_id}")
    folder = video_folder(cfg, video_id)
    folder.mkdir(parents=True, exist_ok=True)

    timings: list[tuple[str, float]] = []

    def stage(text: str, frac: float | None = None) -> None:
        if not timings or timings[-1][0] != text:
            timings.append((text, time.monotonic()))
        db.update(video_id, stage=f"{text} {int(frac * 100)}%" if frac is not None else text)

    # 1. story
    stage("Pisanie historii (Claude)")
    if row["demo"]:
        story, usage = load_demo_story(), {"cost_usd": 0.0}
    else:
        story, usage = write_story(cfg, db.recent_titles(), row["topic"])
        log.info("Film %s: %s słów, tokeny %s/%s, koszt ~$%.3f", video_id, story.word_count(),
                 usage["input_tokens"], usage["output_tokens"], usage["cost_usd"])
    (folder / STORY).write_text(story.model_dump_json(indent=2), encoding="utf-8")
    db.update(video_id, title=story.title, description=compose_description(cfg, story), tags=story.tags,
              thumbnail_text=story.thumbnail_text, cost_usd=usage["cost_usd"])

    # 2. narration
    stage("Narracja (Kokoro)", 0)
    narrator = Narrator(cfg)
    narration_wav = folder / "narration.wav"
    duration, scene_starts = narrator.narrate(
        [s.narration for s in story.scenes], narration_wav, progress=lambda f: stage("Narracja (Kokoro)", f)
    )

    # 3. images
    stage("Grafika")
    v = cfg.video
    size = (int(v.width), int(v.height))
    fonts = {"regular": v.font_file, "bold": v.font_bold_file}
    base_seed = video_id * 1000
    scene_imgs: list[Path] = []
    for i, sc in enumerate(story.scenes):
        img = visuals.render_scene(sc.setting, sc.time_of_day, sc.weather, sc.moon, story.palette, size, base_seed + i)
        p = folder / f"scene_{i:02d}.jpg"
        img.save(p, quality=95)
        scene_imgs.append(p)
        if i == 0:
            card = visuals.render_title_card(img, story.title, cfg.channel.name, fonts)
            card_path = folder / "title_card.jpg"
            card.save(card_path, quality=95)
    thumb_scene = next((s for s in story.scenes if s.moon != "none"), story.scenes[0])
    visuals.render_thumbnail(thumb_scene.model_dump(), story.palette, story.thumbnail_text, cfg.channel.name,
                             base_seed + 999, fonts).save(folder / THUMB, quality=92)

    # 4. ambience
    stage("Tło dźwiękowe")
    amb_cfg = cfg.ambience
    ambient_path: Path | None = audio.pick_music(amb_cfg.music_dir, cfg.root)
    if ambient_path is None and amb_cfg.type != "none":
        ambient_path = folder / "ambient.wav"
        audio.make_ambient_loop(amb_cfg.type, ambient_path, seed=base_seed)

    # 5. timeline + video
    intro, outro, xf = float(v.intro_seconds), float(v.outro_seconds), float(v.crossfade)
    total = intro + duration + outro
    images = [card_path, scene_imgs[0]]
    starts = [0.0, intro + 9.0]
    for i in range(1, len(scene_imgs)):
        images.append(scene_imgs[i])
        starts.append(intro + scene_starts[i] - xf / 2)
    keep = video.plan_segments(starts, min_len=xf + 2)
    images = [images[k] for k in keep]
    starts = [starts[k] for k in keep]

    stage("Montaż wideo", 0)
    tmp_out = folder / "video.tmp.mp4"
    video.assemble(images, starts, total, narration_wav, intro, ambient_path, float(amb_cfg.volume_db),
                   tmp_out, fps=int(v.fps), crossfade=xf, progress=lambda f: stage("Montaż wideo", f))
    tmp_out.replace(folder / VIDEO)

    if not v.keep_intermediate:
        for p in [*scene_imgs, folder / "title_card.jpg", narration_wav, folder / "ambient.wav"]:
            p.unlink(missing_ok=True)

    db.update(video_id, status="ready", stage="", error="", duration_sec=round(total, 1))
    end = time.monotonic()
    spent = ", ".join(
        f"{name}: {((timings[i + 1][1] if i + 1 < len(timings) else end) - t0):.0f}s"
        for i, (name, t0) in enumerate(timings)
    )
    log.info("Film %s gotowy: %s (%.1f min). Czas etapów: %s", video_id, story.title, total / 60, spent)


def delete_files(cfg: Config, video_id: int) -> None:
    shutil.rmtree(video_folder(cfg, video_id), ignore_errors=True)


def story_of(cfg: Config, video_id: int) -> dict | None:
    p = video_folder(cfg, video_id) / STORY
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
