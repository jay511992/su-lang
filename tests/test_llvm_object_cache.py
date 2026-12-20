"""LLVM 已拆分编译命令的缓存失效与依赖完整性回归。"""


from compiler.object_cache import ObjectBuildCache


def test_llvm_cache_reuses_object_and_invalidates_header(tmp_path):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    source = workspace / "main.cpp"
    header = workspace / "value.h"
    source.write_text('#include "value.h"\n', encoding="utf-8")
    header.write_text("#define VALUE 1\n", encoding="utf-8")
    compiler = tmp_path / "clang.exe"
    compiler.write_bytes(b"compiler")
    commands = [[str(compiler), "-c", "main.cpp", "-o", "llvm_obj_0.o"],
                [str(compiler), "llvm_obj_0.o", "-o", "app.exe"]]
    root = tmp_path / "objects"
    cache = ObjectBuildCache(root, workspace, {})
    planned = cache.plan_commands(commands, {}, rebuild=False)
    assert cache.compiled == 1 and not cache.dependencies_complete
    (workspace / "llvm_obj_0.o").write_bytes(b"object")
    (workspace / "llvm_obj_0.d").write_text(
        "__sulang_object__: main.cpp value.h\n", encoding="utf-8")
    cache.record_success(planned[0])
    assert cache.dependencies_complete
    cached = ObjectBuildCache(root, workspace, {})
    assert cached.plan_commands(commands, {}, rebuild=False) == [commands[-1]]
    assert cached.reused == 1 and cached.dependencies_complete
    header.write_text("#define VALUE 123\n", encoding="utf-8")
    changed = ObjectBuildCache(root, workspace, {})
    assert len(changed.plan_commands(commands, {}, rebuild=False)) == 2
    assert changed.compiled == 1 and not changed.dependencies_complete
    forced = ObjectBuildCache(root, workspace, {})
    assert len(forced.plan_commands(commands, {}, rebuild=True)) == 2


def test_link_and_resource_commands_are_not_cached(tmp_path):
    cache = ObjectBuildCache(tmp_path / "objects", tmp_path, {})
    commands = [["windres", "-i", "resources.rc", "-o", "resources.o"],
                ["llvm-ar", "rcs", "library.a", "resources.o"]]
    assert cache.plan_commands(commands, {}, rebuild=False) == commands
    assert cache.dependencies_complete
