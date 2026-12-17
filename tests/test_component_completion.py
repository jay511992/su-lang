"""窗体组件在代码候选中的注册回归。"""

from __future__ import annotations

from dataclasses import replace

from model.component_events import EventParameterDefinition
from model.project_templates import create_project
from model.window_form import (
    BUNDLED_COMPONENT_MODULE_ID,
    COMPONENT_DEFINITION_BY_KEY,
    ComponentInterfaceDefinition,
    register_component_definition,
)
from state.document import ProjectDocument
from state.form_editor import FormEditor
from ui.code_page import CodePage


class _PageStub:
    """只提供补全方法需要的文档属性，避免创建完整代码页。"""

    _component_interface_completion_description = (
        CodePage._component_interface_completion_description
    )

    def __init__(self, document: ProjectDocument) -> None:
        self.document = document


def test_component_completion_survives_missing_module_reference() -> None:
    """导入工程没有模块引用时，窗体组件仍必须出现在候选和成员候选中。"""
    original = COMPONENT_DEFINITION_BY_KEY["button"]
    definition = replace(
        original,
        module_id=BUNDLED_COMPONENT_MODULE_ID,
        events=("click",),
        properties=("text",),
        property_interfaces=(
            ComponentInterfaceDefinition(key="text", display_name="标题"),
        ),
        method_interfaces=(
            ComponentInterfaceDefinition(
                key="set_focus", display_name="获取焦点",
                parameters=(EventParameterDefinition("是否选中", "逻辑型", key="selected"),),
            ),
        ),
    )
    register_component_definition(definition, replace=True)
    try:
        document = ProjectDocument(create_project("window", "组件候选"))
        form = document.program.forms[0]
        editor = FormEditor(document, form.id)
        component_id = editor.add_component("button", 24, 24)
        form = document.program.forms[0]
        component = form.find_component(component_id)
        assert component is not None
        assert not document.program.module_references

        entries = CodePage._component_completion_entries(_PageStub(document))
    finally:
        register_component_definition(original, replace=True)

    instances = [entry for entry in entries if entry[2] == "组件实例"]
    properties = [entry for entry in entries if entry[2] == "组件属性"]
    methods = [entry for entry in entries if entry[2] == "组件方法"]
    assert [(entry[0], entry[5]) for entry in instances] == [(component.name, True)]
    assert [(entry[0], entry[6]) for entry in properties] == [("标题", f"{component.name} · 属性")]
    assert [(entry[0], entry[6]) for entry in methods] == [("获取焦点", f"{component.name} · 方法")]
    assert "是否选中: 逻辑型" in methods[0][9]
