"""调试与运行相关方法的 Mixin。

将 MainWindow 中与调试会话、断点、进程运行相关的方法提取到独立类中，
通过多继承组合到 MainWindow。所有方法仍通过 self 访问 MainWindow 的属性与其他 Mixin 方法。
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QInputDialog

from debug.breakpoints import BreakpointManager
from debug.session import DebugEvent, DebugState
from debug.source_map import SourceMap
from services.build_service import BuildStatus
from ui.code_page import CodePage

if TYPE_CHECKING:
    from debug.session import DebugSession
    from model.build_configuration import BuildConfiguration
    from services.debug_inspection import BreakpointBatch
    from ui.main_window_protocol import DebugHostProtocol


def _batch_outputs(events: Sequence[DebugEvent]) -> list[DebugEvent]:
    """连续输出只刷新一次面板，遇到状态通知则先显示此前的输出。"""
    result: list[DebugEvent] = []
    messages: list[str] = []

    def flush() -> None:
        if messages:
            result.append(DebugEvent("output", {"text": "\n".join(messages)}))
            messages.clear()

    for event in events:
        if event.kind != "output":
            flush()
            result.append(event)
        elif event.payload.get("text"):
            message = event.payload["text"].rstrip()
            if not message:
                continue
            # 输出面板按块回收，单条超长记录也需要限制布局和历史占用。
            if len(message) > 4096:
                message = message[:4096] + f"…（已省略 {len(message) - 4096} 个字符）"
            messages.append(message if message.startswith("[调试输出] ") else f"[程序输出] {message}")
    flush()
    return result


class DebugMixin:
    """调试、断点、运行相关方法集合。"""

    _pending_debug_configuration: BuildConfiguration | None
    _pending_debug_source_map: SourceMap | None
    _last_run_request: tuple[list[list[str]], Path, dict[str, str]] | None
    debug_session: DebugSession | None

    def _debug_session_active(self: DebugHostProtocol) -> bool:
        return self.debug_service.transition is not None or self.debug_session is not None

    def _execution_active(self: DebugHostProtocol) -> bool:
        """构建、运行和原生调试共享同一项目及工具链。"""
        task = getattr(getattr(self, "build_service", None), "task", None)
        service_active = task is not None and task.status in {
            BuildStatus.RUNNING,
            BuildStatus.CANCELLING,
        }
        return (self.process_runner.active or self._debug_session_active() or
                bool(getattr(self, "_build_task_active", False)) or service_active)

    def _on_breakpoint_requested(self: DebugHostProtocol, file_id: str, line: int) -> None:
        if self.debug_service.inspecting:
            self.statusBar().showMessage("调试器正忙，请稍后再修改断点", 3000)
            return
        try:
            ranges = self.document.get_statement_line_ranges(file_id)
        except (KeyError, ValueError):
            return
        statement_id = next((node_id for node_id, (start, end) in ranges.items() if start <= line <= end), "")
        if not statement_id:
            self.statusBar().showMessage("请在子程序代码行设置断点", 3000)
            return
        line = ranges[statement_id][0]
        manager = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        breakpoint = manager.toggle(file_id, line, statement_id)
        if self._debug_session_active():
            try:
                if breakpoint:
                    self.debug_service.request_breakpoints(add=(file_id, line, statement_id))
                else:
                    self.debug_service.request_breakpoints(remove=[(file_id, line)])
                self._update_debug_actions()
                self.statusBar().showMessage("正在同步断点…", 3000)
            except ValueError as error:
                self.output_message(f"[调试] 断点同步失败：{error}")
            return
        self.breakpoints = manager
        self.document.set_debug_breakpoints(manager.to_list())
        self._refresh_breakpoint_markers()
        self._activate_breakpoint_page(file_id, line)
        self._update_window_title()
        self.statusBar().showMessage(f"断点{'已设置' if breakpoint else '已删除'}：第 {line} 行", 3000)

    def _activate_breakpoint_page(self: DebugHostProtocol, file_id: str, line: int) -> None:
        """刷新断点并保持用户当前的代码编辑模式。"""
        page = next((self.code_tabs.widget(index) for index in range(self.code_tabs.count())
                     if isinstance(self.code_tabs.widget(index), CodePage)
                     and self.code_tabs.widget(index).code_file_id == file_id), None)
        if page is None:
            return
        self.code_tabs.setCurrentWidget(page)
        page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(file_id) if item.enabled])
        self.raise_()
        self.activateWindow()

    def _refresh_breakpoint_markers(self: DebugHostProtocol) -> None:
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if (isinstance(page, CodePage) and page.document is self.document
                    and self.document.program.find_code_file(page.code_file_id) is not None):
                page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        self._refresh_breakpoint_list()

    def _refresh_breakpoint_list(self: DebugHostProtocol) -> None:
        breakpoints = self.breakpoints.all()
        if not breakpoints:
            self.output_panel.breakpoints.set_breakpoints([])
            return
        target_ids = {item.statement_id for item in breakpoints if item.statement_id}
        statements = {
            statement.id: (f"{assembly.name}.{routine.name}", statement)
            for assembly in self.document.program.assemblies
            for routine in assembly.subroutines for statement in routine.statements
            if statement.id in target_ids
        }
        rows = []
        for breakpoint in breakpoints:
            code_file = self.document.program.find_code_file(breakpoint.file_id)
            if code_file is None:
                continue
            routine_name, statement = statements.get(breakpoint.statement_id, ("", None))
            code = self.document.serializer.statement_source(statement) if statement else ""
            if statement is None:
                source_lines = self.document.read_code_file_source(code_file.id).splitlines()
                if 1 <= breakpoint.line <= len(source_lines):
                    code = source_lines[breakpoint.line - 1]
            rows.append({"id": breakpoint.id, "file_id": breakpoint.file_id, "line": breakpoint.line,
                         "enabled": breakpoint.enabled, "file_path": code_file.relative_path,
                         "routine_name": routine_name, "code": " ".join(code.splitlines()).strip()})
        self.output_panel.breakpoints.set_breakpoints(rows)

    def _navigate_to_breakpoint(self: DebugHostProtocol, file_id: str, line: int) -> None:
        breakpoint = self.breakpoints.get(file_id, line)
        if breakpoint is None or self.document.program.find_code_file(file_id) is None:
            return
        self.open_code_file(file_id)
        page = self.current_page()
        if page is None or page.code_file_id != file_id:
            return
        try:
            self.sync_page_to_document(page)
            if not page.set_mode("source"):
                return
            current = next((item for item in self.breakpoints.all() if item.id == breakpoint.id), None)
            if current is None:
                return
            block = page.source_editor.document().findBlockByNumber(current.line - 1)
            if block.isValid():
                cursor = QTextCursor(block)
                page.source_editor.setTextCursor(cursor)
                page.source_editor.centerCursor()
                page.source_editor.setFocus()
        except (KeyError, ValueError) as error:
            page.show_error(str(error))

    def toggle_current_breakpoint(self: DebugHostProtocol) -> None:
        page = self.current_page()
        if page is not None:
            page.request_current_breakpoint()

    def remove_all_breakpoints(self: DebugHostProtocol) -> None:
        if self.debug_service.inspecting:
            self.statusBar().showMessage("调试器正忙，请稍后再修改断点", 3000)
            return
        if not self.has_open_project:
            return
        breakpoints = self.breakpoints.all()
        if not breakpoints:
            return
        if self._debug_session_active():
            try:
                self.debug_service.request_breakpoints(remove=[(item.file_id, item.line) for item in breakpoints])
                self._update_debug_actions()
                self.statusBar().showMessage("正在删除断点…", 3000)
            except ValueError as error:
                self.output_message(f"[调试] 断点删除失败：{error}")
            return
        self.breakpoints.clear()
        self.document.set_debug_breakpoints([])
        self._refresh_breakpoint_markers()
        self._update_window_title()
        self.statusBar().showMessage("已删除所有断点", 3000)

    def run_project(self: DebugHostProtocol):
        if not self.has_open_project or self._execution_active():
            return
        self._clear_pending_debug()
        self.show_output_tab("输出")
        self.output_panel.clear_execution_records()
        try:
            self.sync_all_pages()
            # 调试启动前完整校验易代码，包含函数参数数量和类型，
            # 预检失败时不再把可识别的问题交给 C++ 编译器兜底。
            errors = self._project_validation_errors(reuse_call_checks=True)
            if errors:
                self._report_execution_error("调试前检查失败：", diagnostics=errors)
                return
            if self.current_file is None:
                self.output.appendPlainText("[提示] 项目尚未保存到文件，将使用当前编辑内容构建。")
            configuration = self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                return
            root = self._project_root()
            if self.current_file is not None and not self._save_before_build(
                sync_pages=False,
                validate=False,
            ):
                return
            self.output.appendPlainText("[调试] 正在检查构建输入并编译当前配置…")
            self._pending_debug_configuration = configuration
            self._launch_after_build = True
            self._start_build_worker(
                self.document.program, root, configuration, "debug",
                self._finish_debug_build,
            )
            return
        except (OSError, KeyError, ValueError) as error:
            self._clear_pending_debug()
            self._report_execution_error(f"调试启动失败：{error}")

    def _finish_debug_build(self: DebugHostProtocol, result) -> None:
        if getattr(result, "cancelled", False):
            self._launch_after_build = False
            self._start_debug_after_build = False
            self._clear_pending_debug()
            self.output_message("[调试] 编译已取消。")
            return
        worker = getattr(self, "_build_worker", None)
        if worker is not None and getattr(worker, "stop_requested", False):
            # 发布边界之后不能撤回已成功产物，但用户停止仍必须阻止自动启动。
            self._launch_after_build = False
            self._start_debug_after_build = False
            self._clear_pending_debug()
            self.output_message("[调试] 已停止自动启动。")
            return
        diagnostics = self._build_diagnostic_lines(result)
        generated_project = getattr(result, "generated_project", None)
        if generated_project is not None:
            self._pending_debug_source_map = self.debug_service.build_source_map(generated_project)
            self._diagnostic_source_map = self._pending_debug_source_map
            self.output_panel.errors.refresh_locations()
        if diagnostics:
            self.output.appendPlainText("函数调用检查失败：")
            self.output.appendPlainText("\n".join(diagnostics))
        else:
            self.output.appendPlainText(str(result.output or ""))
        self.output_message("[调试] 后台编译成功，准备启动程序。" if result.success else "[调试] 后台编译失败。")
        if not result.success:
            self._launch_after_build = False
            self._start_debug_after_build = False
            self._clear_pending_debug()
            if diagnostics:
                self.output_panel.errors.appendPlainText(
                    "\n".join(f"[错误] {line}" for line in diagnostics)
                )
            elif result.output:
                self.output_panel.errors.appendPlainText(str(result.output))
            self._report_execution_error("调试前自动编译失败。")
            self._update_debug_actions()
            return
        self._launch_after_build = False
        self._start_debug_after_build = True
        self._update_debug_actions()

    def _clear_pending_debug(self: DebugHostProtocol) -> None:
        self._pending_debug_configuration = None
        self._pending_debug_source_map = None

    def _start_debug_session(self: DebugHostProtocol):
        if self._pending_debug_configuration is None or not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("输出")
        self.output_message(f"[调试] 正在启动：{self.document.program.name}")
        try:
            configuration = self._pending_debug_configuration
            self.output_message(f"[调试] 配置：{configuration.name} · {configuration.platform}")
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                self._clear_pending_debug()
                return
            service = self.debug_service
            root = self._project_root()
            program = self.document.snapshot()
            breakpoints = self.breakpoints.all()
            source_map = self._pending_debug_source_map
            # 后台任务只持有模型快照和普通数据，不能捕获主窗口。
            service.request_start(lambda: service.prepare_target(
                program, root, configuration, breakpoints, {}, source_map=source_map, debug_build=True,
            ))
            self.debug_poll_timer.start()
            self._update_debug_actions()
        except (OSError, KeyError, ValueError) as error:
            self._report_execution_error(f"无法启动调试器：{error}")
        finally:
            self._clear_pending_debug()

    def _poll_debug_transition(self: DebugHostProtocol) -> None:
        task = self.debug_service.take_transition()
        if task is None:
            return
        service = self.debug_service
        self.debug_session = service.session
        self.debug_source_map = service.source_map
        if service.session is None:
            self.debug_poll_timer.stop()
            if self._process_kind == "debug":
                self._process_kind = ""
        if task.cancelled.is_set():
            self.output_message("[调试] 已取消调试操作。")
        elif task.error:
            self._report_execution_error(f"调试器{task.action}失败：{task.error}")
        elif task.action in {"启动", "重启"} and service.target is not None:
            self._process_kind = "debug"
            self.output_panel.set_variable_rows([])
            self.output_panel.call_stack.setRowCount(0)
            loaded = self.debug_service.loaded_breakpoint_count
            failed = len(self.debug_service.breakpoint_errors)
            if loaded:
                self.output_message(f"[调试] 已加载断点：{loaded} 个")
            if failed:
                self.output_message(f"[调试] 断点加载失败：{failed} 个")
                for source_file, source_line, reason in self.debug_service.breakpoint_errors:
                    code_file = self.document.program.find_code_file(source_file)
                    source_name = code_file.relative_path if code_file is not None else Path(source_file).name
                    self.output_message(f"[调试] 断点失败：{source_name}:{source_line}（{reason}）")
            self.output_message(f"[调试] 调试目标已{task.action}：{Path(service.target.executable).name}")
        self._update_debug_actions()
        if self._close_after_debug and task.error and not task.cancelled.is_set():
            self._close_after_debug = False
        elif self._close_after_debug and service.session is None:
            self._close_after_debug = False
            QTimer.singleShot(0, self.close)

    def _request_debug_stop(self: DebugHostProtocol) -> None:
        try:
            self.debug_service.request_stop()
        except ValueError as error:
            self._close_after_debug = False
            self._report_execution_error(f"无法停止调试器：{error}")
            return
        if self.debug_service.transition is not None:
            self.debug_poll_timer.start()
            self.statusBar().showMessage("正在停止调试…", 3000)
        self._update_debug_actions()

    def stop_project(self: DebugHostProtocol):
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._clear_pending_debug()
        self._launch_after_build = False
        self._start_debug_after_build = False
        worker = getattr(self, "_build_worker", None)
        if worker is not None and worker.isRunning():
            # 取消令牌由工作线程消费，界面线程不等待 taskkill 或编译器退出。
            worker.requestInterruption()
            self.statusBar().showMessage("正在停止后台编译…", 3000)
        self._request_debug_stop()
        self.process_runner.stop()

    def _close_debug_session(self: DebugHostProtocol) -> None:
        """Stop polling and release the native debugger process safely."""
        self.debug_poll_timer.stop()
        self.debug_service.stop()
        self.debug_session = None
        self.debug_source_map = self.debug_service.source_map
        if self._process_kind == "debug":
            self._process_kind = ""
        self._update_debug_actions()

    def break_debug(self: DebugHostProtocol) -> None:
        if self.debug_service.session:
            try:
                self.debug_service.request_pause()
            except (ValueError, TimeoutError) as error:
                self.output_message(f"[调试] 中断失败：{error}")
            self._update_debug_actions()

    def continue_debug(self: DebugHostProtocol) -> None:
        """从断点或单步暂停位置继续运行程序。"""
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            return
        try:
            self.debug_service.continue_execution()
            self.output_message("[调试] 继续运行")
        except (ValueError, TimeoutError) as error:
            self.output_message(f"[调试] 继续失败：{error}")
        self._update_debug_actions()

    def debug_step(self: DebugHostProtocol, operation: str) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            return
        handler = {
            "单步跳过": self.debug_service.step_over,
            "单步执行": self.debug_service.step_into,
            "跳出函数": self.debug_service.step_out,
        }.get(operation)
        if handler is None:
            return
        try:
            handler()
        except (ValueError, TimeoutError) as error:
            self.output_message(f"[调试] {operation}失败：{error}")
        self._update_debug_actions()

    def evaluate_debug_expression(self: DebugHostProtocol) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("请先启动调试并暂停程序", 4000)
            return
        session = self.debug_session
        expression, accepted = QInputDialog.getText(self, "求值表达式", "C/C++ 表达式：")
        if not accepted or not expression.strip() or session is not self.debug_service.session:
            return
        try:
            self.debug_service.inspect_expression(expression)
            self._update_debug_actions()
        except (ValueError, TimeoutError) as error:
            self._report_execution_error(f"求值失败：{error}")

    def set_debug_value(self: DebugHostProtocol) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("只有程序暂停时才能修改变量", 4000)
            return
        session = self.debug_session
        expression, accepted = QInputDialog.getText(self, "修改变量值", "变量或表达式：")
        if not accepted or not expression.strip() or session is not self.debug_service.session:
            return
        value, accepted = QInputDialog.getText(self, "修改变量值", "新值：")
        if not accepted or session is not self.debug_service.session:
            return
        try:
            self.debug_service.inspect_expression(expression, value)
            self._update_debug_actions()
        except (ValueError, TimeoutError) as error:
            self._report_execution_error(f"修改失败：{error}")

    def _apply_breakpoint_batch(self: DebugHostProtocol, batch: BreakpointBatch) -> None:
        """在事件轮询切换暂停帧之前，一次提交已确认的断点变更。"""
        manager = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        for file_id, line in batch.removed:
            manager.remove(file_id, line)
        for key in batch.added:
            node = batch.additions[key][2]
            if manager.get(*key) is None and manager.for_statement(key[0], node) is None:
                manager.toggle(*key, node)
        if batch.added or batch.removed:
            self.document.set_debug_breakpoints(manager.to_list())
            self.breakpoints = manager
            self._refresh_breakpoint_markers()
            self._update_window_title()
        for error in batch.errors:
            self.output_message(f"[调试] {error}")
        if batch.errors:
            self.statusBar().showMessage("断点同步未完成，未确认的断点保持原状，请查看输出", 5000)
        else:
            self.statusBar().showMessage("断点已同步", 3000)

    def _poll_debug_events(self: DebugHostProtocol) -> None:
        if self.debug_service.transition is not None:
            self._poll_debug_transition()
            return
        if not self.debug_service.session:
            return
        request = self.debug_service.take_inspection()
        if self.debug_service.inspecting:
            return
        if request is not None and request.breakpoints is not None:
            self._apply_breakpoint_batch(request.breakpoints)
            request = None
        for event in _batch_outputs(self.debug_service.poll_events()):
            self._handle_debug_event(event)
        if request is not None and request.interrupt:
            if request.session is self.debug_service.session and request.command_error:
                self.output_message(f"[调试] {request.command_error}")
            self._update_debug_actions()
            return
        if (request is not None and request.session is self.debug_service.session
                and not self.debug_service.inspecting and request.session.state == DebugState.STOPPED):
            if request.command_error:
                self._report_execution_error(request.command_error)
                self._update_debug_actions()
                return
            if request.expression is not None:
                if request.new_value is None:
                    self.output_panel.set_variable_rows([(request.expression, request.result or "", "当前暂停帧")])
                    self.show_output_tab("变量表")
                    self._update_debug_actions()
                    return
                self.output_message(f"[调试] 已写入 {request.expression} = {request.new_value}")
            rows = []
            for name, value in request.variables:
                symbol = self.debug_service.symbol(name)
                rows.append((symbol.source_name if symbol else name, value, symbol.kind if symbol else "局部变量"))
            self.output_panel.set_variable_rows(rows)
            if request.expression is None:
                self._refresh_call_stack(request.frames)
            for error in request.errors:
                self.output_message(f"[调试] {error}")
        self._update_debug_actions()

    def _handle_debug_event(self: DebugHostProtocol, event: DebugEvent) -> None:
        if event.kind == "console":
            # GDB 的 console 流是调试器启动横幅、命令回显和线程提示，
            # 不属于用户程序输出，避免将协议噪声写入底部输出框。
            return
        elif event.kind == "output":
            if event.payload.get("text"):
                message = event.payload["text"].rstrip()
                if not message:
                    return
                self.show_output_tab("输出")
                if message.startswith(("[调试输出] ", "[程序输出] ")):
                    self.output.appendPlainText(message)
                else:
                    self.output.appendPlainText(f"[程序输出] {message}")
        elif event.kind == "error":
            if event.payload.get("message"):
                self.output_message(f"[调试] 错误：{event.payload['message']}")
        elif event.kind == "stopped":
            reason = event.payload.get("reason", "断点或单步")
            if reason == "signal-received":
                signal = event.payload.get("signal-name", "未知信号")
                self.output_message(f"[调试] 程序收到信号：{signal}")
            else:
                self.output_message("[调试] 已暂停：" + reason)
            self.output_panel.set_variable_rows([])
            self.output_panel.call_stack.setRowCount(0)
            self.debug_service.inspect_stop()
            self._locate_debug_frame(event.payload)
        elif event.kind == "exited":
            code = event.payload.get("exit-code", "")
            suffix = f"（退出码 {code}）" if code else ""
            self.output_message(f"[调试] 进程已退出{suffix}")
            self.output_message("[调试] 调试会话已结束。")
            self._request_debug_stop()

    def _refresh_call_stack(self: DebugHostProtocol, frames: list[dict[str, str]]) -> None:
        """仅在界面线程映射并展示后台返回的调用栈。"""
        rows = []
        for frame in frames:
            level = frame.get("level", "")
            raw_func = frame.get("func", "??")
            func = self.debug_service.display_frame_function(raw_func)
            location = frame.get("fullname", "") or frame.get("file", "")
            line = frame.get("line", "")
            try:
                generated_line = int(line or 0)
            except (TypeError, ValueError):
                generated_line = 0
            mapped = (
                self.debug_service.map_location(location, generated_line, exact=True)
                if location and generated_line
                else None
            )
            if mapped is not None:
                location, display_line = self._debug_display_location(mapped)
                line = str(display_line)
            elif func == "程序入口":
                location = "IDE 生成入口"
                line = ""
            if location and line:
                location = f"{location}:{line}"
            rows.append((f"#{level}", func, location))
        self.output_panel.set_call_stack_rows(rows)

    def _debug_display_location(self: DebugHostProtocol, entry) -> tuple[str, int]:
        """将调试源码位置转换为当前表格显示文件和行号。"""
        code_file = self.document.program.find_code_file(entry.source_file_id)
        source_name = code_file.relative_path if code_file is not None else entry.source_file_id
        if code_file is None or not entry.node_id:
            return source_name, entry.source_line
        owner = next(
            (
                routine
                for assembly in self.document.program.assemblies
                for routine in assembly.subroutines
                if any(statement.id == entry.node_id for statement in routine.statements)
            ),
            None,
        )
        if owner is None:
            return source_name, entry.source_line
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if not isinstance(page, CodePage) or page.code_file_id != code_file.id:
                continue
            block = page.structured.blocks.get(owner.id)
            if block is None:
                break
            ref = block.body.source_line_map.statement_to_editor(entry.node_id)
            if ref is not None:
                return source_name, block.body.display_line_number(ref.physical_row)
            break
        return source_name, entry.source_line

    def _locate_debug_frame(self: DebugHostProtocol, payload: dict[str, str]) -> None:
        file_name = payload.get("fullname", "")
        try:
            line = int(payload.get("line", "0") or 0)
        except (TypeError, ValueError):
            return
        if not file_name or not line:
            return
        # Bring the IDE to the foreground when GDB reports a stop. This is
        # especially important when the inferior owns a console window.
        self.raise_()
        self.activateWindow()
        self.showNormal()
        entry = self.debug_service.map_location(file_name, line)
        if entry is None:
            return
        code_file = self.document.get_code_file(entry.source_file_id)
        if code_file is None:
            return
        page = next((self.code_tabs.widget(index) for index in range(self.code_tabs.count())
                     if isinstance(self.code_tabs.widget(index), CodePage) and self.code_tabs.widget(index).code_file_id == code_file.id), None)
        if page is None:
            page = self._create_code_page(code_file.id)
        self.code_tabs.setCurrentWidget(page)
        if not page.set_mode("table"):
            return
        page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(code_file.id) if item.enabled])
        ranges = self.document.get_statement_line_ranges(code_file.id)
        statement_id = next((node_id for node_id, (start, end) in ranges.items()
                             if start <= entry.source_line <= end), "")
        if statement_id:
            page.structured.focus_statement(statement_id, entry.source_line)
        _source_name, display_line = self._debug_display_location(entry)
        self.output_message(f"[调试] 已定位表格代码第 {display_line} 行")

    def restart_debug(self: DebugHostProtocol) -> None:
        if self._debug_session_active():
            try:
                self.debug_service.request_restart()
                self.debug_poll_timer.start()
                self._update_debug_actions()
            except (ValueError, TimeoutError) as error:
                self.output_message(f"[调试] 重启失败：{error}")
        elif self.process_runner.active and self._process_kind == "run":
            self._restart_requested = True
            self.process_runner.stop()
        elif not self._execution_active():
            self.start_without_debug()

    def _restart_last_run(self: DebugHostProtocol) -> None:
        if not self._restart_requested or self._last_run_request is None:
            return
        self._restart_requested = False
        commands, directory, environment = self._last_run_request
        try:
            self._process_kind = "run"
            self.process_runner.start(commands, directory, environment)
        except ValueError as error:
            self.output_message(f"[错误] 重新启动失败：{error}")
            self._process_kind = ""

    def start_without_debug(self: DebugHostProtocol) -> None:
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("输出")
        self.output_message(f"[运行] 正在启动：{self.document.program.name}")
        try:
            configuration = self._effective_build_configuration()
            target = self.debug_service.prepare_run_target(
                self.document.program, self._project_root(), configuration,
            )
            executable = target.executable
            directory = target.working_directory
            environment = target.environment
            self.output_message(f"[调试] 目标：{executable}")
            self.output_message(f"[调试] 工作目录：{directory}")
            self.output_message(f"[调试] 参数：{' '.join(configuration.arguments) if configuration.arguments else '（无）'}")
            self.output_message(f"[调试] 断点：{sum(1 for item in self.breakpoints.all() if item.enabled)} 个")
            pending = any(getattr(self.code_tabs.widget(index), "has_pending", False) for index in range(self.code_tabs.count()))
            if pending or self.document.dirty:
                self.output_message("[警告] 项目有未保存修改，本次运行已有程序，未自动保存或重新构建。")
            self.output_message(f"[运行] {executable}")
            self._restart_requested = False
            self._last_run_request = ([[executable, *configuration.arguments]], directory, environment)
            self._process_kind = "run"
            commands, directory, environment = self._last_run_request
            self.process_runner.start(commands, directory, environment)
        except (OSError, ValueError) as error:
            self._process_kind = ""
            self._update_debug_actions()
            self._report_execution_error(f"无法启动程序：{error}")

    def show_output_tab(self: DebugHostProtocol, title: str) -> None:
        if title == "断点":
            self._refresh_breakpoint_list()
        self.bottom_dock.show()
        self.output_panel.show_tab(title)

    def _report_execution_error(
        self: DebugHostProtocol,
        message: str,
        *,
        tab: str = "错误列表",
        diagnostics: Sequence[str] | None = None,
    ) -> None:
        # 运行/构建失败切换底部停靠页时，优先记住代码编辑器焦点；否则
        # 错误列表会成为活动控件，用户会误以为代码页已被冻结。
        QApplication.beep()
        restore_focus = self._error_restore_focus()
        self.show_output_tab(tab)
        target = self.output
        text = f"[错误] {message}"
        if diagnostics:
            text += "\n" + "\n".join(diagnostics)
        if target.document().lastBlock().text() != text:
            target.appendPlainText(text)
        # 汇总标题保留在日志和状态栏；错误表只接收调用方提供的具体问题。
        details = message if diagnostics is None else "\n".join(diagnostics)
        error_text = "\n".join(
            line if line.startswith("[错误]") else f"[错误] {line}"
            for line in details.splitlines() if line.strip()
        )
        if error_text and self.output_panel.errors.document().lastBlock().text() != error_text:
            self.output_panel.errors.appendPlainText(error_text)
        if restore_focus is not None:
            def _restore_editor_focus(widget=restore_focus) -> None:
                try:
                    if widget.isVisible() and widget.isEnabled():
                        widget.setFocus()
                except RuntimeError:
                    return

            QTimer.singleShot(0, _restore_editor_focus)
        self.statusBar().showMessage(message.splitlines()[0], 7000)

    def _error_restore_focus(self: DebugHostProtocol) -> Any:
        """返回报错前应恢复的编辑控件，覆盖表格活动单元格。"""
        focused = QApplication.focusWidget()
        try:
            if focused is not None and self.isAncestorOf(focused):
                page = self.current_table_code_page()
                if page is not None and page.isAncestorOf(focused):
                    return focused
        except RuntimeError:
            pass
        page = self.current_table_code_page()
        if page is None:
            return None
        try:
            table = page.active_table()
            editor = getattr(getattr(table, "cell_delegate", None), "active_editor", None)
            if editor is not None:
                return editor
            return page.current_editor()
        except (RuntimeError, AttributeError):
            return None

    def _on_process_command(self: DebugHostProtocol, command: str) -> None:
        target = self.output
        target.appendPlainText(f"[命令] {command}\n")
        self.output_panel.terminal.appendPlainText(f"> {command}")

    def _on_process_output(self: DebugHostProtocol, text: str) -> None:
        self.output.append_stream(text)
        self.output_panel.terminal.append_stream(text)

    def _on_process_finished(self: DebugHostProtocol, successful: bool, cancelled: bool) -> None:
        state = "已取消" if cancelled else "成功" if successful else "失败"
        target = self.output
        target.appendPlainText(f"[完成] {state}")
        self.output_panel.terminal.appendPlainText(f"[完成] {state}")
        self.statusBar().showMessage(f"进程{state}", 5000)
        self._process_kind = ""
        self._update_debug_actions()
        if self._restart_requested:
            QTimer.singleShot(0, self._restart_last_run)

    def output_message(self: DebugHostProtocol, message: str):
        self.output.appendPlainText(message)
        if message.startswith("[错误]"):
            self.output_panel.errors.appendPlainText(message)
