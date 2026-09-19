"""项目生命周期、无窗口界面和发布产物端到端验证。"""

import os
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

from model.project_templates import create_project
from services.project_service import ProjectService
from state.structure_editor import SubroutineEditor

ROOT = Path(__file__).resolve().parents[1]


def test_project_service_save_and_reopen_roundtrip(tmp_path):
    """验证模板项目经服务保存、源码落盘和重开后保持功能数据。"""
    service = ProjectService()
    document = service.create(create_project("console", "发布验证"))
    routine = next(document.program.all_subroutines())
    body = '打印输出（"ROUNDTRIP_OK"）\n返回（）'
    SubroutineEditor(document, routine.id).replace_body(body)
    path = service.save(document, tmp_path / "发布验证.suproj")

    reopened = service.open(path)

    assert reopened.program.name == "发布验证"
    assert SubroutineEditor(reopened, routine.id).read_body() == (
        '打印输出 ("ROUNDTRIP_OK")\n返回 ()'
    )
    assert reopened.source_path_for_code_file(reopened.program.code_files[0].id).is_file()
    assert not [issue for issue in reopened.validate() if issue.level == "error"]


@pytest.mark.ui
def test_main_window_starts_headless_with_connected_actions(qtbot):
    """验证主窗口可在无显示器环境完整创建，关键动作已连接并配置。"""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from ui.main_window import MainWindow

    window = MainWindow()
    qtbot.addWidget(window)

    assert window.new_action.shortcut().toString()
    assert window.run_action.shortcut().toString() == "F5"
    assert window.run_action.toolTip().startswith("F5")
    assert window.project_panel is not None
    assert window.output_panel.output.toPlainText()


@pytest.mark.integration
@pytest.mark.slow
def test_built_wheel_contains_runtime_resources(tmp_path):
    """验证真实 wheel 构建包含启动代码、UI 和运行时共享资源。"""
    wheel_dir = tmp_path / "wheel"
    completed = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "--wheel-dir", str(wheel_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    wheel = next(wheel_dir.glob("sulang_ide-*.whl"))
    with ZipFile(wheel) as archive:
        names = set(archive.namelist())

    assert "app.py" in names
    assert "ui/theme.qss" in names
    assert any(name.endswith("/share/sulang-ide/RELEASE_ENVIRONMENT.json") for name in names)
    assert any(name.endswith("/share/sulang-ide/templates/console.json") for name in names)
    assert any(name.endswith("/share/sulang-ide/lib/testlib/testlib.sulib") for name in names)
    assert any(name.endswith("/share/sulang-ide/lib/core_support/core_support.sulib") for name in names)
    assert any(name.endswith("/share/sulang-ide/lib/core_support/include/text.h") for name in names)


@pytest.mark.integration
@pytest.mark.slow
def test_portable_package_runs_from_isolated_directory(tmp_path):
    """验证便携脚本真实复制完整资源，且独立目录可导入启动模块。"""
    output = tmp_path / "portable"
    command = [
        "powershell",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(ROOT / "tools" / "package_windows.ps1"),
        "-Output",
        str(output),
    ]
    completed = subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert (output / ".sulang-portable-package").is_file()
    for relative in (
        "app.py",
        "ui/theme.qss",
        "templates/console.json",
        "lib/testlib/testlib.sulib",
        "docs/RELEASE_ENVIRONMENT.json",
        "tools/cmake/bin/cmake.exe",
        "tools/ninja/ninja.exe",
        "tools/mingw64/bin/g++.exe",
        "tools/mingw64/bin/gdb.exe",
        "tools/msvc/compiler/bin/HostX64/x64/cl.exe",
        "tools/msvc/compiler/atlmfc/include/afxwin.h",
        "tools/msvc/compiler/atlmfc/lib/spectre/x64/uafxcw.lib",
        "tools/msvc/compiler/atlmfc/lib/spectre/x64/uafxcwd.lib",
        "tools/msvc/compiler/lib/x64/libcmt.lib",
        "tools/msvc/compiler/lib/x64/libcmtd.lib",
        "tools/msvc/windows_sdk/lib/ucrt/x64/ucrt.lib",
        "tools/msvc/windows_sdk/lib/um/x64/kernel32.lib",
        "tools/msvc/windows_sdk/bin/x64/rc.exe",
        "tools/msvc/debuggers/x64/cdb.exe",
        "tools/msvc/debuggers/x64/dbgeng.dll",
        "tools/msvc/debuggers/x64/breakin.exe",
        "tools/msvc/manifest.json",
    ):
        assert (output / relative).is_file()
    probe = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from pathlib import Path; import app; "
                "print(Path(app.__file__).resolve()); "
                "assert Path(app.__file__).resolve().parent == Path.cwd().resolve()"
            ),
        ],
        cwd=output,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    assert probe.returncode == 0, probe.stdout + probe.stderr
