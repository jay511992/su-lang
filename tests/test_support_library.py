from pathlib import Path

import pytest

from modules.loader import ModuleLoader
from modules.manifest import ModuleManifest


def _manifest(root: Path, **overrides) -> ModuleManifest:
    values = {
        "id": "sample",
        "name": "示例库",
        "systems": ("native",),
        "root": root,
    }
    values.update(overrides)
    return ModuleManifest(**values)


def test_manifest_diagnostics_report_missing_declared_paths(tmp_path):
    manifest = _manifest(
        tmp_path,
        headers=("include/missing.h",),
        include_dirs=("include",),
        runtime_files=("runtime/missing.dll",),
        files=("include/missing.h",),
    )

    diagnostics = manifest.diagnostics()

    assert any("头文件不存在" in item for item in diagnostics)
    assert any("包含目录不存在" in item for item in diagnostics)
    assert any("运行时文件不存在" in item for item in diagnostics)


def test_manifest_diagnostics_require_headers_and_runtime_in_files(tmp_path):
    header = tmp_path / "include" / "sample.h"
    runtime = tmp_path / "runtime" / "sample.dll"
    header.parent.mkdir(parents=True)
    runtime.parent.mkdir(parents=True)
    header.write_text("#pragma once", encoding="utf-8")
    runtime.write_bytes(b"runtime")
    manifest = _manifest(
        tmp_path,
        headers=("include/sample.h",),
        runtime_files=("runtime/sample.dll",),
        files=("docs/readme.txt",),
    )

    diagnostics = manifest.diagnostics()

    assert "files 未包含已声明文件：include/sample.h" in diagnostics
    assert "files 未包含已声明文件：runtime/sample.dll" in diagnostics


def test_manifest_diagnostics_require_declared_files_when_files_is_empty(tmp_path):
    header = tmp_path / "include" / "sample.h"
    header.parent.mkdir(parents=True)
    header.write_text("#pragma once", encoding="utf-8")
    manifest = _manifest(tmp_path, headers=("include/sample.h",))

    diagnostics = manifest.diagnostics()

    assert "files 未包含已声明文件：include/sample.h" in diagnostics


def test_manifest_diagnostics_validate_library_file_paths(tmp_path):
    manifest = _manifest(
        tmp_path,
        libraries=("lib/sample.lib", "system_library"),
        files=("include/sample.h",),
    )

    diagnostics = manifest.diagnostics()

    assert any("链接库文件不存在" in item for item in diagnostics)
    assert "files 未包含已声明文件：lib/sample.lib" in diagnostics
    assert not any("system_library" in item for item in diagnostics)


def test_manifest_rejects_library_path_outside_support_library(tmp_path):
    manifest = _manifest(tmp_path, libraries=("../outside.lib",))

    try:
        manifest.validate()
    except ValueError as error:
        assert "目录内相对路径" in str(error)
    else:
        raise AssertionError("链接库路径越界时必须拒绝清单")


def test_manifest_load_rejects_scalar_array_fields(tmp_path):
    manifest_path = tmp_path / "sample.sulib"
    manifest_path.write_text(
        '{"id":"sample","name":"示例库","systems":"native"}',
        encoding="utf-8",
    )

    with pytest.raises(TypeError, match="systems.*字符串数组"):
        ModuleManifest.load(manifest_path)


def test_manifest_rejects_self_dependency_and_invalid_dependency_id(tmp_path):
    with pytest.raises(ValueError, match="不能依赖自身"):
        _manifest(tmp_path, dependencies=("sample",)).validate()
    with pytest.raises(ValueError, match="依赖 ID 无效"):
        _manifest(tmp_path, dependencies=("不合法",)).validate()


def test_manifest_diagnostics_report_repeated_declarations(tmp_path):
    manifest = _manifest(
        tmp_path,
        libraries=("sample", "sample"),
        compile_definitions=("SAMPLE=1", "SAMPLE=1"),
    )

    diagnostics = manifest.diagnostics()

    assert "libraries 存在重复声明：sample" in diagnostics
    assert "compile_definitions 存在重复声明：SAMPLE=1" in diagnostics


def test_manifest_source_files_are_validated_and_converted_to_reference(tmp_path):
    source = tmp_path / "src" / "sample.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("int sample() { return 1; }", encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        kind="static",
        sources=("src/sample.cpp",),
        files=("src/sample.cpp",),
    )

    reference = manifest.to_reference()

    assert manifest.diagnostics() == []
    assert reference.sources == [str(source)]
    assert reference.module_id == "sample"
    assert reference.module_version == "1.0.0"


