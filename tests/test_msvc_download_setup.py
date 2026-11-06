"""独立下载工具链的只读检查，不需要真实微软二进制文件。"""

import json
from pathlib import Path

import pytest

from compiler.msvc_bundle import _REQUIRED_PATHS
from tools.check_msvc_environment import check_environment


def _create_bundle(root: Path) -> None:
    """只提供目录检查需要的占位文件，不允许运行假工具链。"""
    for relative in _REQUIRED_PATHS.values():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not-executable")
    (root / "compiler" / "include").mkdir(parents=True)
    (root / "manifest.json").write_text(
        json.dumps({"schema_version": "1", "msvc_version": "test", "windows_sdk_version": "test"}),
        encoding="utf-8",
    )


def test_complete_download_layout_accepts_both_platforms(tmp_path: Path):
    root = tmp_path / "msvc"
    _create_bundle(root)
    ready, messages = check_environment(root)
    assert ready
    assert "Win32：目录与环境解析通过" in messages
    assert "x64：目录与环境解析通过" in messages
    assert any("不执行 EXE" in message for message in messages)


def test_missing_download_explains_directory_nesting(tmp_path: Path):
    ready, messages = check_environment(tmp_path / "missing")
    assert not ready
    assert any("tools/msvc/msvc" in message for message in messages)
    assert any("compiler_x86" in message and "debugger" in message for message in messages)


@pytest.mark.parametrize("relative", ["debuggers/x86/cdb.exe", "compiler/atlmfc/include/afxwin.h", "manifest.json"])
def test_incomplete_download_is_rejected(tmp_path: Path, relative: str):
    root = tmp_path / "msvc"
    _create_bundle(root)
    (root / relative).unlink()
    ready, messages = check_environment(root)
    assert not ready
    assert any("检查失败" in message for message in messages)


def test_invalid_manifest_is_rejected(tmp_path: Path):
    root = tmp_path / "msvc"
    _create_bundle(root)
    (root / "manifest.json").write_text("{broken", encoding="utf-8")
    ready, messages = check_environment(root)
    assert not ready
    assert any("manifest" in message for message in messages)


def test_environment_layout_checks_standard_include_directory(tmp_path: Path):
    root = tmp_path / "msvc"
    _create_bundle(root)
    (root / "compiler" / "include").rmdir()
    ready, messages = check_environment(root)
    assert not ready
    assert any("Win32：IDE 内置 MSVC/MFC 缺少" in message for message in messages)
