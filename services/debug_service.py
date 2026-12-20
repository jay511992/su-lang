from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from compiler.cpp_generator import GeneratedSymbol
from compiler.environment import (
    detect_msvc_environment,
    process_environment,
    resolve_executable,
    resolve_toolchain_configuration,
    tool_environment,
)
from debug.cdb_session import CdbDebuggerSession
from debug.session import DebugEvent, DebugSession, DebugState, MiDebuggerSession
from debug.source_map import SourceMap
from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.build_service import BuildService
from services.debug_inspection import BreakpointBatch, DebugInspection
from services.debug_transition import DebugTransition


@dataclass(frozen=True, slots=True)
class DebugTarget:
    """描述一次原生调试启动所需的完整目标。"""

    executable: str
    debugger: str
    arguments: list[str]
    working_directory: Path
    environment: dict[str, str]
    source_map: SourceMap
    breakpoints: list[tuple[str, int]]
    backend: str = "mi"
    breakpoint_errors: tuple[tuple[str, int, str], ...] = ()
    symbols: dict[str, GeneratedSymbol] = field(default_factory=dict)
    breakpoint_sources: dict[tuple[str, int], tuple[str, int]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class DebugLocation:
    """描述生成代码位置映射回源代码后的结果。"""

    source_file_id: str
    source_line: int
    generated_file: str
    generated_line: int
    node_id: str = ""


@dataclass(frozen=True, slots=True)
class RunTarget:
    """描述一次普通进程启动所需的纯服务层目标。"""

    executable: str
    arguments: list[str]
    working_directory: Path
    environment: dict[str, str]


class DebugService:
    """编排调试目标、调试会话、源码映射和运行进程委托。"""

    def __init__(
        self,
        build_service: BuildService,
        session_factory: Callable[[str], DebugSession] | None = None,
        process_runner: Any | None = None,
    ) -> None:
        """初始化调试服务。

        参数：
            build_service: 用于生成代码和解析启动程序的构建服务。
            session_factory: 接收调试器路径并创建调试会话的可选工厂。
            process_runner: 提供 start/stop 方法的可选普通进程委托。
        返回：
            无。
        """
        self.build_service = build_service
        self.session_factory = session_factory
        self.process_runner = process_runner
        self.session: DebugSession | None = None
        self._inspection: DebugInspection | None = None
        self.transition: DebugTransition | None = None
        self.source_map = SourceMap()
        self.breakpoint_numbers: dict[tuple[str, int], str] = {}
        self.target: DebugTarget | None = None
        self._project_root: Path | None = None
        self._output_root: Path | None = None
        self._breakpoint_resolution_errors: list[tuple[str, int, str]] = []
        self.symbols: dict[str, GeneratedSymbol] = {}

    def prepare_target(
        self,
        program: Program,
        project_root: str | Path,
        configuration: BuildConfiguration,
        breakpoints: Iterable[Any],
        source_positions: dict[str, tuple[str, int]],
        generated_project: Any | None = None,
        source_map: SourceMap | None = None,
        *,
        debug_build: bool = False,
    ) -> DebugTarget:
        """准备调试目标并完成环境、路径、源码映射和断点转换。

        参数：
            program: 待调试的项目 AST。
            project_root: 项目根目录。
            configuration: 当前有效构建配置。
            breakpoints: 源码断点集合，元素需提供 file_id、line 和 enabled。
            source_positions: 节点 ID 到源文件及行号的映射。
            generated_project: 可复用的已生成 C++ 工程；省略时通过构建服务生成。
        返回：
            可直接用于 start 的调试目标。
        """
        root = Path(project_root).resolve()
        # 调试服务也必须解析自动工具链；调用方可能直接传入项目保存的空
        # compiler 配置，不能因此把 x64 MSVC 目标误判为 MinGW/GDB。
        configuration = resolve_toolchain_configuration(configuration, root)
        uses_msvc = (
            getattr(program, "metadata", {}).get("ui_framework") == "dui"
            or Path(configuration.compiler).name.casefold() == "cl.exe"
            or (os.name == "nt" and configuration.auto_toolchain and configuration.platform in {"Win32", "x64"})
        )
        if uses_msvc:
            msvc = detect_msvc_environment(root, configuration)
            if msvc["error"]:
                raise ValueError(msvc["error"])
            environment = msvc["environment"]
            debugger = msvc["debugger"]
        else:
            environment = tool_environment(root, process_environment(configuration.environment))
            debugger = resolve_executable(configuration.debugger, root, environment)
        executable = self.build_service.launch_executable(program, root, configuration, debug_build=debug_build)
        if not debugger:
            label = "CDB" if uses_msvc else "GDB/LLDB"
            raise ValueError(f"未检测到 {label}，未启动进程；请打开“项目环境 → 环境变量”检查 IDE 工具目录。")
        if not executable:
            raise ValueError("当前活动配置尚未生成可执行程序，请先构建；IDE 会自动选择构建目标。")
        directory = self._prepare_working_directory(configuration, root, "调试")
        if source_map is None:
            if generated_project is None:
                generated_project, _generated = self.build_service.generate(program, root, configuration,
                                                                            debug_output=debug_build)
            source_map = SourceMap.from_generated(generated_project.files, source_positions)
        symbols = self._project_symbols(generated_project) if generated_project is not None else dict(self.symbols)
        output_root, _build_root = configuration.resolve_directories(root, debug_build=debug_build)
        pairs: list[tuple[str, int]] = []
        sources: dict[tuple[str, int], tuple[str, int]] = {}
        breakpoint_errors: list[tuple[str, int, str]] = []
        generated_root = output_root
        for item in breakpoints:
            if not getattr(item, "enabled", True):
                continue
            file_id = str(getattr(item, "file_id", ""))
            source_line = int(getattr(item, "line", 0))
            statement_id = str(getattr(item, "statement_id", ""))
            matches = source_map.generated_for_breakpoint(
                file_id,
                source_line,
                statement_id,
            )
            if matches:
                match = matches[0]
                # GDB 的 DWARF 文件表记录的是生成目录内的相对路径。直接传入该
                # 身份可区分不同目录下的同名文件，也不会把中文项目根路径带入 MI。
                generated_file = Path(match.generated_file)
                debugger_file = generated_root / generated_file if uses_msvc else generated_file
                pair = (debugger_file.as_posix(), match.generated_line)
                pairs.append(pair)
                sources[pair] = (file_id, source_line)
            else:
                breakpoint_errors.append((file_id, source_line, "未找到对应的可执行代码"))
        target = DebugTarget(
            executable=executable,
            debugger=debugger,
            arguments=list(configuration.arguments),
            working_directory=directory,
            environment=environment,
            source_map=source_map,
            breakpoints=pairs,
            backend="cdb" if uses_msvc else "mi",
            breakpoint_errors=tuple(breakpoint_errors),
            symbols=symbols,
            breakpoint_sources=sources,
        )
        self.source_map = source_map
        self.target = target
        self._project_root = root
        self._output_root = output_root
        self._breakpoint_resolution_errors = breakpoint_errors
        self.symbols = symbols
        return target

    def build_source_map(
        self,
        generated_project: Any,
        source_positions: dict[str, tuple[str, int]] | None = None,
    ) -> SourceMap:
        """根据生成工程和源位置构造调试源码映射。

        参数：
            generated_project: 构建服务生成的 C++ 工程。
            source_positions: AST 节点到源文件及行号的映射。
        返回：
            生成代码与源代码之间的源码映射。
        """
        self.source_map = SourceMap.from_generated(generated_project.files, source_positions)
        self.symbols = self._project_symbols(generated_project)
        return self.source_map

    @staticmethod
    def _project_symbols(generated_project: Any) -> dict[str, GeneratedSymbol]:
        """读取生成工程携带的调试显示符号，忽略不完整的第三方结果。"""
        raw = getattr(generated_project, "symbols", {})
        if not isinstance(raw, dict):
            return {}
        return {
            str(name): item
            for name, item in raw.items()
            if isinstance(item, GeneratedSymbol)
        }

    def symbol(self, generated_name: str) -> GeneratedSymbol | None:
        """返回单个调试器符号对应的易声明信息。"""
        return self.symbols.get(generated_name)

    def display_symbol(self, value: str) -> str:
        """把变量名或调用栈函数中的生成标识符替换为易声明名称。"""
        if not value or not self.symbols:
            return value
        return re.sub(
            r"[A-Za-z_][A-Za-z0-9_]*",
            lambda match: (
                self.symbols[match.group()].source_name
                if match.group() in self.symbols
                else match.group()
            ),
            value,
        )

    def display_frame_function(self, value: str) -> str:
        """将调用栈函数转换为易子程序名称，并标识 IDE 生成入口。"""
        stripped = value.strip()
        if re.fullmatch(r"(?:main|wmain|WinMain|wWinMain)(?:\(.*\))?", stripped):
            return "程序入口"
        qualified = re.fullmatch(
            r"(?P<owner>[A-Za-z_][A-Za-z0-9_]*)::(?P<routine>[A-Za-z_][A-Za-z0-9_]*)(?P<suffix>\(.*\))?",
            stripped,
        )
        if qualified:
            owner = self.symbols.get(qualified.group("owner"))
            routine = self.symbols.get(qualified.group("routine"))
            if (
                owner is not None
                and owner.kind in {"程序集", "类模块"}
                and routine is not None
                and routine.kind == "子程序"
            ):
                return f"{owner.source_name}.{routine.source_name}{qualified.group('suffix') or ''}"
        return self.display_symbol(value)

    @property
    def loaded_breakpoint_count(self) -> int:
        """返回当前会话已成功加载的调试器断点数量。"""
        session = self.session
        return len(getattr(session, "_breakpoint_numbers", {})) if session is not None else 0

    @property
    def breakpoint_errors(self) -> list[tuple[str, int, str]]:
        """返回当前会话加载断点时产生的错误列表。"""
        session = self.session
        session_errors = list(getattr(session, "_breakpoint_errors", ())) if session is not None else []
        return [*self._breakpoint_resolution_errors, *session_errors]

    def prepare_run_target(
        self,
        program: Program,
        project_root: str | Path,
        configuration: BuildConfiguration,
    ) -> RunTarget:
        """准备普通运行目标，不创建或启动 Qt 进程对象。

        参数：
            program: 待运行的项目 AST。
            project_root: 项目根目录。
            configuration: 当前有效构建配置。
        返回：
            可交给进程委托启动的运行目标。
        """
        root = Path(project_root).resolve()
        configuration = resolve_toolchain_configuration(configuration, root)
        environment = tool_environment(root, process_environment(configuration.environment))
        executable = self.build_service.launch_executable(program, root, configuration)
        if not executable:
            raise ValueError("当前活动配置尚未生成可执行程序，请先构建；IDE 会自动选择构建目标")
        directory = self._prepare_working_directory(configuration, root, "")
        return RunTarget(executable, list(configuration.arguments), directory, environment)


    def _begin_transition(self, task: DebugTransition, operation: Callable[[], None]) -> None:
        if self.transition is not None:
            raise ValueError("调试器正在切换状态")
        self.transition = task
        try:
            task.start(operation)
        except RuntimeError as error:
            self.transition = None
            raise ValueError(f"无法创建调试线程：{error}") from error

    def request_start(self, prepare: Callable[[], DebugTarget]) -> None:
        if self.session is not None:
            raise ValueError("调试会话已经启动")
        task = DebugTransition("启动")

        def launch() -> None:
            if task.cancelled.is_set():
                return
            target = prepare()
            if not task.cancelled.is_set():
                self.start(target)

        self._begin_transition(task, launch)

    def request_restart(self) -> None:
        session = self._require_session()
        task = DebugTransition("重启")

        def restart() -> None:
            session.cancellation = task.cancelled
            if not task.cancelled.is_set():
                self._restart_session(session)

        self._begin_transition(task, restart)

    def request_stop(self) -> None:
        task = self.transition
        if task is not None:
            if task.action != "停止":
                task.cancelled.set()
                session = self.session
                if session is not None and isinstance(session, DebugSession):
                    session.cancel_pending()
            return
        if self._inspection is not None:
            self._inspection.cancelled.set()
        if self.session is not None:
            self._begin_transition(DebugTransition("停止"), self.stop)

    def take_transition(self) -> DebugTransition | None:
        task = self.transition
        if task is None or not task.done.is_set():
            return None
        self.transition = None
        # 停止可能晚于原生启动成功、早于界面轮询。仍须释放尚未发布的进程。
        if task.cancelled.is_set() and self.session is not None:
            self.request_stop()
            return None
        return task

    def start(self, target: DebugTarget) -> DebugSession:
        """启动调试会话并记录源断点对应的调试器编号。

        参数：
            target: prepare_target 返回的调试目标。
        返回：
            已启动的调试会话。
        """
        if self.session is not None:
            raise ValueError("调试会话已经启动")
        if self.session_factory is not None:
            session = self.session_factory(target.debugger)
        elif target.backend == "cdb":
            session = CdbDebuggerSession(target.debugger)
        else:
            session = MiDebuggerSession(target.debugger)
        self.session = session
        self.target = target
        self.source_map = target.source_map
        self.symbols = dict(target.symbols or {})
        try:
            if self.transition is not None:
                session.cancellation = self.transition.cancelled
                if self.transition.cancelled.is_set():
                    raise ValueError("调试启动已取消")
            session.start(
                target.executable,
                target.arguments,
                target.working_directory,
                target.environment,
                target.breakpoints,
            )
        except Exception as startup_error:
            self.breakpoint_numbers.clear()
            try:
                session.close()
            except (OSError, ValueError) as cleanup_error:
                # 启动失败也可能已经创建子进程。清理失败时保留引用供界面重试。
                raise ValueError(f"{startup_error}，清理调试器失败：{cleanup_error}") from startup_error
            self.session = None
            raise
        debugger_numbers = getattr(session, "_breakpoint_numbers", {})
        self.breakpoint_numbers.clear()
        for generated_path, generated_line in target.breakpoints:
            number = debugger_numbers.get((generated_path, generated_line))
            if not number:
                continue
            # 语句 ID 对应的生成位置可能与持久化行号不同，删除时须使用原请求坐标。
            source = target.breakpoint_sources.get((generated_path, generated_line))
            if source is not None:
                self.breakpoint_numbers[source] = number
                continue
            entry = self.map_location(generated_path, generated_line, exact=True)
            if entry is not None:
                self.breakpoint_numbers[(entry.source_file_id, entry.source_line)] = number
        return session

    def stop(self) -> None:
        """关闭当前调试会话并清理运行期断点编号；无参数，无返回值。"""
        session = self.session
        if self._inspection is not None:
            self._inspection.cancelled.set()
            self._inspection = None
        if session is not None:
            session.close()
        self.session = None
        self.breakpoint_numbers.clear()
        self._breakpoint_resolution_errors.clear()

    @property
    def inspecting(self) -> bool:
        return self._inspection is not None or self.transition is not None

    def inspect_stop(self) -> None:
        session = self.session
        if session is None or session.state != DebugState.STOPPED or self.inspecting:
            return
        self._begin_inspection(DebugInspection(session))

    def inspect_expression(self, expression: str, new_value: str | None = None) -> None:
        """求值或赋值独占当前暂停会话，赋值后在同一线程重新读取变量。"""
        session = self._require_session()
        if session.state != DebugState.STOPPED:
            raise ValueError("调试会话未暂停")
        if not expression.strip() or (new_value is not None and not new_value.strip()):
            raise ValueError("表达式和新值不能为空")
        self._begin_inspection(DebugInspection(session, expression.strip(), new_value))

    def _begin_inspection(self, request: DebugInspection) -> None:
        self._inspection = request
        try:
            request.start()
        except RuntimeError as error:
            self._inspection = None
            raise ValueError(f"无法启动调试查询：{error}") from error

    def take_inspection(self) -> DebugInspection | None:
        request = self._inspection
        if request is None or not request.done.is_set():
            return None
        self._inspection = None
        if self.session is None or request.session is not self.session:
            return None
        if not request.interrupt and self.session.state != DebugState.STOPPED:
            return None
        if request.breakpoints is not None:
            self.breakpoint_numbers.update(request.breakpoints.added)
            for key in request.breakpoints.removed:
                self.breakpoint_numbers.pop(key, None)
        return request

    def poll_events(self) -> list[DebugEvent]:
        """轮询当前会话事件；无会话时返回空列表。"""
        # 命令响应和通知共用调试器输出队列，查询未完成时不能并行消费。
        if self.inspecting:
            return []
        return self.session.poll_events() if self.session is not None else []

    def request_pause(self) -> None:
        """中断工具可能等待数秒，收到真正的停止事件后才允许读取暂停帧。"""
        session = self._require_session()
        if session.state != DebugState.RUNNING:
            raise ValueError("程序未在运行")
        self._begin_inspection(DebugInspection(session, interrupt=True))

    def pause(self) -> None:
        """暂停当前调试会话；无参数，无返回值。"""
        if self.session is not None:
            self._require_session().pause()

    def continue_execution(self) -> None:
        """继续执行当前暂停的调试会话；无参数，无返回值。"""
        self._require_session().continue_execution()

    def step_over(self) -> None:
        """在当前会话执行单步跳过；无参数，无返回值。"""
        if self.session is not None:
            self._require_session().step_over()

    def step_into(self) -> None:
        """在当前会话执行单步进入；无参数，无返回值。"""
        if self.session is not None:
            self._require_session().step_into()

    def step_out(self) -> None:
        """在当前会话执行跳出函数；无参数，无返回值。"""
        if self.session is not None:
            self._require_session().step_out()

    def evaluate(self, expression: str) -> str:
        """计算表达式；参数为表达式文本，返回调试器格式化后的值。"""
        return self._require_session().evaluate(expression)

    def set_value(self, expression: str, value: str) -> None:
        """修改表达式的值；参数为表达式和新值，无返回值。"""
        self._require_session().set_value(expression, value)

    def list_variables(self) -> list[tuple[str, str]]:
        """读取当前帧变量；无参数，返回名称和值的列表。"""
        return self._require_session().list_variables()

    def list_frames(self) -> list[dict[str, str]]:
        """读取当前线程调用栈；无参数，返回调试帧字典列表。"""
        session = self._require_session()
        return session.list_frames()

    def restart(self) -> None:
        """重新启动当前调试会话并保留断点；无参数，无返回值。"""
        self._restart_session(self._require_session())

    def _restart_session(self, session: DebugSession) -> None:
        if not isinstance(session, CdbDebuggerSession):
            session.restart()
            return
        # CDB 重建进程会重新分配编号，按生成位置把新编号绑定回原源码坐标。
        previous = {number: location for location, number in session._breakpoint_numbers.items()}
        try:
            session.restart()
        except (OSError, ValueError):
            if session.process is None:
                self.session = None
                self.breakpoint_numbers.clear()
            raise
        updated = {
            key: session._breakpoint_numbers[previous[number]]
            for key, number in self.breakpoint_numbers.items()
            if number in previous and previous[number] in session._breakpoint_numbers
        }
        self.breakpoint_numbers = updated

    def map_location(
        self,
        generated_file: str | Path,
        generated_line: int,
        *,
        exact: bool = False,
    ) -> DebugLocation | None:
        """将生成代码位置映射为源代码位置。

        参数：
            generated_file: 调试器报告的生成文件路径或相对路径。
            generated_line: 调试器报告的生成代码行号。
        返回：
            映射成功时返回 DebugLocation，否则返回 None。
        """
        path = Path(generated_file)
        relative = str(generated_file).replace("\\", "/").lstrip("./")
        if self._output_root is not None:
            try:
                relative = path.resolve().relative_to(self._output_root).as_posix()
            except (OSError, ValueError):
                pass
        entry = (
            self.source_map.by_generated_exact(relative, generated_line)
            if exact
            else self.source_map.by_generated(relative, generated_line)
        )
        if entry is None:
            entry = next(
                (
                    item
                    for item in self.source_map.entries
                    if Path(item.generated_file).name == path.name and item.generated_line == generated_line
                ),
                None,
            )
        if entry is None:
            return None
        return DebugLocation(
            entry.source_file_id,
            entry.source_line,
            entry.generated_file,
            entry.generated_line,
            entry.node_id,
        )

    def request_breakpoints(
        self, *, add: tuple[str, int, str] | None = None, remove: Iterable[tuple[str, int]] = (),
    ) -> None:
        """批量删除和单项切换共享调试器命令队列，结果由轮询线程提交。"""
        session = self._require_session()
        if session.state != DebugState.STOPPED:
            raise ValueError("请先暂停程序再修改断点")
        batch = BreakpointBatch()
        if add is not None:
            file_id, line, node = add
            path, generated_line = self._breakpoint_target(session, file_id, line, node)
            batch.additions[(file_id, line)] = (path, generated_line, node)
        batch.removals = {key: self.breakpoint_numbers.get(key, "") for key in remove}
        self._begin_inspection(DebugInspection(session, breakpoints=batch))

    def add_breakpoint(
        self,
        source_file_id: str,
        source_line: int,
        statement_id: str = "",
    ) -> str:
        """将源断点加入当前会话，优先按稳定语句 ID 查找生成位置。"""
        session = self._require_session()
        path, line = self._breakpoint_target(session, source_file_id, source_line, statement_id)
        number = session.add_breakpoint(path, line)
        if number:
            self.breakpoint_numbers[(source_file_id, source_line)] = number
        return number

    def _breakpoint_target(
        self, session: DebugSession, source_file_id: str, source_line: int, statement_id: str,
    ) -> tuple[str, int]:
        matches = self.source_map.generated_for_breakpoint(
            source_file_id,
            source_line,
            statement_id,
        )
        if not matches:
            raise ValueError("当前断点未找到对应的可执行代码")
        if self._output_root is None:
            raise ValueError("调试生成目录尚未准备")
        match = matches[0]
        generated_path = Path(match.generated_file)
        if isinstance(session, CdbDebuggerSession):
            generated_path = self._output_root / generated_path
        return generated_path.as_posix(), match.generated_line

    def remove_breakpoint(self, source_file_id: str, source_line: int) -> None:
        """从当前会话删除源断点；参数为源文件 ID 和行号，无返回值。"""
        number = self.breakpoint_numbers.get((source_file_id, source_line), "")
        if number:
            self._require_session().remove_breakpoint(number)
            self.breakpoint_numbers.pop((source_file_id, source_line), None)

    def start_process(self, target: RunTarget) -> None:
        """通过注入的进程委托启动普通运行目标；参数为运行目标，无返回值。"""
        if self.process_runner is None:
            raise ValueError("未配置普通运行进程委托")
        self.process_runner.start(
            [[target.executable, *target.arguments]],
            target.working_directory,
            target.environment,
        )

    def stop_process(self) -> None:
        """通过注入的进程委托停止普通运行进程；无参数，无返回值。"""
        if self.process_runner is not None:
            self.process_runner.stop()

    @staticmethod
    def _prepare_working_directory(configuration: BuildConfiguration, root: Path, prefix: str) -> Path:
        """解析并校验工作目录；参数为配置、根目录和错误前缀，返回目录路径。"""
        directory = configuration.resolve_working_directory(root)
        if not configuration.working_directory:
            directory.mkdir(parents=True, exist_ok=True)
        if not directory.is_dir():
            label = f"{prefix}工作目录" if prefix else "工作目录"
            raise ValueError(f"{label}不存在：{directory}")
        return directory

    def _require_session(self) -> DebugSession:
        """返回允许接收新命令的当前会话。"""
        if self.transition is not None:
            raise ValueError("调试器正在切换状态")
        if self.inspecting:
            raise ValueError("正在处理暂停帧命令，请稍后重试")
        if self.session is None:
            raise ValueError("调试会话未启动")
        return self.session

