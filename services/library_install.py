"""仅解包并检查支持库声明，不执行包内程序。"""

import json
import re
import shutil
import stat
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

from modules.compatibility import version_matches
from modules.manifest import ModuleManifest
from services.release_versions import issues as version_issues
from services.release_versions import requirements
from storage.project_lock import project_write_lock

MARKER = ".sulang-installed"


def _check_name(part: str) -> None:
    if (
        not part
        or part.endswith((" ", "."))
        or re.search(r'[\x00-\x1f\\:*?"<>|]', part)
        or re.fullmatch(r"CON|PRN|AUX|NUL|COM[0-9¹²³]|LPT[0-9¹²³]", part.split(".")[0].rstrip(), re.IGNORECASE)
        or part.casefold() == MARKER
    ):
        raise ValueError("支持库包含无效文件名")


def _extract(source: Path, folder: Path) -> ModuleManifest:
    manifests = []
    seen = set()
    with ZipFile(source) as archive:
        if len(archive.filelist) > 10000 or sum(i.file_size for i in archive.filelist) > 512 << 20:
            raise ValueError("支持库解压大小或文件数超限")
        for entry in archive.infolist():
            name = entry.orig_filename.removesuffix("/")
            if name.casefold() in seen or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("支持库包含重复路径或链接")
            seen.add(name.casefold())
            parts = name.split("/")
            for part in parts:
                _check_name(part)
            target = folder.joinpath(*parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if target.suffix.lower() == ".sulib":
                if entry.file_size > 2 << 20:
                    raise ValueError("清单大小超限")
                manifests.append(target)
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as src, target.open("xb") as dest:
                shutil.copyfileobj(src, dest)
    if len(manifests) != 1:
        raise ValueError("每个支持库包需要一份 .sulib 清单")
    root = manifests[0].parent
    if root != folder and (root.parent != folder or list(folder.iterdir()) != [root]):
        raise ValueError("请将清单放在包根目录或唯一的一级目录")
    raw = json.loads(manifests[0].read_text(encoding="utf8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("version"), str) or not isinstance(raw.get("id"), str):
        raise TypeError("清单必须明确声明字符串类型的 id 和 version")
    manifest = ModuleManifest.load(manifests[0])
    _check_name(manifest.id)
    issues = manifest.diagnostics()
    if issues:
        raise ValueError("支持库不完整，" + "，".join(issues[:3]))
    return manifest


def install_library(source: Path, item: dict, directory: Path) -> Path:
    directory = directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory, prefix=".install-") as folder:
        staging = Path(folder) / "package"
        manifest = _extract(source, staging)
        assert manifest.root is not None
        if (manifest.id, manifest.version, manifest.name) != (item["key"], item["version"], item["name"]):
            raise ValueError("清单与发布信息不一致")
        # 用户库可以跨项目共用，只在安装时检查 IDE 接口，平台和构建配置由引用时检查。
        if any(item.get(field) != value for field, value in requirements(manifest).items()):
            raise ValueError("清单中的兼容性信息与发布记录不一致")
        issues = version_issues(item)
        if issues:
            raise ValueError("，".join(issues))
        target = directory / manifest.id
        (manifest.root / MARKER).write_text(manifest.id, encoding="utf8")
        with project_write_lock(directory):
            backup = directory / f".backup-{manifest.id}-{uuid4().hex}"
            if target.is_symlink() or target.resolve() != target.absolute():
                raise ValueError("不能覆盖链接目录")
            if target.exists():
                marker = target / MARKER
                if not marker.is_file() or marker.read_text(encoding="utf8") != manifest.id:
                    raise ValueError("该目录已有手动安装的支持库，请先自行迁移")
                files = list(target.glob("*.sulib"))
                if len(files) != 1:
                    raise ValueError("本机支持库清单异常")
                old = ModuleManifest.load(files[0])
                if old.id != manifest.id or not version_matches(manifest.version, ">" + old.version):
                    raise ValueError("本机已有相同或更高版本，或支持库标识不一致")
                target.rename(backup)
            try:
                manifest.root.rename(target)
            except OSError:
                if backup.exists():
                    backup.rename(target)
                raise
        return target
