from __future__ import annotations

import hashlib
import json
import shutil
import stat
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

Progress = Callable[[str], None]
_MARKER = ".sulang-package.json"
_CHUNK_SIZE = 1024 * 1024
_MAX_UNPACKED_SIZE = 4 * 1024 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class ToolPackage:
    name: str
    version: str
    url: str
    size: int
    sha256: str
    archive_root: str
    required_files: tuple[str, ...]


# Fixed official release assets and SHA-256 digests from the corresponding
# GitHub Releases metadata. Updating a toolchain is an explicit code change.
PACKAGES = (
    ToolPackage(
        "cmake", "4.4.3",
        "https://github.com/Kitware/CMake/releases/download/v4.4.3/cmake-4.4.3-windows-x86_64.zip",
        54408599, "4d52ebab7193a698651639ed80d8d04fd903358843572cf44c7fd234cb7c26ab",
        "cmake-4.4.3-windows-x86_64", ("bin/cmake.exe",)),
    ToolPackage(
        "ninja", "1.13.2",
        "https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip",
        291570, "07fc8261b42b20e71d1720b39068c2e14ffcee6396b76fb7a795fb460b78dc65",
        "", ("ninja.exe",)),
    ToolPackage(
        "mingw64", "16.2.0posix-14.0.0-ucrt-r1",
        "https://github.com/brechtsanders/winlibs_mingw/releases/download/16.2.0posix-14.0.0-ucrt-r1/"
        "winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r1.zip",
        274029684, "c1f52294597c0b73786b2a78eb5d176d89226d2f21875eab75e783a8b1cefcc4",
        "mingw64", ("bin/gcc.exe", "bin/g++.exe", "bin/gdb.exe")),
)


def _report(progress: Progress | None, message: str) -> None:
    if progress is not None:
        progress(message)


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _is_link(path: Path) -> bool:
    """兼容 Python 3.10 检测符号链接和 Windows 目录联接。"""
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _safe_relative_path(name: str) -> PurePosixPath:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    windows = PureWindowsPath(normalized)
    reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
                *(f"lpt{i}" for i in range(1, 10))}
    if (not normalized or path.is_absolute() or windows.anchor or not path.parts
            or ".." in path.parts or "\0" in normalized
            or any(part.endswith((".", " ")) or ":" in part
                   or part.split(".")[0].casefold() in reserved for part in path.parts)):
        raise ValueError(f"工具压缩包包含非法路径：{name}")
    return path


def _download(package: ToolPackage, archive: Path, progress: Progress | None) -> None:
    if urlparse(package.url).scheme != "https":
        raise ValueError("工具包必须通过 HTTPS 下载")
    request = Request(package.url, headers={"User-Agent": "SuLang-IDE-Toolchain-Installer/1.0"})
    digest = hashlib.sha256()
    received = 0
    last_percent = -1
    _report(progress, f"正在下载 {package.name} {package.version}（{package.size / 1048576:.1f} MiB）")
    with urlopen(request, timeout=30) as response, archive.open("wb") as output:
        if urlparse(response.geturl()).scheme != "https":
            raise ValueError("工具下载被重定向到非 HTTPS 地址")
        while chunk := response.read(_CHUNK_SIZE):
            received += len(chunk)
            if received > package.size:
                raise ValueError(f"{package.name} 下载大小与官方发布不一致")
            output.write(chunk)
            digest.update(chunk)
            percent = int(received * 100 / package.size)
            if percent != last_percent:
                _report(progress, f"{package.name} 下载进度：{percent}%（{received / 1048576:.1f} MiB）")
                last_percent = percent
    if received != package.size or digest.hexdigest() != package.sha256:
        raise ValueError(f"{package.name} 下载完整性校验失败，请重试")


def _extract(archive: Path, destination: Path, progress: Progress | None) -> None:
    with ZipFile(archive) as source:
        members = source.infolist()
        if len(members) > 100000 or sum(item.file_size for item in members) > _MAX_UNPACKED_SIZE:
            raise ValueError("工具压缩包超出允许的解压大小")
        entries: list[tuple[ZipInfo, Path]] = []
        seen: set[str] = set()
        for item in members:
            relative = _safe_relative_path(item.filename)
            key = relative.as_posix().casefold()
            mode = item.external_attr >> 16
            if (key in seen or stat.S_ISLNK(mode) or item.external_attr & 0x400
                    or (stat.S_IFMT(mode) and not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)))
                    or item.flag_bits & 1):
                raise ValueError(f"工具压缩包包含重复路径、链接或特殊文件：{item.filename}")
            seen.add(key)
            target = destination.joinpath(*relative.parts).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError(f"工具压缩包路径越界：{item.filename}")
            entries.append((item, target))
        _report(progress, f"正在解压并保留完整工具依赖（{len(entries)} 项）")
        for item, target in entries:
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with source.open(item) as stream, target.open("xb") as output:
                    shutil.copyfileobj(stream, output, _CHUNK_SIZE)


