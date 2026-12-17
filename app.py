from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ui.main_window import CodeEditor, CodePage, MainWindow
    from ui.startup_page import StartupWindow


def __getattr__(name: str):
    """旧导入入口保持兼容；启动页不提前导入整个工作区。"""
    if name == "StartupWindow":
        from ui.startup_page import StartupWindow
        return StartupWindow
    if name in {"CodeEditor", "CodePage", "MainWindow"}:
        from ui import main_window
        return getattr(main_window, name)
    raise AttributeError(name)


def _parse_startup_args(argv: list[str]) -> argparse.Namespace:
    """解析 IDE 启动参数。

    位置参数用于文件关联场景（双击 .suproj/.su），--open 是显式等价写法。
    未识别参数交给 Qt 处理，避免第三方启动器附加参数导致 IDE 直接退出。
    """
    parser = argparse.ArgumentParser(
        prog="sulang-ide",
        description="启动 SuLang IDE，并可直接打开项目或源文件。",
        add_help=True,
    )
    parser.add_argument("target", nargs="?", help="要打开的项目文件、源文件或项目目录")
    parser.add_argument("--open", dest="open_path", metavar="PATH", help="打开指定项目文件、源文件或项目目录")
    command = parser.add_mutually_exclusive_group()
    command.add_argument("--build", action="store_true", help="打开项目后执行编译")
    command.add_argument("--debug", action="store_true", help="打开项目后编译并启动调试")
    command.add_argument("--run", action="store_true", help="打开项目后编译并运行（不进入调试器）")
    args, _unknown = parser.parse_known_args(argv[1:])
    if args.target and args.open_path:
        parser.error("位置参数和 --open 不能同时使用")
    args.path = args.open_path or args.target
    if (args.build or args.debug or args.run) and not args.path:
        parser.error("--build、--debug、--run 必须与项目路径一起使用")
    return args


def _resolve_open_path(value: str | None) -> Path | None:
    """将启动参数解析为可交给 MainWindow.open_project_path 的文件路径。"""
    if not value:
        return None
    path = Path(value).expanduser()
    if path.is_dir():
        # 目录启动时优先使用目录中明确的项目清单；只有一个时自动打开。
        projects = sorted(path.glob("*.suproj"), key=lambda item: item.name.casefold())
        if len(projects) == 1:
            return projects[0]
    return path


def main():
    from logging_config import configure_logging
    configure_logging()

    # 抑制 PySide6/Qt 内部警告，避免控制台输出大量无关信息。
    import warnings
    warnings.filterwarnings("ignore", message=".*Can't find type resolver.*")

    from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    from PySide6.QtWidgets import QApplication

    def _quiet_qt_messages(message_type, context, message):
        # 抑制 Qt 的非关键控制台输出，避免启动时刷屏。
        # 保留 critical 消息以便排查真正的错误。
        if message_type == QtMsgType.QtCriticalMsg:
            import sys
            print(message, file=sys.stderr)
            return
        # 抑制 debug/info/warning 输出。
        return

    qInstallMessageHandler(_quiet_qt_messages)

    app = QApplication(sys.argv)
    app.setOrganizationName("SuLang")
    app.setApplicationName("SuLang IDE")
    app.setStyle("Fusion")
    arguments = _parse_startup_args(sys.argv)
    target = _resolve_open_path(arguments.path)
    if target is None:
        from ui.startup_page import StartupWindow
        window = StartupWindow()
    else:
        from ui.main_window import MainWindow
        # 有启动目标时直接进入工作区，适配资源管理器/文件关联双击打开。
        window = MainWindow(project_root=target.parent)
        from PySide6.QtCore import QTimer
        def open_target_and_run() -> None:
            if not window.open_project_path(str(target)):
                return
            action = (
                window.build_cpp_project if arguments.build else
                window.run_project if arguments.debug else
                window.start_without_debug if arguments.run else
                None
            )
            if action is not None:
                QTimer.singleShot(0, action)
        QTimer.singleShot(0, open_target_and_run)
    window.show()
    return app.exec()

__all__ = ["CodeEditor", "CodePage", "MainWindow", "StartupWindow", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
