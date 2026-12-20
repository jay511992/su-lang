"""构建期组件注册表隔离回归。

构建入口可能补齐 DUI 组件元数据；这类进程级注册必须被限制在单次构建内，
否则会改变后续项目切换后 UI 工具箱与补全所依赖的全局组件集合。
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

from compiler.build_manager import BuildManager, BuildResult
from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.component_events import (
    COMPONENT_EVENT_DEFINITIONS,
    ComponentEventDefinition,
    event_definition,
    register_event_definition,
)
from model.window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    ComponentDefinition,
    component_definition,
    component_definitions,
    isolated_component_definitions,
    register_component_definition,
)

_TEST_KEY = "__构建隔离测试组件__"


def _definition() -> ComponentDefinition:
    return ComponentDefinition(
        key=_TEST_KEY,
        display_name="临时",
        name_prefix="临时",
        default_text="",
        default_width=1,
        default_height=1,
    )


def test_build_restores_component_registry(tmp_path, monkeypatch):
    before = tuple(component_definitions())
    events = dict(COMPONENT_EVENT_DEFINITIONS)
    seen: list[bool] = []

    def fake_ensure():
        register_component_definition(_definition())
        register_event_definition(ComponentEventDefinition(_TEST_KEY, "临时事件"))

    def fake_compile(self, *_args, **_kwargs):
        self._ensure_dui_component_metadata()
        seen.append(any(item.key == _TEST_KEY for item in component_definitions()))
        return BuildResult(True, False)

    monkeypatch.setattr(BuildManager, "_ensure_dui_component_metadata", staticmethod(fake_ensure))
    monkeypatch.setattr(BuildManager, "_compile", fake_compile)

    result = BuildManager().build(
        Program.create_default(), tmp_path, BuildConfiguration(auto_toolchain=False),
    )

    assert result.success
    assert seen == [True], "构建期间组件元数据补齐应正常生效"
    assert tuple(component_definitions()) == before, "构建结束后必须精确还原注册表"
    assert _TEST_KEY not in COMPONENT_DEFINITION_BY_KEY
    assert COMPONENT_EVENT_DEFINITIONS == events


def test_build_cannot_leak_or_revert_another_threads_scan():
    ready, resume = Event(), Event()

    def build():
        with isolated_component_definitions():
            register_component_definition(_definition())
            register_event_definition(ComponentEventDefinition(_TEST_KEY, "构建"))
            ready.set()
            assert resume.wait(5)
            assert component_definition(_TEST_KEY).display_name == "临时"
            assert event_definition(_TEST_KEY).display_name == "构建"

    with isolated_component_definitions(), ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(build)
        try:
            assert ready.wait(5)
            assert component_definition(_TEST_KEY) is None
            assert event_definition(_TEST_KEY) is None
            with isolated_component_definitions(publish=True):
                register_component_definition(replace(_definition(), display_name="新扫描"))
                register_event_definition(ComponentEventDefinition(_TEST_KEY, "新扫描"))
        finally:
            resume.set()
        task.result(timeout=5)
        assert component_definition(_TEST_KEY).display_name == "新扫描"
        assert event_definition(_TEST_KEY).display_name == "新扫描"
