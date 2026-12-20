"""暂停期间串行执行表达式命令和帧查询，后台线程不接触 Qt。"""

from dataclasses import dataclass, field
from subprocess import SubprocessError
from threading import Event, Thread

from debug.session import DebugSession


@dataclass
class BreakpointBatch:
    """界面线程解析源码位置，工作线程只执行原生命令并记录逐项结果。"""

    additions: dict[tuple[str, int], tuple[str, int, str]] = field(default_factory=dict)
    removals: dict[tuple[str, int], str] = field(default_factory=dict)
    added: dict[tuple[str, int], str] = field(default_factory=dict)
    removed: set[tuple[str, int]] = field(default_factory=set)
    errors: list[str] = field(default_factory=list)

    def execute(self, session: DebugSession, cancelled: Event) -> None:
        for key, (path, line, _) in self.additions.items():
            if cancelled.is_set():
                return
            try:
                number = session.add_breakpoint(path, line)
                if not number:
                    raise ValueError("调试器未返回断点编号")
                self.added[key] = number
            except (ValueError, OSError, RuntimeError) as error:
                self.errors.append(f"第 {key[1]} 行断点添加失败：{error}")
                if isinstance(error, OSError):
                    return
        for key, number in self.removals.items():
            if cancelled.is_set():
                return
            try:
                if number:
                    session.remove_breakpoint(number)
                self.removed.add(key)
            except (ValueError, OSError, RuntimeError) as error:
                self.errors.append(f"第 {key[1]} 行断点删除失败：{error}")
                if isinstance(error, OSError):
                    # 连接异常或超时后不再逐条等待剩余命令。
                    return


@dataclass
class DebugInspection:
    session: DebugSession
    expression: str | None = None
    new_value: str | None = None
    interrupt: bool = False
    breakpoints: BreakpointBatch | None = None
    result: str | None = None
    command_error: str | None = None
    variables: list[tuple[str, str]] = field(default_factory=list)
    frames: list[dict[str, str]] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    done: Event = field(default_factory=Event)
    cancelled: Event = field(default_factory=Event)

    def start(self) -> None:
        Thread(target=self._read, name="SuLang-DebugInspection", daemon=True).start()

    def _read(self) -> None:
        try:
            if self.cancelled.is_set():
                return
            if self.breakpoints is not None:
                self.breakpoints.execute(self.session, self.cancelled)
                return
            if self.interrupt:
                try:
                    self.session.pause()
                except (ValueError, OSError, RuntimeError, SubprocessError) as error:
                    self.command_error = f"中断失败：{error}"
                return
            if self.expression is not None:
                try:
                    if self.new_value is None:
                        self.result = self.session.evaluate(self.expression)
                        return
                    self.session.set_value(self.expression, self.new_value)
                except (ValueError, OSError, RuntimeError) as error:
                    action = "求值" if self.new_value is None else "修改"
                    self.command_error = f"{action}失败：{error}"
                    return
            if self.cancelled.is_set():
                return
            try:
                self.variables = self.session.list_variables()
            except (ValueError, OSError, RuntimeError) as error:
                self.errors.append(f"读取变量失败：{error}")
            if self.expression is None and not self.cancelled.is_set():
                try:
                    self.frames = self.session.list_frames()
                except (ValueError, OSError, RuntimeError) as error:
                    self.errors.append(f"读取调用栈失败：{error}")
        finally:
            self.done.set()
