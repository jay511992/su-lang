import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from model.build_configuration import BuildConfiguration
from ui.build_environment_dialog import BuildConfigurationDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_build_dialog_keeps_legacy_hidden_fields_and_updates_visible_settings(qapp, tmp_path):
    """精简界面不能丢失旧项目字段，只更新用户实际可见的配置。"""
    original = BuildConfiguration(
        auto_toolchain=False,
        hash_build_symbols=False,
        cmake_path="legacy-cmake",
        cmake_generator="Ninja",
        build_dir="legacy-build",
        output_dir="legacy-generated",
        debug_dir="legacy-debug",
    )
    dialog = BuildConfigurationDialog(original, project_root=tmp_path)
    dialog.name_edit.setCurrentText("Release")
    dialog.platform_edit.setCurrentText("Win32")

    result = dialog.values(validate=False)

    assert result.name == "Release"
    assert result.platform == "Win32"
    assert result.hash_build_symbols is False
    assert result.cmake_path == "legacy-cmake"
    assert result.cmake_generator == "Ninja"
    assert result.build_dir == "legacy-build"
    assert result.output_dir == "legacy-generated"
    assert result.debug_dir == "legacy-debug"
    assert not hasattr(dialog, "generator_edit")
    assert not hasattr(dialog, "hash_build_symbols_check")
    dialog.close()
