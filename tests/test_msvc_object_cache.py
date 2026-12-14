"""验证 MSVC 基础库与逐文件对象缓存的命中、失效和落盘行为。"""

from __future__ import annotations

import sys
from pathlib import Path

from compiler.msvc_cache import DuiBaseObjectCache, MsvcObjectBuildCache


def test_msvc_object_cache_reuses_unchanged_source_and_invalidates_on_edit(tmp_path: Path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "unit.cpp"
    source.write_text("int value() { return 1; }\n", encoding="utf-8")
    object_file = workspace / "unit.obj"
    object_file.write_bytes(b"object-v1")
    cache_dir = tmp_path / "cache"
    command = [sys.executable, "/c", "unit.cpp", "/Founit.obj"]
    cache = MsvcObjectBuildCache(
        cache_dir,
        workspace,
        {source: source},
        compiler=sys.executable,
        environment={},
        include_dirs=[],
        header_files=[],
    )

    first = cache.plan([command], [source], rebuild=False)
    assert first == [command]
    cache.record_success(command)
    assert cache.recorded == 1

    object_file.unlink()
    second = cache.plan([command], [source], rebuild=False)
    assert second == []
    assert object_file.read_bytes() == b"object-v1"
    assert cache.reused == 1

    source.write_text("int value() { return 2; }\n", encoding="utf-8")
    third = cache.plan([command], [source], rebuild=False)
    assert third == [command]

    forced = cache.plan([command], [source], rebuild=True)
    assert forced == [command]


def test_dui_base_object_cache_skips_batch_after_successful_stamp(tmp_path: Path):
    cache_dir = tmp_path / "dui"
    cache_dir.mkdir()
    objects = [cache_dir / f"unit{index}.obj" for index in range(3)]
    for path in objects:
        path.write_bytes(b"object")

    cache = DuiBaseObjectCache(cache_dir, "base-key", objects)
    assert cache.plan() is False
    cache.record_success([sys.executable, "/c", f"/Fo{cache_dir}\\"])
    assert (cache_dir / "stamp.json").is_file()

    reused = DuiBaseObjectCache(cache_dir, "base-key", objects)
    assert reused.plan() is True
    assert reused.reused == len(objects)

    invalidated = DuiBaseObjectCache(cache_dir, "changed-key", objects)
    assert invalidated.plan() is False

    forced = DuiBaseObjectCache(cache_dir, "base-key", objects)
    assert forced.plan(rebuild=True) is False
