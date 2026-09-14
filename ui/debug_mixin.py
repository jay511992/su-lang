"""调试与运行相关方法的 Mixin。

将 MainWindow 中与调试会话、断点、进程运行相关的方法提取到独立类中，
通过多继承组合到 MainWindow。所有方法仍通过 self 访问 MainWindow 的属性与其他 Mixin 方法。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QInputDialog, QMessageBox, QTableWidgetItem

from debug.breakpoints import BreakpointManager
from debug.session import DebugEvent, DebugState
from services.debug_service import DebugTarget
from ui.code_page import CodePage


class DebugMixin:
    """调试、断点、运行相关方法集合。"""

    def _debug_session_active(self) -> bool:
        return (self.debug_session is not None and
                self.debug_session.state not in {DebugState.IDLE, DebugState.EXITED, DebugState.FAILED})

    def _execution_active(self) -> bool:
        """Build/run and native debugging share the same project and tools."""
        return (self.process_runner.active or self._debug_session_active() or
                bool(getattr(self, "_build_task_active", False)))

    def _update_debug_actions(self) -> None:
        if not hasattr(self, "run_action"):
            return
        debug_active = self._debug_session_active()
        active = self._execution_active()
        project_open = self.has_open_project
        self.stop_action.setEnabled(active)
        self.restart_debug_action.setEnabled(project_open and (not active or self._process_kind == "run" or self._debug_session_active()) and (bool(self.build_configuration.executable) or self.document.program.metadata.get("target_kind", "executable") == "executable"))
        for action in (self.run_action, self.start_without_debug_action, self.build_action, self.rebuild_action,
                       self.clean_action, self.generate_cpp_action, self.check_action, self.environment_action,
                       self.export_cpp_action, self.save_action, self.save_all_action,
                       self.save_as_action, self.save_source_action, self.new_file_action, self.new_page_action,
                       self.add_reference_action, self.undo_action, self.redo_action):
            action.setEnabled(project_open and not active)
        for action in (self.new_action, self.open_action):
            action.setEnabled(not active)
        stopped = debug_active and self.debug_session.state == DebugState.STOPPED
        self.break_debug_action.setEnabled(debug_active and not stopped)
        for action in (self.step_over_action, self.step_into_action, self.step_out_action):
            action.setEnabled(stopped)
            if not debug_active:
                action.setToolTip(f"{action.text()}：需要配置调试适配器（GDB/LLDB）")
        current_page = self.current_page()
        for action in (self.close_page_action, self.next_page_action, self.previous_page_action,
                       self.cut_action, self.copy_action, self.paste_action):
            action.setEnabled(project_open and current_page is not None)
        breakpoint_editable = (not self.process_runner.active and
                               current_page is not None and current_page.current_editor() is not None and
                               (not debug_active or stopped))
        self.breakpoint_action.setEnabled(breakpoint_editable)
        if not self.breakpoint_action.isEnabled():
            self.breakpoint_action.setToolTip("F9：请打开代码页，并在程序停止或暂停时设置断点")
        else:
            self.breakpoint_action.setToolTip("F9 · 在当前代码行设置或删除断点（表格 / 源码）")
        self.remove_breakpoints_action.setEnabled(project_open and not self.process_runner.active and (not debug_active or stopped))
        if hasattr(self, "configuration_combo"):
            self.configuration_combo.setEnabled(project_open and not active)
            self.platform_combo.setEnabled(project_open and not active)
        if hasattr(self, "debug_status"):
            self.debug_status.setText("未打开项目" if not project_open else "调试已暂停" if stopped else "调试运行中" if debug_active
                                      else "程序运行中（未调试）" if active and self._process_kind == "run"
                                      else "构建执行中" if active else "调试就绪")

    def _on_breakpoint_requested(self, file_id: str, line: int) -> None:
        try:
            ranges = self.document.get_statement_line_ranges(file_id)
        except (KeyError, ValueError):
            return
        statement_id = next((node_id for node_id, (start, end) in ranges.items() if start <= line <= end), "")
        if not statement_id:
            self.statusBar().showMessage("请在子程序代码行设置断点", 3000)
            return
        line = ranges[statement_id][0]
        self.breakpoints = BreakpointManager.from_list(self.document.get_debug_breakpoints())
        breakpoint = self.breakpoints.toggle(file_id, line, statement_id)
        self.document.set_debug_breakpoints(self.breakpoints.to_list())
        self._sync_runtime_breakpoint(file_id, line, breakpoint is not None)
        self._refresh_breakpoint_markers()
        self._activate_breakpoint_page(file_id, line)
        self._update_window_title()
        self.statusBar().showMessage(f"断点{'已设置' if breakpoint else '已删除'}：第 {line} 行", 3000)

    def _activate_breakpoint_page(self, file_id: str, line: int) -> None:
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

    def _sync_runtime_breakpoint(self, file_id: str, line: int, added: bool) -> None:
        """当调试会话处于停止状态时，将断点变更同步到 GDB。"""
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            return
        key = (file_id, line)
        if added:
            try:
                number = self.debug_service.add_breakpoint(file_id, line)
                if number:
                    self._gdb_breakpoint_numbers[key] = number
            except (ValueError, TimeoutError) as error:
                self.output_message(f"[调试] 断点同步失败：{error}")
        else:
            number = self._gdb_breakpoint_numbers.pop(key, "")
            if number:
                try:
                    self.debug_service.remove_breakpoint(file_id, line)
                except (ValueError, TimeoutError) as error:
                    self.output_message(f"[调试] 断点删除失败：{error}")

    def _refresh_breakpoint_markers(self) -> None:
        for index in range(self.code_tabs.count()):
            page = self.code_tabs.widget(index)
            if (isinstance(page, CodePage) and page.document is self.document
                    and self.document.program.find_code_file(page.code_file_id) is not None):
                page.set_breakpoint_lines([item.line for item in self.breakpoints.for_file(page.code_file_id) if item.enabled])
        self._refresh_breakpoint_list()

    def _refresh_breakpoint_list(self) -> None:
        statements = {
            statement.id: (f"{assembly.name}.{routine.name}", statement)
            for assembly in self.document.program.assemblies
            for routine in assembly.subroutines for statement in routine.statements
        }
        rows = []
        for breakpoint in self.breakpoints.all():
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

    def _navigate_to_breakpoint(self, file_id: str, line: int) -> None:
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

    def toggle_current_breakpoint(self) -> None:
        page = self.current_page()
        if page is not None:
            page.request_current_breakpoint()

    def remove_all_breakpoints(self) -> None:
        if not self.has_open_project:
            return
        self.breakpoints.clear()
        self.document.set_debug_breakpoints([])
        self._refresh_breakpoint_markers()
        self._update_window_title()
        self.statusBar().showMessage("已删除所有断点", 3000)

    def run_project(self):
        if not self.has_open_project or self._execution_active():
            return
        self._clear_pending_debug()
        self.show_output_tab("输出")
        if getattr(self, "_preserve_debug_output", False):
            self._preserve_debug_output = False
        else:
            self.output.clear()
        try:
            self.sync_all_pages()
            errors = [issue.message for issue in self.document.validate() if issue.level == "error"]
            if errors:
                self._report_execution_error("调试前检查失败：\n" + "\n".join(errors), tab="输出")
                return
            if self.current_file is not None and self.document.dirty:
                self._save_to(self.current_file)
                if self.document.dirty:
                    self._report_execution_error("项目保存失败，已取消调试构建。", tab="输出")
                    return
            elif self.current_file is None:
                self.output.appendPlainText("[提示] 项目尚未保存到文件，将使用当前编辑内容构建。")
            configuration = self._effective_build_configuration()
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                return
            root = self._project_root()
            if self.current_file is not None and not self._save_before_build():
                return
            self.output.appendPlainText("[调试] 正在清理旧缓存并重新编译当前配置…")
            self._launch_after_build = True
            self._start_build_worker(
                self.document.program, root, configuration, "build",
                self._finish_debug_build,
            )
            return
        except (OSError, KeyError, ValueError) as error:
            self._clear_pending_debug()
            self._report_execution_error(f"调试启动失败：{error}", tab="输出")

    def _finish_debug_build(self, result) -> None:
        self.output.appendPlainText(str(result.output or ""))
        self.output_message("[调试] 后台编译成功，准备启动程序。" if result.success else "[调试] 后台编译失败。")
        if not result.success:
            self._launch_after_build = False
            self._start_debug_after_build = False
            self._report_execution_error("调试前自动编译失败。", tab="输出")
            self._update_debug_actions()
            return
        configuration = self._pending_debug_configuration or self._effective_build_configuration()
        generated_project, _generated = self.build_service.generate(self.document.program, self._project_root(), configuration)
        source_positions = {}
        for code_file in self.document.program.code_files:
            for statement_id, (line, _end) in self.document.get_statement_line_ranges(code_file.id).items():
                source_positions[statement_id] = (code_file.id, line)
        self._pending_debug_source_map = self.debug_service.build_source_map(
            generated_project,
            source_positions,
        )
        self._pending_debug_configuration = configuration
        self._launch_after_build = False
        self._start_debug_after_build = True
        self._preserve_debug_output = True
        self._update_debug_actions()

    def _clear_pending_debug(self) -> None:
        self._pending_debug_configuration = None
        self._pending_debug_source_map = None

    def _start_debug_session(self):
        if not self.has_open_project or self._execution_active():
            return
        self.show_output_tab("输出")
        self.output_message(f"[调试] 正在启动：{self.document.program.name}")
        try:
            configuration = self._pending_debug_configuration or self._effective_build_configuration()
            self.output_message(f"[调试] 配置：{configuration.name} · {configuration.platform}")
            if not self._ensure_managed_tool_directory(configuration, require_debugger=True):
                self._clear_pending_debug()
                return
            self._terminate_debug_residue("")
            source_positions = {}
            for code_file in self.document.program.code_files:
                for statement_id, (line, _end) in self.document.get_statement_line_ranges(code_file.id).items():
                    source_positions[statement_id] = (code_file.id, line)
            target = self.debug_service.prepare_target(
                self.document.program, self._project_root(), configuration, self.breakpoints.all(), source_positions,
                generated_project=None,
            )
            if self._pending_debug_source_map is not None:
                target = DebugTarget(
                    target.executable,
                    target.debugger,
                    target.arguments,
                    target.working_directory,
                    target.environment,
                    self._pending_debug_source_map,
                    target.breakpoints,
                )
            self.debug_session = self.debug_service.start(target)
            self.debug_source_map = self.debug_service.source_map
            loaded = self.debug_service.loaded_breakpoint_count
            failed = len(self.debug_service.breakpoint_errors)
            if loaded:
                self.output_message(f"[调试] 已加载断点：{loaded} 个")
            if failed:
                self.output_message(f"[调试] 断点加载失败：{failed} 个")
                for source_file, source_line, reason in self.debug_service.breakpoint_errors:
                    self.output_message(f"[调试] 断点失败：{Path(source_file).name}:{source_line}（{reason}）")
            self.debug_poll_timer.start()
            self._process_kind = "debug"
            self.output_message(f"[调试] 调试目标已启动：{Path(target.executable).name}")
            self._update_debug_actions()
            self._clear_pending_debug()
        except (OSError, KeyError, ValueError, TimeoutError) as error:
            self._close_debug_session()
            self._clear_pending_debug()
            self._report_execution_error(f"无法启动调试器：{error}")

    def _terminate_debug_residue(self, executable: str) -> None:
        """End any previous debugger/target process before a new session."""
        current = self.debug_session
        self.debug_session = None
        if current is not None:
            try:
                current.close()
            except (OSError, ValueError, TimeoutError) as error:
                self.output_message(f"[错误] 清理调试会话失败：{error}")
        # A previous run launched by ProcessRunner owns a process tree.
        if self.process_runner.active:
            try:
                self.process_runner.stop()
            except (OSError, ValueError) as error:
                self.output_message(f"[错误] 清理运行进程失败：{error}")
        # The current session is always tracked above; stale external target
        # processes are intentionally not killed by name to avoid touching an
        # unrelated user process.

    def stop_project(self):
        self._restart_requested = False
        self._launch_debug_after_config = False
        self._clear_pending_debug()
        worker = getattr(self, "_build_worker", None)
        if worker is not None and worker.isRunning():
            # The worker owns only the build task; request a cooperative stop
            # and keep the UI responsive while the compiler process exits.
            self._launch_after_build = False
            worker.requestInterruption()
            self.statusBar().showMessage("正在停止后台编译…", 3000)
        self._close_debug_session()
        self.process_runner.stop()

    def _close_debug_session(self) -> None:
        """Stop polling and release the native debugger process safely."""
        self.debug_poll_timer.stop()
        self.debug_service.stop()
        self.debug_session = None
        self.debug_source_map = self.debug_service.source_map
        self._gdb_breakpoint_numbers = self.debug_service.breakpoint_numbers
        if self._process_kind == "debug":
            self._process_kind = ""
        self._update_debug_actions()

    def break_debug(self) -> None:
        if self.debug_service.session:
            self.debug_service.pause()
            self._update_debug_actions()

    def debug_step(self, operation: str) -> None:
        if not self.debug_service.session:
            return
        {"单步跳过": self.debug_service.step_over, "单步执行": self.debug_service.step_into,
         "跳出函数": self.debug_service.step_out}.get(operation, lambda: None)()

    def evaluate_debug_expression(self) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("请先启动调试并暂停程序", 4000)
            return
        expression, accepted = QInputDialog.getText(self, "求值表达式", "C/C++ 表达式：")
        if not accepted or not expression.strip():
            return
        try:
            value = self.debug_service.evaluate(expression.strip())
            self.output_panel.set_variable_rows([(expression.strip(), value, "当前暂停帧")])
            self.show_output_tab("变量表")
        except (ValueError, TimeoutError) as error:
            QMessageBox.warning(self, "求值失败", str(error))

    def set_debug_value(self) -> None:
        if not self.debug_session or self.debug_session.state != DebugState.STOPPED:
            self.statusBar().showMessage("只有程序暂停时才能修改变量", 4000)
            return
        expression, accepted = QInputDialog.getText(self, "修改变量值", "变量或表达式：")
        if not accepted or not expression.strip():
            return
        value, accepted = QInputDialog.getText(self, "修改变量值", "新值：")
        if not accepted:
            return
        try:
            self.debug_service.set_value(expression.strip(), value)
            self.output_message(f"[调试] 已写入 {expression.strip()} = {value}")
        except (ValueError, TimeoutError) as error:
            QMessageBox.warning(self, "修改失败", str(error))

    def _poll_debug_events(self) -> None:
        if not self.debug_service.session:
            return
        for event in self.debug_service.poll_events():
            self._handle_debug_event(event)
        self._update_debug_actions()

    def _handle_debug_event(self, event: DebugEvent) -> None:
        if event.kind == "console":
            if event.payload.get("text"):
                self.output_message("[调试] " + event.payload["text"])
        elif event.kind == "output":
            if event.payload.get("text"):
                self.output.appendPlainText(f"[程序输出] {event.payload['text'].rstrip()}")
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
            try:
                rows = [(name, value, "局部变量") for name, value in self.debug_service.list_variables()] if self.debug_service.session else []
                self.output_panel.set_variable_rows(rows)
            except (ValueError, TimeoutError):
                self.output_panel.set_variable_rows([])
            self._refresh_call_stack()
            self._locate_debug_frame(event.payload)
        elif event.kind == "exited":
            code = event.payload.get("exit-code", "")
            suffix = f"（退出码 {code}）" if code else ""
            self.output_message(f"[调试] 进程已退出{suffix}")
            self.output_message("[调试] 调试会话已结束。")
            self._close_debug_session()

    def _refresh_call_stack(self) -> None:
        """获取并展示当前线程的调用栈。"""
        if not self.debug_session:
            self.output_panel.call_stack.setRowCount(0)
            return
        try:
            frames = self.debug_service.list_frames()
        except (ValueError, TimeoutError):
            self.output_panel.call_stack.setRowCount(0)
            return
        rows = []
        for frame in frames:
            level = frame.get("level", "")
            func = frame.get("func", "??")
            location = frame.get("file", "")
            line = frame.get("line", "")
            if location and line:
                location = f"{location}:{line}"
            rows.append((f"#{level}", func, location))
        self.output_panel.call_stack.setRowCount(len(rows))
        for row, values in enumerate(rows):
            for column, value in enumerate(values):
                self.output_panel.call_stack.setItem(row, column, QTableWidgetItem(value))

    def _locate_debug_frame(self, payload: dict[str, str]) -> None:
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
        self.output_message(f"[调试] 已定位表格代码第 {entry.source_line} 行")

    def restart_debug(self) -> None:
        if self._debug_session_active():
            try:
                self.debug_service.restart()
                self.output_message("[调试] 已重新启动程序")
            except (ValueError, TimeoutError) as error:
                self.output_message(f"[调试] 重启失败：{error}")
        elif self.process_runner.active and self._process_kind == "run":
            self._restart_requested = True
            self.process_runner.stop()
        elif not self._execution_active():
            self.start_without_debug()

    def _restart_last_run(self) -> None:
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

    def start_without_debug(self) -> None:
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
            if any(self.code_tabs.widget(index).has_pending for index in range(self.code_tabs.count())) or self.document.dirty:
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

    def show_output_tab(self, title: str) -> None:
        if title == "断点":
            self._refresh_breakpoint_list()
        self.bottom_dock.show()
        self.output_panel.show_tab(title)

    def _report_execution_error(self, message: str, *, tab: str = "输出") -> None:
        self.show_output_tab(tab)
        target = self.output
        text = f"[错误] {message}"
        target.appendPlainText(text)
        self.output_panel.errors.appendPlainText(text)
        self.statusBar().showMessage(message.splitlines()[0], 7000)

    def _on_process_command(self, command: str) -> None:
        target = self.output
        target.appendPlainText(f"[命令] {command}\n")

    def _on_process_output(self, text: str) -> None:
        target = self.output
        cursor = target.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        target.setTextCursor(cursor)
        target.ensureCursorVisible()

    def _on_process_finished(self, successful: bool, cancelled: bool) -> None:
        state = "已取消" if cancelled else "成功" if successful else "失败"
        target = self.output
        target.appendPlainText(f"[完成] {state}")
        self.statusBar().showMessage(f"进程{state}", 5000)
        self._process_kind = ""
        self._update_debug_actions()
        if self._restart_requested:
            QTimer.singleShot(0, self._restart_last_run)

    def output_message(self, message: str):
        self.output.appendPlainText(message)
        if message.startswith("[错误]"):
            self.output_panel.errors.appendPlainText(message)
