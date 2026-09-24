"""核心生命周期与持久化边界回归。"""

import sys

import pytest

from model.ast import Program
from state.history import History
from storage.project_store import ProjectStore
from ui.process_runner import ProcessRunner


@pytest.mark.parametrize("limit", [0, -1, True, "50"])
def test_history_rejects_invalid_limit(limit):
    with pytest.raises(ValueError):
        History(limit)


def test_project_backups_are_unique_within_one_second(tmp_path):
    target = tmp_path / "demo.suproj"
    store = ProjectStore()
    store.save_json(Program.create_default(), target)
    store.save_json(Program.create_default(), target)
    backups = list(tmp_path.glob("demo.suproj.bak-*"))
    assert len(backups) == 1
    store.save_json(Program.create_default(), target)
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
