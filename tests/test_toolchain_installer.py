"""工具链安装器的安全、完整性与回滚测试。"""

import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

from compiler import toolchain_installer as installer


def _package(content: bytes = b"tool") -> installer.ToolPackage:
    return installer.ToolPackage(
        "sample",
        "1.0",
        "https://example.invalid/sample.zip",
        len(content),
        hashlib.sha256(content).hexdigest(),
        "payload",
        ("bin/tool.exe",),
    )


def test_extract_rejects_parent_traversal_without_writing_outside(tmp_path):
    """验证压缩包目录穿越在写入前被拒绝。"""
    archive = tmp_path / "unsafe.zip"
    destination = tmp_path / "destination"
    destination.mkdir()
    with ZipFile(archive, "w") as output:
        output.writestr("../escaped.txt", "unsafe")

    with pytest.raises(ValueError, match="非法路径"):
        installer._extract(archive, destination, None)

    assert not (tmp_path / "escaped.txt").exists()


def test_extract_rejects_symbolic_link_entry(tmp_path):
    """验证归档中的符号链接不会被解压。"""
    archive = tmp_path / "link.zip"
    destination = tmp_path / "destination"
    destination.mkdir()
    link = ZipInfo("payload/bin/tool.exe")
    link.create_system = 3
    link.external_attr = 0o120777 << 16
    with ZipFile(archive, "w") as output:
        output.writestr(link, "target")

    with pytest.raises(ValueError, match="链接或特殊文件"):
        installer._extract(archive, destination, None)

    assert list(destination.rglob("*")) == []


def test_download_rejects_hash_mismatch_and_keeps_invalid_archive(tmp_path, monkeypatch):
    """验证下载内容哈希不符时报告完整性错误。"""
    content = b"unexpected"
    package = _package(content)
    package = installer.ToolPackage(
        package.name,
        package.version,
        package.url,
        package.size,
        "0" * 64,
        package.archive_root,
        package.required_files,
    )

    class Response:
        def __init__(self):
            self.content = content

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def geturl(self):
            return package.url

        def read(self, _size):
            value, self.content = self.content, b""
            return value

    monkeypatch.setattr(installer, "urlopen", lambda *_args, **_kwargs: Response())
    archive = tmp_path / "package.zip"

    with pytest.raises(ValueError, match="完整性校验失败"):
        installer._download(package, archive, None)

    assert archive.read_bytes() == content


def test_install_rolls_back_previous_package_when_publish_fails(tmp_path, monkeypatch):
    """验证发布新工具失败时恢复旧安装。"""
    package = _package()
    target = tmp_path / package.name
    target.mkdir()
    (target / "old.txt").write_text("old", encoding="utf-8")

    def fake_download(_package, archive, _progress):
        with ZipFile(archive, "w") as output:
            output.writestr("payload/bin/tool.exe", b"tool")

    original_rename = Path.rename

    def fail_payload_publish(path, destination):
        if path.name == "payload" and destination == target:
            raise OSError("publish failed")
        return original_rename(path, destination)

    monkeypatch.setattr(installer, "_download", fake_download)
    monkeypatch.setattr(Path, "rename", fail_payload_publish)

    with pytest.raises(OSError, match="publish failed"):
        installer._install_package(package, tmp_path, None)

    assert (target / "old.txt").read_text(encoding="utf-8") == "old"
    assert not list(tmp_path.glob(f".{package.name}-previous-*"))


def test_installed_detects_tampered_file(tmp_path):
    """验证已安装文件被改写后不再视为完整安装。"""
    package = _package()
    target = tmp_path / package.name
    tool = target / "bin" / "tool.exe"
    tool.parent.mkdir(parents=True)
    tool.write_bytes(b"tool")
    manifest = installer._manifest(package, target)
    (target / ".sulang-package.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert installer._installed(package, target)

    tool.write_bytes(b"changed")
    assert not installer._installed(package, target)
