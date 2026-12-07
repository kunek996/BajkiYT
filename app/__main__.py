"""Entry point.

    python -m app serve                 panel www + automatyczne generowanie
    python -m app generate [--demo] [--topic "..."]   jeden film od razu (test)
    python -m app preview               przykładowe grafiki do data/preview
    python -m app youtube-auth          jednorazowe logowanie do YouTube API (opcjonalne)
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from .config import Config


def setup_logging(cfg: Config) -> None:
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(cfg.data_dir / "studio.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpx2").setLevel(logging.WARNING)
    logging.getLogger("phonemizer").setLevel(logging.ERROR)  # harmless "words count mismatch" noise
    # Windows: browsers drop connections while seeking in a video -> harmless ConnectionResetError spam
    logging.getLogger("asyncio").setLevel(logging.CRITICAL)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app")
    parser.add_argument("--config", default="", help="inny plik ustawień kanału zamiast channel.toml")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve", help="panel www + automatyczne generowanie")
    gen = sub.add_parser("generate", help="wygeneruj jeden film teraz")
    gen.add_argument("--demo", action="store_true", help="przykładowa krótka historia, bez Claude (za darmo)")
    gen.add_argument("--topic", default="", help="temat historii")
    sub.add_parser("preview", help="przykładowe grafiki")
    sub.add_parser("youtube-auth", help="logowanie do YouTube API")
    args = parser.parse_args()

    if args.config:
        os.environ["STUDIO_CONFIG"] = args.config
    cfg = Config()
    setup_logging(cfg)

    if args.cmd == "serve":
        loopback = cfg.panel_host in ("127.0.0.1", "localhost", "::1")
        if not loopback and not cfg.panel_password:
            print("Ustaw PANEL_PASSWORD w pliku .env, zanim udostępnisz panel w sieci (PANEL_HOST=%s)." % cfg.panel_host)
            return 2
        import uvicorn

        from .web import create_app

        uvicorn.run(create_app(cfg), host=cfg.panel_host, port=cfg.panel_port, log_level="warning")
        return 0

    if args.cmd == "generate":
        from . import pipeline
        from .db import DB

        db = DB(cfg.db_path)
        vid = db.create(topic=args.topic, demo=args.demo)
        db.update(vid, status="generating")
        try:
            pipeline.produce(cfg, db, vid)
        except Exception as exc:
            db.update(vid, status="failed", stage="", error=str(exc)[:1000])
            raise
        print(f"Gotowe: {pipeline.video_folder(cfg, vid)}")
        return 0

    if args.cmd == "preview":
        from .visuals import preview_all

        for p in preview_all(cfg.data_dir / "preview"):
            print(p)
        return 0

    if args.cmd == "youtube-auth":
        from .youtube import authorize

        authorize(cfg)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
