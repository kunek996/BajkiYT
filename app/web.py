"""Review panel: watch, edit, approve and download the generated videos."""
from __future__ import annotations

import base64
import secrets
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from . import pipeline
from .config import Config
from .db import DB
from .worker import Worker

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).with_name("templates")))
MEDIA = {"video.mp4": "video/mp4", "thumbnail.jpg": "image/jpeg"}


def _fmt_minutes(sec: float) -> str:
    return f"{int(sec // 60)}:{int(sec % 60):02d}" if sec else "-"


TEMPLATES.env.filters["minutes"] = _fmt_minutes


def create_app(cfg: Config) -> FastAPI:
    db = DB(cfg.db_path)
    worker = Worker(cfg, db)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        worker.start()
        yield
        worker.stop()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def basic_auth(request: Request, call_next):
        if cfg.panel_password:
            ok = False
            header = request.headers.get("authorization", "")
            if header.startswith("Basic "):
                try:
                    user, _, pw = base64.b64decode(header[6:]).decode("utf-8").partition(":")
                    ok = secrets.compare_digest(user.encode(), cfg.panel_user.encode()) and \
                        secrets.compare_digest(pw.encode(), cfg.panel_password.encode())
                except (ValueError, UnicodeDecodeError):
                    ok = False
            if not ok:
                return Response("Wymagane logowanie", status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="Studio", charset="UTF-8"'})
        if request.method == "POST":
            # Block forms submitted from other websites (the browser remembers the panel login).
            origin = request.headers.get("origin")
            if origin and urlsplit(origin).netloc != request.headers.get("host", ""):
                return Response("Niedozwolone źródło żądania", status_code=403)
        return await call_next(request)

    def back(video_id: int | None = None) -> RedirectResponse:
        return RedirectResponse(f"/video/{video_id}" if video_id else "/", status_code=303)

    def get_or_404(video_id: int) -> dict:
        v = db.get(video_id)
        if not v:
            raise HTTPException(404, "Nie ma takiego filmu")
        return v

    # ------------------------------------------------------------------ pages
    @app.get("/")
    def index(request: Request):
        month = date.today().replace(day=1).isoformat()
        all_rows = db.list(limit=500)
        ctx = {
            "cfg": cfg,
            "ready": [v for v in all_rows if v["status"] == "ready"][::-1],
            "approved": sorted([v for v in all_rows if v["status"] in ("approved", "uploading")],
                               key=lambda v: v["publish_at"] or "9999"),
            "working": [v for v in all_rows if v["status"] in ("queued", "generating")][::-1],
            "published": [v for v in all_rows if v["status"] == "published"][:10],
            "other": [v for v in all_rows if v["status"] in ("rejected", "failed")][:10],
            "month_cost": sum(v["cost_usd"] for v in all_rows if v["created_at"] >= month),
            "auto": cfg.schedule.auto_generate,
        }
        return TEMPLATES.TemplateResponse(request, "index.html", ctx)

    @app.get("/video/{video_id}")
    def video_page(request: Request, video_id: int):
        v = get_or_404(video_id)
        story = pipeline.story_of(cfg, video_id)
        folder = pipeline.video_folder(cfg, video_id)
        ctx = {"cfg": cfg, "v": v, "story": story, "has_video": (folder / "video.mp4").exists(),
               "suggested": pipeline.next_publish_slot(cfg, db)}
        return TEMPLATES.TemplateResponse(request, "video.html", ctx)

    @app.get("/media/{video_id}/{name}")
    def media(video_id: int, name: str, download: int = 0):
        if name not in MEDIA:
            raise HTTPException(404)
        path = pipeline.video_folder(cfg, video_id) / name
        if not path.exists():
            raise HTTPException(404)
        filename = f"{video_id:05d}_{name}" if download else None
        return FileResponse(path, media_type=MEDIA[name], filename=filename)

    @app.get("/status")
    def status():
        working = db.list(["queued", "generating"])
        return {"busy": worker.busy, "working": [{"id": v["id"], "stage": v["stage"]} for v in working]}

    # ---------------------------------------------------------------- actions
    @app.post("/generate")
    def generate(topic: str = Form(""), demo: str = Form("")):
        db.create(topic=topic, demo=bool(demo))
        worker.poke()
        return back()

    @app.post("/video/{video_id}/save")
    def save(video_id: int, title: str = Form(...), description: str = Form(""), tags: str = Form(""),
             publish_at: str = Form("")):
        get_or_404(video_id)
        tag_list = [t.strip() for t in tags.replace("\n", ",").split(",") if t.strip()]
        db.update(video_id, title=title.strip()[:100], description=description.strip(), tags=tag_list,
                  publish_at=publish_at.strip().replace("T", " "))
        return back(video_id)

    @app.post("/video/{video_id}/approve")
    def approve(video_id: int):
        v = get_or_404(video_id)
        fields = {"status": "approved"}
        if not v["publish_at"]:
            fields["publish_at"] = pipeline.next_publish_slot(cfg, db)
        db.update(video_id, **fields)
        if cfg.youtube.upload_enabled:
            worker.poke()
        return back()

    @app.post("/video/{video_id}/reject")
    def reject(video_id: int):
        get_or_404(video_id)
        db.update(video_id, status="rejected", publish_at="")
        worker.poke()  # the buffer has room again
        return back()

    @app.post("/video/{video_id}/unapprove")
    def unapprove(video_id: int):
        get_or_404(video_id)
        db.update(video_id, status="ready", publish_at="")
        return back(video_id)

    @app.post("/video/{video_id}/published")
    def mark_published(video_id: int, youtube_url: str = Form("")):
        get_or_404(video_id)
        db.update(video_id, status="published", youtube_url=youtube_url.strip())
        worker.poke()
        return back()

    @app.post("/video/{video_id}/retry")
    def retry(video_id: int):
        v = get_or_404(video_id)
        db.create(topic=v["topic"], demo=bool(v["demo"]))
        worker.poke()
        return back()

    @app.post("/video/{video_id}/delete")
    def delete(video_id: int):
        v = get_or_404(video_id)
        if v["status"] == "generating":
            raise HTTPException(409, "Film jest w trakcie generowania")
        pipeline.delete_files(cfg, video_id)
        db.delete(video_id)
        worker.poke()
        return back()

    return app
