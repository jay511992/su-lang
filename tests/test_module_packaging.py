from pathlib import Path

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.header_parser import HeaderParser
from modules.manifest import ModuleManifest
from ui.panels import SupportLibraryPage


def _module_package(tmp_path: Path) -> tuple[ModuleManifest, Path]:
    project = create_project("module", "模块检查")
    generated_project = CppGenerator().generate(project, tmp_path, tmp_path / "gen")
    generated = generated_project.write_to(tmp_path, include_cmake=False)
    output = tmp_path / "build" / "lib" / "su_module.dll"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"dll")
    output.with_suffix(".lib").write_bytes(b"lib")
    manifest_path = BuildManager()._publish_module_package(
        project,
        tmp_path,
        output,
        generated,
        BuildConfiguration(name="Release", platform="x64"),
        "cl.exe",
    )
    return ModuleManifest.load(manifest_path), manifest_path


def test_module_package_contains_headers_import_library_and_manifest(tmp_path: Path) -> None:
    manifest, manifest_path = _module_package(tmp_path)

    assert manifest_path.name == f"{manifest.id}.sulib"
    assert manifest.kind == "module"
    assert manifest.diagnostics() == []
    assert "include/eide_generated_types.hpp" in manifest.headers
    assert "su_module.lib" in manifest.libraries
    assert "su_module.dll" in manifest.runtime_files
    assert (manifest.root / "include" / "eide_generated_types.hpp").is_file()


def test_module_header_exports_display_name_and_namespace(tmp_path: Path) -> None:
    manifest, _ = _module_package(tmp_path)
    symbols = manifest.parse_symbols()

    assert not symbols.diagnostics
    exported = {item.display_name: item.name for item in symbols.functions}
    assert "_启动子程序" in exported
    assert "::" in exported["_启动子程序"]

    parsed = HeaderParser().parse_text(
        "namespace demo {\nextern \"C\" int Call();\n}\n"
    )
    assert parsed.functions[0].name == "demo::Call"


def test_support_library_page_exposes_module_edit_actions(qtbot, tmp_path: Path) -> None:
    manifest, _ = _module_package(tmp_path)
    page = SupportLibraryPage()
    qtbot.addWidget(page)

    page.show_manifest(manifest)

    assert page._current_module_id == manifest.id
    assert page.edit_button.isEnabled()
    assert page.open_button.isEnabled()
