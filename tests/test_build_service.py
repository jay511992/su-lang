from pathlib import Path

from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.build_service import BuildService


class FakeBuildManager:
    """记录服务调用的构建管理器替身。"""

    def __init__(self):
        self.calls = []

    def build(self, program, root, configuration, dry_run, operation):
        self.calls.append(("build", program, Path(root), configuration, dry_run, operation))
        from compiler.build_manager import BuildResult
        return BuildResult(True, dry_run, output="ok")

    def generate(self, program, root, configuration):
        self.calls.append(("generate", program, Path(root), configuration))
        return object(), []

    def executable_path(self, program, root, configuration):
        self.calls.append(("executable_path", program, Path(root), configuration))
        return Path(root) / "app.exe"

    def launch_executable(self, program, root, configuration):
        self.calls.append(("launch_executable", program, Path(root), configuration))
        return str(Path(root) / "app.exe")


def test_build_service_delegates_build_and_tracks_task(tmp_path):
    """验证 BuildService 统一代理构建并记录任务结果。"""
    manager = FakeBuildManager()
    service = BuildService(manager)
    program = Program(name="service-test")

    result = service.build(program, tmp_path, BuildConfiguration(), dry_run=True, operation="build")

    assert result.success is True
    assert service.task is not None
    assert service.task.status == "succeeded"
    assert manager.calls[0][0] == "build"
    assert manager.calls[0][4:] == (True, "build")


def test_build_service_exposes_non_execution_operations(tmp_path):
    """验证生成和启动目标解析也通过同一个服务边界完成。"""
    manager = FakeBuildManager()
    service = BuildService(manager)
    program = Program(name="service-test")
    configuration = BuildConfiguration()

    service.generate(program, tmp_path, configuration)
    assert service.executable_path(program, tmp_path, configuration) == tmp_path / "app.exe"
    assert service.launch_executable(program, tmp_path, configuration).endswith("app.exe")
    assert [call[0] for call in manager.calls] == ["generate", "executable_path", "launch_executable"]
