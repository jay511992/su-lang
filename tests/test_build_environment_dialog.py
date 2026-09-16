import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from model.build_configuration import BuildConfiguration
from ui.build_environment_dialog import BuildConfigurationDialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("enabled", [True, False])
def test_build_dialog_roundtrips_hash_symbol_option(qapp, tmp_path, enabled):
    """项目环境对话框应显示并保存构建符号哈希开关。"""
    dialog = BuildConfigurationDialog(
        BuildConfiguration(auto_toolchain=False, hash_build_symbols=enabled),
        project_root=tmp_path,
    )

    assert dialog.hash_build_symbols_check.isChecked() is enabled
    dialog.hash_build_symbols_check.setChecked(not enabled)

    assert dialog.values(validate=False).hash_build_symbols is (not enabled)
    dialog.close()
