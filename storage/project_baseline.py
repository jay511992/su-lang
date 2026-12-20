"""用实际读取或发布的文本记录项目文件基线，忽略平台换行差异。"""

import hashlib
from pathlib import Path


def text_digest(text: str) -> bytes:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).digest()


class ProjectBaseline:
    def __init__(self) -> None:
        self._digests: dict[Path, bytes] = {}

    def remember(self, path: Path, text: str) -> None:
        self._digests[path.absolute()] = text_digest(text)

    def fingerprint(self, root: Path) -> str:
        """草稿关联原始磁盘版本，防止恢复后覆盖另一窗口已保存的内容。"""
        root = root.absolute()
        items = sorted((path.relative_to(root).as_posix(), digest)
                       for path, digest in self._digests.items() if path.is_relative_to(root))
        result = hashlib.sha256()
        for name, digest in items:
            result.update(name.encode("utf-8") + b"\0" + digest)
        return result.hexdigest()

    def verify_sources(self, manifest: Path) -> None:
        """清单最后发布，此时连未重写的源码也应与新清单对应。"""
        for path in self._digests:
            if path != manifest.absolute():
                self.check(path)

    def check(self, path: Path, desired: str | None = None) -> bool:
        """返回目标是否已是期望内容。未知文件仅允许原样保留。"""
        known = self._digests.get(path.absolute())
        try:
            current = text_digest(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if known is None:
                return False
        except UnicodeDecodeError:
            pass
        else:
            if desired is not None and current == text_digest(desired):
                return True
            if known == current:
                return False
        raise ValueError(f"文件已被外部修改、删除或存在同名文件，请重新加载或另存到新目录：{path}")
