from __future__ import annotations

from copy import deepcopy

from model.ast import Program
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm
from state.document import ProjectDocument


class FormEditor:
    """以项目文档事务修改窗体，避免 Qt 控件直接操作持久化对象。"""

    EDITABLE_COMPONENT_FIELDS = frozenset({
        "name", "text", "x", "y", "width", "height", "parent_id", "z_order", "events", "properties",
    })

    def __init__(self, document: ProjectDocument, form_id: str):
        self.document = document
        self.form_id = form_id

    @property
    def form(self) -> WindowForm:
        form = self.document.program.find_form(self.form_id)
        if form is None:
            raise KeyError(f"找不到窗体：{self.form_id}")
        return form

    def add_component(self, kind: str, x: int, y: int) -> str:
        if kind not in COMPONENT_DEFINITION_BY_KEY:
            raise ValueError(f"不支持的窗体组件类型：{kind}")
        component_id = ""

        def operation(program: Program) -> None:
            nonlocal component_id
            form = self._form(program)
            component = form.create_component(kind, x, y)
            component.x = min(component.x, max(0, form.width - component.width))
            component.y = min(component.y, max(0, form.height - component.height))
            form.components.append(component)
            component_id = component.id

        self.document.commit_validated("添加窗体组件", operation)
        return component_id

    def update_component(self, component_id: str, **values) -> bool:
        unknown = set(values) - self.EDITABLE_COMPONENT_FIELDS
        if unknown:
            raise ValueError(f"不支持的组件字段：{', '.join(sorted(unknown))}")

        def operation(program: Program) -> None:
            form = self._form(program)
            component = self._component(form, component_id)
            for name, value in values.items():
                if name in {"x", "y", "width", "height", "z_order"}:
                    value = int(value)
                elif name in {"events", "properties"}:
                    value = deepcopy(value)
                setattr(component, name, value)
            component.x = max(0, min(component.x, max(0, form.width - component.width)))
            component.y = max(0, min(component.y, max(0, form.height - component.height)))

        return self.document.commit_validated("修改窗体组件", operation)

    def update_form(self, **values) -> bool:
        allowed = {"name", "title", "width", "height", "properties"}
        unknown = set(values) - allowed
        if unknown:
            raise ValueError(f"不支持的窗体字段：{', '.join(sorted(unknown))}")

        def operation(program: Program) -> None:
            form = self._form(program)
            for name, value in values.items():
                if name in {"width", "height"}:
                    value = int(value)
                elif name == "properties":
                    value = deepcopy(value)
                setattr(form, name, value)

        return self.document.commit_validated("修改窗体", operation)

    def remove_component(self, component_id: str) -> bool:
        def operation(program: Program) -> None:
            form = self._form(program)
            if not any(item.id == component_id for item in form.components):
                raise KeyError(f"找不到窗体组件：{component_id}")
            form.components[:] = [item for item in form.components if item.id != component_id]

        return self.document.commit_validated("删除窗体组件", operation)

    def duplicate_component(self, component_id: str) -> str:
        duplicated_id = ""

        def operation(program: Program) -> None:
            nonlocal duplicated_id
            form = self._form(program)
            source = self._component(form, component_id)
            duplicate = WindowComponent.from_dict(source.to_dict())
            duplicate.id = WindowComponent().id
            duplicate.name = form.next_component_name(source.kind)
            duplicate.x = min(source.x + 16, max(0, form.width - source.width))
            duplicate.y = min(source.y + 16, max(0, form.height - source.height))
            duplicate.z_order = max((item.z_order for item in form.components), default=-1) + 1
            form.components.append(duplicate)
            duplicated_id = duplicate.id

        self.document.commit_validated("复制窗体组件", operation)
        return duplicated_id

    def _form(self, program: Program) -> WindowForm:
        form = program.find_form(self.form_id)
        if form is None:
            raise KeyError(f"找不到窗体：{self.form_id}")
        return form

    @staticmethod
    def _component(form: WindowForm, component_id: str) -> WindowComponent:
        component = form.find_component(component_id)
        if component is None:
            raise KeyError(f"找不到窗体组件：{component_id}")
        return component
