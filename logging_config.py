from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


def configure_logging(log_dir: str | Path | None = None, level: int = logging.INFO) -> Path:
    """Configure one rotating application log without affecting library users."""
    target_dir = Path(log_dir) if log_dir else Path.home() / ".sulang" / "logs"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "sulang-ide.log"
    root = logging.getLogger()
    root.setLevel(level)
    if not any(isinstance(item, RotatingFileHandler) for item in root.handlers):
        handler = RotatingFileHandler(target, maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
    return target
