"""Loads settings from channel.toml (production settings) and .env (secrets, panel)."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict[str, dict] = {
    "channel": {
        "name": "Quiet Hours",
        "style_notes": "",
        "description_footer": "",
    },
    "story": {
        "model": "claude-opus-5-5",
        "effort": "medium",
        "target_minutes": 25,
        "scenes": 10,
        "words_per_minute": 115,
        "price_input_per_mtok": 4.0,
        "price_output_per_mtok": 20.0,
    },
    "voice": {
        "model_file": "models/kokoro-v1.0.onnx",
        "voices_file": "models/voices-v1.0.bin",
        "voice": "bm_george",
        "speed": 0.85,
        "sentence_pause": 0.7,
        "paragraph_pause": 1.8,
        "scene_pause": 3.5,
    },
    "ambience": {
        "type": "rain",
        "volume_db": -17.0,
        "music_dir": "",
    },
    "video": {
        "width": 1920,
        "height": 1080,
        "fps": 24,
        "crossfade": 4.0,
        "intro_seconds": 6.0,
        "outro_seconds": 25.0,
        "font_file": "",
        "font_bold_file": "",
        "keep_intermediate": False,
    },
    "schedule": {
        "auto_generate": True,
        "buffer": 5,
        "max_per_day": 2,
        "check_every_minutes": 20,
        "publish_time": "21:00",
        "publish_every_days": 1,
    },
    "youtube": {
        "upload_enabled": False,
        "client_secrets_file": "secrets/client_secret.json",
        "token_file": "secrets/youtube_token.json",
        "category_id": "24",
        "default_language": "en",
    },
}


class Section(dict):
    """Dict with attribute access: cfg.story.model."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


class Config:
    def __init__(self, toml_path: Path | None = None):
        load_dotenv(ROOT / ".env")
        # STUDIO_CONFIG lets you keep several channel profiles, e.g. STUDIO_CONFIG=channel_pl.toml
        toml_path = toml_path or Path(os.getenv("STUDIO_CONFIG") or ROOT / "channel.toml")
        if not toml_path.is_absolute():
            toml_path = ROOT / toml_path
        user: dict = {}
        if toml_path.exists():
            with open(toml_path, "rb") as f:
                user = tomllib.load(f)
        for name, defaults in DEFAULTS.items():
            merged = dict(defaults)
            merged.update(user.get(name, {}))
            setattr(self, name, Section(merged))

        self.root = ROOT
        self.data_dir = ROOT / "data"
        self.videos_dir = self.data_dir / "videos"
        self.db_path = self.data_dir / "studio.sqlite3"
        self.videos_dir.mkdir(parents=True, exist_ok=True)

        self.panel_user = os.getenv("PANEL_USER", "admin")
        self.panel_password = os.getenv("PANEL_PASSWORD", "")
        self.panel_host = os.getenv("PANEL_HOST", "127.0.0.1")
        self.panel_port = int(os.getenv("PANEL_PORT", "8080"))

    def path(self, value: str) -> Path:
        """Resolve a path from the config relative to the project folder."""
        p = Path(value)
        return p if p.is_absolute() else self.root / p
