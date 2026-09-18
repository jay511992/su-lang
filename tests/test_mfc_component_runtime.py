from pathlib import Path

import pytest

from modules.manifest import ModuleManifest
from modules.mfc_component_runtime import MfcComponentRuntimeLoader


def _manifest(root: Path, **values) -> ModuleManifest:
    data = {
        "id": "widgets",
        "name": "组件库",
        "kind": "component",
        "capabilities": ("mfc_components",),
        "headers": ("include/widget.h",),
        "systems": ("windows-x64",),
        "root": root,
    }
    data.update(values)
    return ModuleManifest(**data)


def test_source_component_runtime_is_built_directly_in_host(tmp_path):
    manifest = _manifest(tmp_path, component_mode="source", sources=("src/widget.cpp",))

    preparation = MfcComponentRuntimeLoader().prepare(manifest)

    assert preparation.mode == "source"
    assert preparation.path is None
    assert preparation.diagnostics == ()


def test_static_component_runtime_is_linked_directly_in_host(tmp_path):
    manifest = _manifest(
        tmp_path,
        component_mode="static",
        libraries=("lib/widget.lib",),
    )

    preparation = MfcComponentRuntimeLoader().prepare(manifest)

    assert preparation.mode == "static"
    assert preparation.path is None


def test_dynamic_component_runtime_points_to_declared_dll(tmp_path):
    runtime = tmp_path / "bin" / "widget.dll"
    runtime.parent.mkdir()
    runtime.write_bytes(b"placeholder")
    manifest = _manifest(
        tmp_path,
        component_mode="dynamic",
        component_runtime="bin/widget.dll",
        files=("include/widget.h", "bin/widget.dll"),
    )

    preparation = MfcComponentRuntimeLoader().prepare(manifest)

    assert preparation.mode == "dynamic"
    assert preparation.path == runtime.resolve()
    assert preparation.diagnostics == ()


def test_manifest_reference_keeps_component_build_mode(tmp_path):
    manifest = _manifest(tmp_path, component_mode="source", sources=("src/widget.cpp",))

    reference = manifest.to_reference()

    assert reference.module_component_mode == "source"
    assert reference.sources == [str((tmp_path / "src/widget.cpp").resolve())]


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        ("source", "必须声明 sources"),
        ("static", "必须声明 libraries"),
        ("dynamic", "必须声明 component_runtime"),
    ],
)
def test_explicit_component_mode_requires_its_build_payload(tmp_path, mode, message):
    manifest = _manifest(tmp_path, component_mode=mode)

    with pytest.raises(ValueError, match=message):
        manifest.validate()


def test_dynamic_runtime_is_published_with_project_reference(tmp_path):
    runtime = tmp_path / "bin" / "widget.dll"
    runtime.parent.mkdir()
    runtime.write_bytes(b"placeholder")
    manifest = _manifest(
        tmp_path,
        component_mode="dynamic",
        component_runtime="bin/widget.dll",
    )

    reference = manifest.to_reference()

    assert reference.runtime_files == [str(runtime.resolve())]
