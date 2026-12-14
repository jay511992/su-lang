"""构建期组件注册表隔离回归。

构建入口可能补齐 DUI 组件元数据；这类进程级注册必须被限制在单次构建内，
否则会改变后续项目切换后 UI 工具箱与补全所依赖的全局组件集合。
"""

from compiler.build_manager import BuildManager, BuildResult
from model.ast import Program
from model.build_configuration import BuildConfiguration
from model.window_form import (
    COMPONENT_DEFINITION_BY_KEY,
    ComponentDefinition,
    component_definitions,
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
    seen: list[bool] = []

    def fake_ensure():
        register_component_definition(_definition())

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
