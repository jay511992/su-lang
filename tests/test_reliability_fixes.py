"""核心生命周期与持久化边界回归。"""

import sys

import pytest

from compiler.build_manager import BuildManager
from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from model.validator import ModelValidator
from state.history import History
from storage.project_store import ProjectStore
from storage.recent_projects import RecentProjects
from ui.process_runner import ProcessRunner


@pytest.mark.parametrize("template", ["static_library", "dynamic_library", "module", "window", "console", "blank"])
def test_built_in_project_targets_pass_metadata_validation(template):
    issues = ModelValidator().validate(create_project(template), validate_calls=False)
    assert not [issue for issue in issues if issue.code in {
        "invalid_target_kind", "invalid_subsystem", "invalid_ui_framework", "invalid_dui_target",
    }]


def test_invalid_target_metadata_has_consistent_validation_and_build_errors(tmp_path):
    program = Program.create_default()
    program.metadata.update(target_kind=[], subsystem="window", ui_framework="dui ")
    issues = ModelValidator().validate(program, validate_calls=False)
    assert [issue.code for issue in issues] == ["invalid_target_kind", "invalid_subsystem", "invalid_ui_framework"]
    result = BuildManager().build(program, tmp_path)
    assert not result.success
    assert result.output.splitlines() == [issue.message for issue in issues]
    assert not list(tmp_path.iterdir())


def test_build_uses_project_configuration_unless_explicitly_overridden(tmp_path):
    program = Program.create_default()
    program.metadata["build_configuration"] = {"name": "Release", "platform": "Win32"}
    manager = BuildManager()

    stored_path = manager.executable_path(program, tmp_path)
    assert stored_path is not None and stored_path.parent == tmp_path / "build" / "32" / "Release"
    override = manager.executable_path(program, tmp_path, BuildConfiguration(name="Release", platform="x64"))
    assert override is not None and override.parent == tmp_path / "build" / "64" / "Release"


@pytest.mark.parametrize("limit", [0, -1, True, "50"])
def test_history_rejects_invalid_limit(limit):
    with pytest.raises(ValueError):
        History(limit)


def test_project_backups_are_unique_within_one_second(tmp_path):
    target = tmp_path / "demo.suproj"
    store = ProjectStore()
    store.save_manifest(Program.create_default(), target)
    store.save_manifest(Program.create_default(), target)
    backups = list(tmp_path.glob("demo.suproj.bak-*"))
    assert len(backups) == 1
    store.save_manifest(Program.create_default(), target)
    assert len(list(tmp_path.glob("demo.suproj.bak-*"))) == 2


def test_process_runner_keeps_system_environment(qtbot, tmp_path):
    runner = ProcessRunner()
    output: list[str] = []
    runner.output.connect(output.append)
    try:
        with qtbot.waitSignal(runner.finished, timeout=5000) as finished:
            runner.start(
                [[sys.executable, "-c", "import os; print(bool(os.environ.get('PATH')))"]],
                tmp_path,
                {},
            )
        assert finished.args == [True, False]
        assert "True" in "".join(output)
    finally:
        runner.shutdown()


@pytest.mark.parametrize("limit", [0, -1, True, "50"])
def test_recent_projects_rejects_invalid_limit(tmp_path, limit):
    with pytest.raises(ValueError):
        RecentProjects(tmp_path / "recent.json", limit)


def test_recent_projects_load_deduplicates_case_insensitive_paths(tmp_path):
    history = tmp_path / "recent.json"
    history.write_text(
        '[{"path":"C:/Work/Demo.suproj","pinned":false},'
        ' {"path":"c:/work/demo.suproj","pinned":true},'
        ' {"path":"C:/Work/Other.suproj","pinned":false}]',
        encoding="utf-8",
    )
    assert RecentProjects(history).load() == [
        {"path": "C:/Work/Demo.suproj", "pinned": False},
        {"path": "C:/Work/Other.suproj", "pinned": False},
    ]
