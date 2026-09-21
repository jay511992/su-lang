from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

# 单个日志上限 2 MiB，最多保留 3 个历史文件；总量约 8 MiB，避免长期运行无限增长。
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def configure_logging(log_dir: str | Path | None = None, level: int = logging.INFO) -> Path:
    """按需配置应用轮转日志，默认保存在用户目录 .sulang/logs。"""
    target_dir = Path(log_dir) if log_dir else Path.home() / ".sulang" / "logs"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / "sulang-ide.log"
    root = logging.getLogger()
    root.setLevel(level)
    if not any(isinstance(item, RotatingFileHandler) for item in root.handlers):
        handler = RotatingFileHandler(
            target, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
    return target
