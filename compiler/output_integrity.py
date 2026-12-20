"""校验增量构建已经发布的主产物、运行库及符号文件。"""

import hashlib
from pathlib import Path


def output_digests(output: Path, runtime_names: list[str]) -> dict[str, str]:
    """按块计算内容摘要，状态文件中的相对路径必须留在输出目录。"""
    root = output.parent.resolve()
    paths = [output, *(root / name for name in runtime_names)]
    for suffix in (".pdb", ".lib"):
        companion = output.with_suffix(suffix)
        if companion != output and companion.is_file():
            paths.append(companion)
    result = {}
    for path in paths:
        if root not in path.resolve().parents:
            raise ValueError("构建产物超出输出目录")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            block = stream.read(1024 * 1024)
            if path == output and not block:
                raise ValueError("构建主产物为空")
            while block:
                digest.update(block)
                block = stream.read(1024 * 1024)
        result[path.relative_to(root).as_posix()] = digest.hexdigest()
    return result
