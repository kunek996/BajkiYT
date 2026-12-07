"""Background worker: keeps the review queue filled and (optionally) uploads approved videos."""
from __future__ import annotations

import logging
import threading
import traceback
from datetime import date

from . import pipeline
from .config import Config
from .db import DB

log = logging.getLogger("studio")

WAITING = ["queued", "generating", "ready", "approved", "uploading"]


class Worker:
    def __init__(self, cfg: Config, db: DB):
        self.cfg, self.db = cfg, db
        self.wake = threading.Event()
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self._run, name="worker", daemon=True)
        self.busy = False

    def start(self) -> None:
        self.db.reset_interrupted()
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.wake.set()

    def poke(self) -> None:
        """Ask the worker to look for work now (e.g. after 'Generate now' or approval)."""
        self.wake.set()

    # ------------------------------------------------------------------
    def _run(self) -> None:
        while not self.stopping.is_set():
            try:
                self._tick()
            except Exception:  # never let the worker thread die
                log.exception("Błąd w pętli workera")
            self.wake.wait(timeout=max(1, int(self.cfg.schedule.check_every_minutes)) * 60)
            self.wake.clear()

    def _tick(self) -> None:
        while not self.stopping.is_set() and (job := self.db.next_queued()):
            self._produce(job["id"])
        while not self.stopping.is_set() and self.should_auto_generate():
            self._produce(self.db.create())
        if self.cfg.youtube.upload_enabled:
            self._upload_approved()

    def should_auto_generate(self) -> bool:
        s = self.cfg.schedule
        if not s.auto_generate:
            return False
        waiting = self.db.count(WAITING)
        made_today = self.db.count_created_since(date.today().isoformat())
        return waiting < int(s.buffer) and made_today < int(s.max_per_day)

    def _produce(self, video_id: int) -> None:
        self.busy = True
        self.db.update(video_id, status="generating", stage="Start", error="")
        log.info("Generuję film %s", video_id)
        try:
            pipeline.produce(self.cfg, self.db, video_id)
        except Exception as exc:
            log.error("Film %s nieudany: %s\n%s", video_id, exc, traceback.format_exc())
            self.db.update(video_id, status="failed", stage="", error=str(exc)[:1000])
        finally:
            self.busy = False

    def _upload_approved(self) -> None:
        from . import youtube

        for v in self.db.list(["approved"]):
            if v["youtube_id"]:
                continue
            self.db.update(v["id"], status="uploading")
            try:
                vid = youtube.upload(self.cfg, v, pipeline.video_folder(self.cfg, v["id"]))
                self.db.update(v["id"], status="published", youtube_id=vid,
                               youtube_url=f"https://youtu.be/{vid}", error="")
                log.info("Film %s wysłany na YouTube: %s", v["id"], vid)
            except Exception as exc:
                log.error("Upload filmu %s nieudany: %s", v["id"], exc)
                self.db.update(v["id"], status="approved", error=f"Upload: {exc}"[:1000])
