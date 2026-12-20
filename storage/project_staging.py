"""新建工程在同一卷暂存，清单和资源完整后再发布。"""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_new_project(target: Path) -> Iterator[Path]:
    """仅用于全新工程，保留预先存在的空目录以及中途出现的用户文件。"""
    root = target.parent
    root.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".sulang-import-", dir=root.parent) as temporary:
        stage = Path(temporary) / root.name
        stage.mkdir()
        yield stage / target.name
        if not (stage / target.name).is_file():
            raise ValueError("导入未生成项目清单")
        # Windows 无法直接重命名到已有目录。仅移除空目录，失败时恢复。
        existed = root.exists()
        if existed:
            root.rmdir()
        try:
            stage.rename(root)
        except BaseException:
            if existed:
                root.mkdir(exist_ok=True)
            raise
