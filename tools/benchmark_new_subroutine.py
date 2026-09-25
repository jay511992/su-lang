"""通过完整主窗口的右键动作测量新建子程序到名称框首帧的延时。"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def sample(routines: int, rows: int, application, settle_ms: int = 0) -> dict:
    """使用合成文档，不读写用户项目；阶段耗时包含下游调用，不可直接相加。"""
    from PySide6.QtCore import QEvent, QEventLoop, QObject, QPoint, QTimer

    from compiler.cpp_generator import CppGenerator
    from model.ast import Statement, Subroutine
    from state.document import ProjectDocument
    from ui.code_page import CodePage
    from ui.main_window import MainWindow
    from ui.structured_editor import StructuredCodeEditor
    from ui.table_view import CellLineEdit

    phases = defaultdict(lambda: {"calls": 0, "ms": 0.0})
    measuring = False

    def timed(cls, name):
        original = getattr(cls, name)

        def call(*args, **kwargs):
            if not measuring:
                return original(*args, **kwargs)
            start = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                entry = phases[f"{cls.__name__}.{name}"]
                entry["calls"] += 1
                entry["ms"] += (time.perf_counter() - start) * 1000

        return patch.object(cls, name, call)

    class FirstPaint(QObject):
        """记录真正送到新名称输入框的绘制事件，不用回调返回代替首帧。"""

        elapsed = None

        def eventFilter(self, watched, event):
            if (
                measuring and self.elapsed is None
                and isinstance(watched, CellLineEdit) and watched not in existing_editors
                and event.type() == QEvent.Type.Paint
            ):
                self.elapsed = (time.perf_counter() - started) * 1000
            return False

    methods = {
        StructuredCodeEditor: ("submit", "_ensure_routine_block", "_place_cached_blocks",
                               "refresh_line_numbers", "focus_subroutine", "refresh"),
        CodePage: ("_on_structure_changed", "_load_source", "_refresh_completion_words"),
        MainWindow: ("_on_document_changed", "refresh_project_tree", "refresh_open_pages",
                     "on_page_modified", "_update_tab_titles"),
        CppGenerator: ("generate_code_file", "generate_declaration_file"),
    }
    with ExitStack() as stack:
        for cls, names in methods.items():
            for name in names:
                stack.enter_context(timed(cls, name))
        window = MainWindow()
        window.autosave_timer.stop()
        document = ProjectDocument.create_default()
        assembly = document.program.assemblies[0]
        assembly.subroutines = [
            Subroutine(name=f"函数{index}", statements=[
                Statement(text="输出调试文本 (1)") for _ in range(rows)
            ]) for index in range(routines)
        ]
        window.document = document
        window.open_code_file(document.program.code_files[0].id, show_all=True)
        window.show()
        application.processEvents()
        page = window.current_page()
        table = page.structured.blocks[assembly.subroutines[0].id].tables["declaration"]
        menu_start = time.perf_counter()
        menu = table.build_context_menu(QPoint(5, 5))
        menu_ms = (time.perf_counter() - menu_start) * 1000
        existing_editors = set(window.findChildren(CellLineEdit))
        watcher = FirstPaint()
        application.installEventFilter(watcher)
        try:
            started = time.perf_counter()
            measuring = True
            menu.actions()[0].trigger()
            callback_ms = (time.perf_counter() - started) * 1000
            while watcher.elapsed is None and time.perf_counter() - started < 10:
                application.processEvents()
            if watcher.elapsed is None:
                raise RuntimeError("新名称输入框未收到绘制事件")
            # 首帧后继续用事件循环心跳记录阻塞，避免把延时转移到后续输入。
            gaps = []
            if settle_ms:
                loop = QEventLoop()
                heartbeat = QTimer()
                previous = time.perf_counter()

                def beat():
                    nonlocal previous
                    now = time.perf_counter()
                    gaps.append((now - previous) * 1000)
                    previous = now

                heartbeat.timeout.connect(beat)
                heartbeat.start(10)
                QTimer.singleShot(settle_ms, loop.quit)
                loop.exec()
                beat()
                heartbeat.stop()
            return {
                "menu_ms": round(menu_ms, 3),
                "callback_ms": round(callback_ms, 3),
                "first_paint_ms": round(watcher.elapsed, 3),
                "post_paint_max_event_gap_ms": round(max(gaps), 3) if gaps else None,
                "cpp_calls": sum(phases[f"CppGenerator.{name}"]["calls"] for name in methods[CppGenerator]),
                "phases": {name: {"calls": value["calls"], "ms": round(value["ms"], 3)}
                           for name, value in phases.items()},
            }
        finally:
            measuring = False
            application.removeEventFilter(watcher)
            page.shutdown()
            window.hide()
            window.deleteLater()
            application.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routines", type=int, default=20)
    parser.add_argument("--rows", type=int, default=30)
    parser.add_argument("--samples", type=int, default=3)
    parser.add_argument("--settle-ms", type=int, default=0, help="首帧后继续采样的毫秒数，检查后台任务是否阻塞后续输入")
    parser.add_argument("--baseline", action="store_true", help="仅在内存中恢复高亮误通知和当前页重复刷新，测量修复前基线")
    args = parser.parse_args()
    if min(args.routines, args.rows, args.samples) < 1:
        parser.error("参数必须是正整数")
    if args.settle_ms < 0:
        parser.error("后续采样时间不能为负数")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance() or QApplication([])
    with ExitStack() as stack:
        if args.baseline:
            from ui.code_editor import CodeEditor
            from ui.main_window import MainWindow

            def legacy_document_changed(window, **_kwargs):
                if not window._syncing_page:
                    window.refresh_project_tree()
                    window.refresh_open_pages()

            stack.enter_context(patch.object(
                CodeEditor, "set_project_symbols",
                lambda editor, symbols: editor.highlighter.set_project_symbols(symbols),
            ))
            stack.enter_context(patch.object(MainWindow, "_on_document_changed", legacy_document_changed))
        values = [sample(args.routines, args.rows, application, args.settle_ms) for _ in range(args.samples)]
    print(json.dumps({
        "routines": args.routines, "rows_per_routine": args.rows,
        "platform": application.platformName(), "samples": values,
        "baseline": args.baseline,
        "median_first_paint_ms": statistics.median(value["first_paint_ms"] for value in values),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