def test_manifest_preserves_module_library_kind(tmp_path):
    manifest = _manifest(tmp_path, kind="module")

    reference = manifest.to_reference()

    assert reference.kind == "module_library"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"compile_definitions": ("VALUE=1;message(FATAL_ERROR injected)",)}, "编译宏值"),
        ({"libraries": ("sample) message(FATAL_ERROR injected)",)}, "链接库名"),
    ],
)
def test_manifest_rejects_unsafe_build_fields(tmp_path, overrides, message):
    with pytest.raises(ValueError, match=message):
        _manifest(tmp_path, **overrides).validate()


def test_manifest_converts_display_name_to_valid_reference_identifier(tmp_path):
    manifest = _manifest(tmp_path, name="SuLang 测试支持库")

    reference = manifest.to_reference()

    assert reference.name == "SuLang_测试支持库"


def test_manifest_maps_ide_platform_names_to_declared_systems(tmp_path):
    manifest = _manifest(
        tmp_path,
        systems=("windows-x64", "linux-arm64"),
    )

    assert manifest.supports_platform("x64", "Windows") is True
    assert manifest.supports_platform("Win32", "Windows") is False
    assert manifest.supports_platform("ARM64", "Linux") is True


def test_manifest_caches_unchanged_header_symbols(tmp_path, monkeypatch):
    header = tmp_path / "sample.h"
    header.write_text("int sample_value();", encoding="utf-8")
    manifest = _manifest(
        tmp_path,
        headers=("sample.h",),
        files=("sample.h",),
    )
    from modules.header_parser import HeaderParser

    original = HeaderParser.parse_file
    calls = 0

    def counted_parse(parser, path):
        nonlocal calls
        calls += 1
        return original(parser, path)

    monkeypatch.setattr(HeaderParser, "parse_file", counted_parse)

    assert manifest.parse_symbols().functions
    assert manifest.parse_symbols().functions
    assert calls == 1


def test_loader_reports_missing_support_library_dependencies(tmp_path):
    library = tmp_path / "sample"
    library.mkdir()
    (library / "sample.sulib").write_text(
        '{"id":"sample","name":"示例库","systems":["native"],'
        '"dependencies":["missing"]}',
        encoding="utf-8",
    )

    registry = ModuleLoader().discover([tmp_path])

    assert registry.get("sample") is not None
    assert any("找不到支持库依赖：missing" in item for item in registry.diagnostics)


def test_loader_reports_support_library_dependency_cycles(tmp_path):
    for module_id, dependency in (("first", "second"), ("second", "first")):
        library = tmp_path / module_id
        library.mkdir()
        (library / f"{module_id}.sulib").write_text(
            '{"id":"' + module_id + '","name":"示例库","systems":["native"],'
            '"dependencies":["' + dependency + '"]}',
            encoding="utf-8",
        )

    registry = ModuleLoader().discover([tmp_path])

    assert any("支持库依赖循环" in item for item in registry.diagnostics)


def test_default_directories_follow_project_user_bundled_priority(tmp_path):
    project = tmp_path / "project"
    application = tmp_path / "application"

    directories = ModuleLoader.default_directories(project, application)

    assert directories.index((project / "modules").resolve()) == 0
    assert directories.index((Path.home() / ".sulang" / "modules").resolve()) == 1
    assert directories.index((application / "lib").resolve()) == 2


def test_loader_keeps_first_duplicate_id_and_reports_both_sources(tmp_path):
    roots = [tmp_path / name for name in ("project", "user", "bundled")]
    for root, name in zip(roots, ("项目版本", "用户版本", "内置版本"), strict=True):
        library = root / "sample"
        library.mkdir(parents=True)
        (library / "sample.sulib").write_text(
            '{"id":"sample","name":"' + name + '","systems":["native"]}',
            encoding="utf-8",
        )

    registry = ModuleLoader().discover(roots)

    assert registry.get("sample").name == "项目版本"
    duplicate_messages = [
        message for message in registry.diagnostics if "支持库 ID 重复：sample" in message
    ]
    assert len(duplicate_messages) == 2
    assert str((roots[0] / "sample").resolve()) in duplicate_messages[0]
    assert str((roots[1] / "sample").resolve()) in duplicate_messages[0]