def _manifest(package: ToolPackage, root: Path) -> dict[str, object]:
    files = {}
    for path in root.rglob("*"):
        if _is_link(path):
            raise ValueError("工具安装目录不能包含链接")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = {"size": path.stat().st_size, "sha256": _file_digest(path)}
    for name in package.required_files:
        if name not in files or not files[name]["size"]:
            raise ValueError(f"{package.name} 压缩包缺少必须的程序：{name}")
    if _MARKER in files:
        raise ValueError("工具压缩包包含保留的安装清单")
    return {"name": package.name, "version": package.version, "archive_sha256": package.sha256, "files": files}


def _installed(package: ToolPackage, root: Path) -> bool:
    try:
        if _is_link(root):
            return False
        manifest = json.loads((root / _MARKER).read_text(encoding="utf-8"))
        if (manifest.get("name") != package.name or manifest.get("version") != package.version
                or manifest.get("archive_sha256") != package.sha256):
            return False
        files = manifest["files"]
        if not isinstance(files, dict) or any(name not in files for name in package.required_files):
            return False
        for name, details in files.items():
            relative = _safe_relative_path(name)
            target = root.joinpath(*relative.parts)
            if (not target.resolve().is_relative_to(root.resolve()) or _is_link(target)
                    or not target.is_file() or target.stat().st_size != details["size"]
                    or _file_digest(target) != details["sha256"]):
                return False
        return True
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _install_package(package: ToolPackage, destination: Path, progress: Progress | None) -> None:
    target = destination / package.name
    if _installed(package, target):
        _report(progress, f"{package.name} {package.version} 已安装且完整，跳过下载")
        return
    if _is_link(target) or (target.exists() and not target.is_dir()):
        raise ValueError(f"工具安装目标必须是普通目录：{target}")
    with tempfile.TemporaryDirectory(prefix=f".install-{package.name}-", dir=destination) as staging_name:
        staging = Path(staging_name)
        archive = staging / "package.zip"
        _download(package, archive, progress)
        extracted = staging / "extracted"
        extracted.mkdir()
        _extract(archive, extracted, progress)
        payload = extracted / package.archive_root if package.archive_root else extracted
        if not payload.is_dir():
            raise ValueError(f"{package.name} 压缩包目录结构不正确")
        _report(progress, f"正在校验 {package.name} 的全部文件")
        manifest = _manifest(package, payload)
        (payload / _MARKER).write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        # Keep the previous package outside temporary staging so that even a
        # failed rollback cannot let TemporaryDirectory erase the old files.
        previous = destination / f".{package.name}-previous-{uuid4().hex}"
        had_previous = target.exists()
        if had_previous:
            target.rename(previous)
        try:
            payload.rename(target)
        except OSError as install_error:
            if had_previous:
                try:
                    previous.rename(target)
                except OSError as rollback_error:
                    raise OSError(f"{package.name} 安装失败，原工具完整保留在 {previous}：{rollback_error}") from install_error
            raise
        if had_previous:
            if _is_link(previous) or not previous.resolve().is_relative_to(destination):
                raise ValueError(f"旧工具备份目录超出安装位置：{previous}")
            shutil.rmtree(previous)
        _report(progress, f"{package.name} {package.version} 安装完成：{target}")


def install_toolchain(destination: Path, progress: Progress | None = None) -> dict[str, str]:
    """Install the pinned portable Windows x64 toolchain below ``destination``.

    Complete packages are staged and verified before replacing old packages.
    No global environment variables, registry settings or administrator-only
    locations are modified. Tool executables are never run by the installer.
    """
    root = Path(destination).resolve()
    root.mkdir(parents=True, exist_ok=True)
    for package in PACKAGES:
        _install_package(package, root, progress)
    return {"cmake_path": str(root / "cmake/bin/cmake.exe"),
            "ninja": str(root / "ninja/ninja.exe"),
            "compiler": str(root / "mingw64/bin/g++.exe"),
            "debugger": str(root / "mingw64/bin/gdb.exe")}
