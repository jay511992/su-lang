"""Agent 受控构建检查、反馈脱敏与取消。"""

from pathlib import Path
from threading import Event

from compiler.build_manager import BuildManager, BuildResult
from model.ast import Program
from model.build_configuration import BuildConfiguration
from services.agent_build import MAX_BUILD_FEEDBACK_CHARS, AgentBuildChecker


class FakeBuildService:
    def __init__(self, result: BuildResult):
        self.result = result
        self.calls = []

    def check(self, program, root, configuration, *, cancellation=None):
        self.calls.append((program, Path(root), cancellation))
        return self.result


def test_agent_build_checker_only_uses_check_operation_and_sanitizes_output(tmp_path):
    external = Path("C:/Users/示例/AppData/Local/Temp/agent.cpp")
    output = (
        f"{tmp_path / '源码.cpp'}:3: 错误\n{external}:7: 警告\n"
        "\\\\server\\private-share\\build\\module.cpp:9: 错误\n"
        "/home/private user/build/module.cpp:11: 错误\n"
        + "x" * (MAX_BUILD_FEEDBACK_CHARS + 200)
    )
    service = FakeBuildService(BuildResult(False, False, output=output))

    result = AgentBuildChecker(service, tmp_path)(Program(), Event())

    assert not result.success and result.truncated
    assert service.calls[0][2] is not None
    assert "<项目>" in result.output
    assert "<外部路径>/agent.cpp" in result.output
    assert str(tmp_path) not in result.output
    assert "Users/示例" not in result.output.replace("\\", "/")
    assert "private-share" not in result.output
    assert "private user" not in result.output
    assert len(result.output) <= MAX_BUILD_FEEDBACK_CHARS


def test_agent_build_checker_links_agent_stop_to_build_token(tmp_path):
    stop = Event()

    class CancellingService(FakeBuildService):
        def check(self, program, root, configuration, *, cancellation=None):
            stop.set()
            assert cancellation.requested
            return BuildResult(False, False, output="构建已取消。", cancelled=True)

    result = AgentBuildChecker(
        CancellingService(BuildResult(False, False)), tmp_path,
    )(Program(), stop)

    assert result.cancelled and not result.success


def test_build_manager_check_uses_temporary_directories_and_keeps_normal_artifact(tmp_path, monkeypatch):
    manager = BuildManager()
    configuration = BuildConfiguration()
    normal_output = manager.executable_path(Program(), tmp_path, configuration)
    assert normal_output is not None
    normal_output.parent.mkdir(parents=True)
    normal_output.write_bytes(b"normal-build")
    captured = {}

    def compile_candidate(program, root, config, **kwargs):
        captured.update(kwargs)
        build_dir = kwargs["build_dir_override"]
        source_dir, _ = config.resolve_directories(root)
        source_dir.mkdir(parents=True)
        build_dir.mkdir(parents=True)
        (source_dir / "candidate.cpp").write_text("candidate", encoding="utf-8")
        (build_dir / "candidate.exe").write_bytes(b"candidate")
        return BuildResult(True, False, output="检查通过")

    monkeypatch.setattr(manager, "_compile", compile_candidate)

    result = manager.build(Program(), tmp_path, configuration, operation="check")

    assert result.success
    assert captured["force_rebuild"] is True
    assert captured["publish_output"] is False
    assert normal_output.read_bytes() == b"normal-build"
    assert not (tmp_path / ".sulang" / "agent-check").exists()
