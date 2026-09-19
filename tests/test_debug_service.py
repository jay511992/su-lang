from pathlib import Path

from compiler.cpp_generator import GeneratedCppFile, GeneratedSourceMapping
from debug.breakpoints import Breakpoint
from debug.source_map import SourceMap
from services.debug_service import DebugService


class FakeBuildService:
    def launch_executable(self, program, root, configuration):
        return str(Path(root) / "app.exe")

    def generate(self, program, root, configuration):
        generated = GeneratedCppFile(
            "nested/main.cpp",
            "int main() {}\n",
            source_mappings=[GeneratedSourceMapping(1, "file_a", 3, "node_a")],
        )
        project = type("Project", (), {"files": [generated]})()
        return project, []


class FakeSession:
    def __init__(self, debugger):
        self.debugger = debugger
        self.events = []
        self.added_breakpoints = []
        self._breakpoint_numbers = {}
        self._breakpoint_errors = []
        self.closed = False

    @property
    def breakpoint_numbers(self):
        return self._breakpoint_numbers

    @property
    def breakpoint_errors(self):
        return self._breakpoint_errors

    def start(self, executable, arguments, working_directory, environment, breakpoints):
        for index, pair in enumerate(breakpoints, 1):
            self._breakpoint_numbers[pair] = str(index)

    def close(self):
        self.closed = True

    def poll_events(self):
        return self.events

    def pause(self): pass
    def continue_execution(self):
        self.continued = True
    def step_over(self): pass
    def step_into(self): pass
    def step_out(self): pass
    def restart(self): pass
    def evaluate(self, expression): return expression
    def set_value(self, expression, value): pass
    def list_variables(self): return []
    def list_frames(self): return []
    def add_breakpoint(self, source_file, line):
        self.added_breakpoints.append((source_file, line))
        return "2"
    def remove_breakpoint(self, number): pass


def test_prepare_target_maps_breakpoints(tmp_path, monkeypatch):
    """验证调试目标准备包含环境、工作目录和生成断点。"""
    configuration = _configuration(tmp_path)
    monkeypatch.setattr("services.debug_service.resolve_executable", lambda *args: "gdb")
    service = DebugService(FakeBuildService(), session_factory=FakeSession)
    target = service.prepare_target(object(), tmp_path, configuration, [Breakpoint("file_a", 3)], {"node_a": ("file_a", 3)})
    assert target.breakpoints == [("nested/main.cpp", 1)]
    assert target.working_directory.is_dir()


def test_session_lifecycle_and_location_mapping(tmp_path, monkeypatch):
    """验证会话启动、断点编号、位置映射和停止。"""
    configuration = _configuration(tmp_path)
    monkeypatch.setattr("services.debug_service.resolve_executable", lambda *args: "gdb")
    service = DebugService(FakeBuildService(), session_factory=FakeSession)
    target = service.prepare_target(object(), tmp_path, configuration, [Breakpoint("file_a", 3)], {"node_a": ("file_a", 3)})
    service.start(target)
    assert service.breakpoint_numbers[("file_a", 3)] == "1"
    generated_path = tmp_path / ".sulang" / "generated" / "cpp" / "nested" / "main.cpp"
    assert service.map_location(generated_path, 1).source_file_id == "file_a"
    assert service.add_breakpoint("file_a", 3) == "2"
    assert service.session.added_breakpoints == [("nested/main.cpp", 1)]
    service.continue_execution()
    assert service.session.continued is True
    service.stop()
    assert service.session is None


def test_prepare_run_target(tmp_path):
    """验证普通运行目标不依赖 Qt。"""
    configuration = _configuration(tmp_path)
    target = DebugService(FakeBuildService()).prepare_run_target(object(), tmp_path, configuration)
    assert target.executable.endswith("app.exe")
    assert target.working_directory.is_dir()


def test_mfc_target_uses_cdb_backend_and_absolute_generated_breakpoints(tmp_path, monkeypatch):
    """MFC 调试目标应选择 CDB，并把 PDB 源文件映射到持久化生成目录。"""
    configuration = _configuration(tmp_path)
    program = type("Program", (), {"metadata": {"ui_framework": "mfc"}, "code_files": []})()
    monkeypatch.setattr(
        "services.debug_service.detect_msvc_environment",
        lambda *_args: {
            "compiler": "cl.exe",
            "debugger": "cdb.exe",
            "environment": {},
            "vcvarsall": "",
            "error": "",
        },
    )
    service = DebugService(FakeBuildService(), session_factory=FakeSession)
    target = service.prepare_target(
        program,
        tmp_path,
        configuration,
        [Breakpoint("file_a", 3)],
        {"node_a": ("file_a", 3)},
    )

    assert target.backend == "cdb"
    assert target.debugger == "cdb.exe"
    assert target.breakpoints == [(str((tmp_path / ".sulang/generated/cpp/nested/main.cpp").resolve()).replace("\\", "/"), 1)]


def test_prepare_target_reuses_prebuilt_source_map(tmp_path, monkeypatch):
    """编译完成后的调试目标准备不应再次生成 C++ 工程。"""
    configuration = _configuration(tmp_path)
    build_service = FakeBuildService()
    service = DebugService(build_service, session_factory=FakeSession)
    monkeypatch.setattr("services.debug_service.resolve_executable", lambda *args: "gdb")
    monkeypatch.setattr(
        build_service,
        "generate",
        lambda *_args: (_ for _ in ()).throw(AssertionError("不应重复生成")),
    )
    source_map = SourceMap.from_generated(
        [GeneratedCppFile(
            "nested/main.cpp",
            "int main() {}\n",
            source_mappings=[GeneratedSourceMapping(1, "file_a", 3, "node_a")],
        )],
        {"node_a": ("file_a", 3)},
    )

    target = service.prepare_target(
        object(),
        tmp_path,
        configuration,
        [Breakpoint("file_a", 3)],
        {},
        source_map=source_map,
    )

    assert target.source_map is source_map
    assert target.breakpoints == [("nested/main.cpp", 1)]


def _configuration(tmp_path):
    """创建测试用构建配置；参数为临时目录，返回合法配置。"""
    from model.build_configuration import BuildConfiguration
    return BuildConfiguration(debugger="gdb", auto_toolchain=False)
