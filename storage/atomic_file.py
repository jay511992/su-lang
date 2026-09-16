from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4


def atomic_write_text(
    path: str | Path,
    content: str,
    *,
    encoding: str = "utf-8",
) -> Path:
    """使用唯一临时文件原子写入文本，并在失败后清理残留。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp-{uuid4().hex}")
    try:
        temporary.write_text(content, encoding=encoding)
        os.replace(temporary, target)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            # 清理失败不能覆盖真正的写入或替换异常。
            pass
        raise
    return target
