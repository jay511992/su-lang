"""测试窗口清理时不弹出保存对话框，也不写入个人工作区。"""

import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """仅在用例结束后跳过退出保存，并确定性地清理构建线程。

    pytest-qt 在用例拆卸钩子里关闭窗口；此处只处理存活实例，不修改生产类，
    也不屏蔽其他错误提示或用例内的保存校验。构建 QThread 若在窗口销毁时仍
    存活会触发 Qt ``Fatal Python error: Aborted``，因此在拆卸前统一等待并
    释放引用，避免线程在测试间累积导致后续用例超时。
    """
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow

    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if isinstance(widget, MainWindow):
                widget._save_on_close = lambda: True
                widget._shutdown_build_worker()
    return (yield)


@pytest.fixture
def msvc_tools(tmp_path):
    """按 IDE 托管配置加载真实的 x64 编译器、调试器和子进程环境。"""
    import os
    from pathlib import Path

    from compiler.environment import detect_msvc_environment, resolve_toolchain_configuration
    from model.build_configuration import BuildConfiguration

    if os.name != "nt":
        pytest.skip("MSVC/CDB 实测需要 Windows")
    config = resolve_toolchain_configuration(BuildConfiguration(), tmp_path)
    if not all(Path(tool).is_file() for tool in (config.compiler, config.debugger)):
        pytest.skip("未安装 IDE MSVC/CDB 工具链")
    status = detect_msvc_environment(tmp_path, config)
    assert not status["error"], status["error"]
    return config, status["environment"]
