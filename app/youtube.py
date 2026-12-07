"""Optional upload through the YouTube Data API v3.

Off by default (channel.toml -> [youtube] upload_enabled = false). Videos uploaded by an API project
that has not passed Google's audit are locked as private, so keep manual upload until the audit is done.

Extra packages:  pip install -r requirements-youtube.txt
One-time login:  python -m app youtube-auth
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .config import Config

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube"]


def _credentials(cfg: Config, interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token_path = cfg.path(cfg.youtube.token_file)
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("Brak autoryzacji YouTube - uruchom: python -m app youtube-auth")
        secrets = cfg.path(cfg.youtube.client_secrets_file)
        if not secrets.exists():
            raise FileNotFoundError(f"Brak pliku {secrets} (pobierz go z Google Cloud Console)")
        flow = InstalledAppFlow.from_client_secrets_file(str(secrets), SCOPES)
        creds = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(creds.to_json(), encoding="utf-8")
    return creds


def authorize(cfg: Config) -> None:
    _credentials(cfg, interactive=True)
    print("Autoryzacja YouTube zapisana.")


def upload(cfg: Config, video: dict, folder: Path) -> str:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    yt = build("youtube", "v3", credentials=_credentials(cfg))
    status: dict = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
    if video.get("publish_at"):
        local = datetime.fromisoformat(video["publish_at"]).astimezone()  # server's local time zone
        if local > datetime.now().astimezone():
            status["publishAt"] = local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        else:
            status["privacyStatus"] = "public"
    body = {
        "snippet": {
            "title": video["title"][:100],
            "description": video["description"][:5000],
            "tags": video["tags"],
            "categoryId": str(cfg.youtube.category_id),
            "defaultLanguage": cfg.youtube.default_language,
            "defaultAudioLanguage": cfg.youtube.default_language,
        },
        "status": status,
    }
    media = MediaFileUpload(str(folder / "video.mp4"), mimetype="video/mp4", chunksize=16 * 1024 * 1024, resumable=True)
    request = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response["id"]
    thumb = folder / "thumbnail.jpg"
    if thumb.exists():
        try:
            yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumb), mimetype="image/jpeg")).execute()
        except Exception:
            pass  # custom thumbnails need a verified channel; the video itself is uploaded
    return video_id
