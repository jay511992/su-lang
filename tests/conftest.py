"""测试窗口清理时不弹出保存对话框，也不写入个人工作区。"""

import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_teardown(item):
    """仅在用例结束后跳过退出保存，保留用例内保存流程的可测试性。"""
    if not {"qtbot", "qapp"}.intersection(item.fixturenames):
        return (yield)
    # pytest-qt 在用例拆卸钩子里关闭窗口；此处只替换存活实例，
    # 不修改生产类，也不屏蔽其他错误提示或用例内的保存校验。
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow

    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if isinstance(widget, MainWindow):
                widget._save_on_close = lambda: True
    return (yield)
