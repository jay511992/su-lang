"""缓存命中必须同时满足输入一致、已发布产物完整。"""

import json

import pytest

from compiler.build_manager import BuildManager


@pytest.mark.parametrize("name", ["demo.exe", "demo.pdb", "demo.lib", "runtime.dll"])
@pytest.mark.parametrize("replacement", [None, b"", b"edit"])
def test_reuse_verifies_published_files(tmp_path, name, replacement):
    output = tmp_path / "demo.exe"
    for item in ("demo.exe", "demo.pdb", "demo.lib", "runtime.dll"):
        (tmp_path / item).write_bytes(b"data")
    runtime = [(tmp_path / "input.dll", "runtime.dll")]
    BuildManager._write_build_state(tmp_path, "same", output, runtime_files=runtime)
    assert BuildManager._can_reuse_build(tmp_path, output, runtime, "same")
    if replacement is None:
        (tmp_path / name).unlink()
    else:
        (tmp_path / name).write_bytes(replacement)
    assert not BuildManager._can_reuse_build(tmp_path, output, runtime, "same")


def test_legacy_state_needs_rebuild(tmp_path):
    output = tmp_path / "demo.exe"
    output.write_bytes(b"data")
    state = {"fingerprint": "same", "dependencies_complete": True, "runtime_files": []}
    BuildManager._build_state_path(tmp_path).write_text(json.dumps(state), encoding="utf-8")
    assert not BuildManager._can_reuse_build(tmp_path, output, [], "same")
