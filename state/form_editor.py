from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any

from model.ast import Assembly, CodeFile, DataType, Parameter, Program, Subroutine
from model.component_events import event_display_name, event_parameters
from model.form_events import form_event_definition
from model.identifiers import is_identifier
from model.window_form import COMPONENT_DEFINITION_BY_KEY, WindowComponent, WindowForm
from project_formats import SOURCE_SUFFIX
from state.document import ProjectDocument


class FormEditor:
    """以项目文档事务修改窗体，避免 Qt 控件直接操作持久化对象。"""

    EDITABLE_COMPONENT_FIELDS = frozenset({
        "name", "text", "x", "y", "width", "height", "parent_id", "z_order", "locked", "events", "properties",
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

    def add_component(
        self,
        kind: str,
        x: int,
        y: int,
        width: int | None = None,
        height: int | None = None,
    ) -> str:
        definition = COMPONENT_DEFINITION_BY_KEY.get(kind)
        if definition is None:
            raise ValueError(f"不支持的窗体组件类型：{kind}")
        component_id = ""

        def operation(program: Program) -> None:
            nonlocal component_id
            form = self._form(program)
            component = form.create_component(kind, x, y)
            if width is not None:
                component.width = min(
                    form.width,
                    max(definition.default_width, int(width)),
                )
            if height is not None:
                component.height = min(
                    form.height,
                    max(definition.default_height, int(height)),
                )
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
            geometry_fields = {"x", "y", "width", "height", "parent_id", "z_order"}
            if component.locked and geometry_fields.intersection(values):
                raise ValueError(f"组件已锁定，不能调整位置或尺寸：{component.name}")
            for name, value in values.items():
                if name in {"x", "y", "width", "height", "z_order"}:
                    value = int(value)
                elif name == "locked":
                    value = bool(value)
                elif name in {"events", "properties"}:
                    value = deepcopy(value)
                setattr(component, name, value)
            component.x = max(0, min(component.x, max(0, form.width - component.width)))
            component.y = max(0, min(component.y, max(0, form.height - component.height)))

        return self.document.commit_validated("修改窗体组件", operation)

    def create_event_handler(self, component_id: str, event_name: str) -> tuple[str, str, bool]:
        """创建并绑定事件子程序，返回子程序 ID、名称和是否发生修改。

        ``component_id`` 传窗体 ID 时按窗体事件处理（命名 ``_窗体名_事件名``），
        否则按组件事件处理（命名 ``_组件名_事件名``）。
        """
        handler_id = ""
        handler_name = ""

        def operation(program: Program) -> None:
            nonlocal handler_id, handler_name
            form = self._form(program)
            if component_id == form.id:
                event = form_event_definition(event_name)
                if event is None:
                    raise ValueError(f"窗体不支持事件：{event_name}")
                current_target = str(form.events.get(event_name, "")).strip()
                current = program.find_subroutine(current_target) if current_target else None
                if current is not None:
                    handler_id = current[1].id
                    handler_name = current[1].name
                    return
                assembly = self._event_assembly(program)
                base_name = self._auto_handler_name(form.name, event.event.display_name, "_窗口")
                handler_name = self._unique_routine_name(assembly, base_name)
                routine = Subroutine(
                    name=handler_name,
                    return_type=DataType("无返回值"),
                    parameters=self._event_parameter_list(event_name, ()),
                )
                assembly.subroutines.append(routine)
                form.events[event_name] = routine.id
                handler_id = routine.id
                return

            component = self._component(form, component_id)
            definition = COMPONENT_DEFINITION_BY_KEY.get(component.kind)
            if definition is None or event_name not in definition.events:
                raise ValueError(f"组件“{component.name}”不支持事件：{event_name}")
            current_target = str(component.events.get(event_name, "")).strip()
            current = program.find_subroutine(current_target) if current_target else None
            if current is not None:
                handler_id = current[1].id
                handler_name = current[1].name
                return

            assembly = self._event_assembly(program)
            base_name = self._auto_handler_name(
                component.name if is_identifier(component.name) else "组件",
                event_display_name(event_name) or "事件",
                "_组件",
            )
            handler_name = self._unique_routine_name(assembly, base_name)
            routine = Subroutine(
                name=handler_name,
                return_type=DataType("无返回值"),
                parameters=self._event_parameter_list(event_name, event_parameters(event_name)),
            )
            assembly.subroutines.append(routine)
            component.events[event_name] = routine.id
            handler_id = routine.id

        changed = self.document.commit_validated("创建并绑定组件事件", operation)
        return handler_id, handler_name, changed

    @staticmethod
    def _auto_handler_name(owner_name: str, display_name: str, fallback: str) -> str:
        """按易语言习惯拼 ``_名称_事件名``；非法标识符回退 ``_组件_事件``。"""
        owner = owner_name if is_identifier(owner_name) else fallback.strip("_")
        event_key = display_name if is_identifier(display_name) else "事件"
        base_name = f"_{owner}_{event_key}"
        return base_name if is_identifier(base_name) else "_组件_事件"

    @staticmethod
    def _unique_routine_name(assembly: Assembly, base_name: str) -> str:
        """同名子程序追加 ``_2``、``_3`` 去重。"""
        used_names = {item.name.casefold() for item in assembly.subroutines}
        handler_name = base_name
        suffix = 2
        while handler_name.casefold() in used_names:
            handler_name = f"{base_name}_{suffix}"
            suffix += 1
        return handler_name

    @staticmethod
    def _event_parameter_list(
        event_name: str,
        definitions: Iterable[object],
    ) -> list[Parameter]:
        """把事件参数定义转成子程序参数，并保证中文参数名不重名。"""
        parameters = []
        parameter_names: set[str] = set()
        for index, definition in enumerate(definitions):
            base = str(getattr(definition, "name", "") or "")
            base = base if is_identifier(base) else f"param{index + 1}"
            parameter_name = base
            suffix = 2
            while parameter_name.casefold() in parameter_names:
                parameter_name = f"{base}_{suffix}"
                suffix += 1
            parameter_names.add(parameter_name.casefold())
            parameters.append(Parameter(
                name=parameter_name,
                type=DataType(str(getattr(definition, "type_name", "文本型") or "文本型")),
                is_by_ref=bool(getattr(definition, "is_by_ref", False)),
                is_array=bool(getattr(definition, "is_array", False)),
                remark=str(getattr(definition, "remark", "") or ""),
            ))
        if not parameters and event_name:
            return []
        return parameters

    @staticmethod
    def _event_assembly(program: Program) -> Assembly:
        """返回窗体事件默认程序集；空白项目首次绑定时补齐源码归属。"""
        if program.assemblies:
            return program.assemblies[0]
        assembly = Assembly(name="FormEvents")
        code_file = CodeFile(
            name="窗体事件",
            relative_path=f"窗体事件{SOURCE_SUFFIX}",
            assembly_ids=[assembly.id],
        )
        program.assemblies.append(assembly)
        program.code_files.append(code_file)
        return assembly

    def clear_event_handler(self, component_id: str, event_name: str) -> bool:
        """解除事件绑定，并清理仅由该绑定引用的自动生成子程序（组件或窗体）。"""
        removed_id = ""

        def operation(program: Program) -> None:
            nonlocal removed_id
            form = self._form(program)
            if component_id == form.id:
                removed_id = str(form.events.pop(event_name, "") or "")
            else:
                component = self._component(form, component_id)
                removed_id = str(component.events.pop(event_name, "") or "")
            if removed_id:
                self._prune_handler(program, removed_id)

        return self.document.commit_validated("解除组件事件绑定", operation)

    @staticmethod
    def _bound_handler_ids(program: Program) -> set[str]:
        targets: set[str] = set()
        for form in program.forms:
            targets.update(str(target) for target in form.events.values() if target)
            for component in form.components:
                targets.update(str(target) for target in component.events.values() if target)
        return targets

    @classmethod
    def _prune_handler(cls, program: Program, handler_id: str) -> bool:
        """删除无组件引用、无语句的自动事件子程序（``_组件名_事件名`` 形式）。"""
        if not handler_id or handler_id in cls._bound_handler_ids(program):
            return False
        for assembly in program.assemblies:
            for routine in list(assembly.subroutines):
                if routine.id != handler_id:
                    continue
                # 自动名形如 _按钮3_被单击（以 _ 开头且至少两段）；_启动子程序
                # 这类单段下划线名称不会被当作组件事件处理函数清理。
                automatic = routine.name.startswith("_") and routine.name.count("_") >= 2
                if not automatic or routine.statements or routine.variables:
                    return False
                assembly.subroutines.remove(routine)
                return True
        return False

    def resize_form(self, width: int, height: int) -> bool:
        """调整窗体尺寸，并在缩小时把越界组件钳回客户区。

        与逐组件修改合并到同一个文档事务，缩放一次只产生一条撤销记录。
        """
        new_width = max(WindowForm.MIN_WIDTH, min(10000, int(width)))
        new_height = max(WindowForm.MIN_HEIGHT, min(10000, int(height)))

        def operation(program: Program) -> None:
            form = self._form(program)
            if (form.width, form.height) == (new_width, new_height):
                return
            form.width = new_width
            form.height = new_height
            for component in form.components:
                component.width = max(16, min(component.width, new_width))
                component.height = max(16, min(component.height, new_height))
                component.x = max(0, min(component.x, new_width - component.width))
                component.y = max(0, min(component.y, new_height - component.height))

        return self.document.commit_validated("调整窗体大小", operation)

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
        return self.remove_components((component_id,))

    def remove_components(self, component_ids: Iterable[str]) -> bool:
        """在单个文档事务中删除多个组件。"""
        requested_ids = tuple(dict.fromkeys(component_ids))
        if not requested_ids:
            return False

        def operation(program: Program) -> None:
            form = self._form(program)
            existing_ids = {item.id for item in form.components}
            missing_ids = [item for item in requested_ids if item not in existing_ids]
            if missing_ids:
                raise KeyError(f"找不到窗体组件：{missing_ids[0]}")
            selected_ids = set(requested_ids)
            locked = next(
                (item for item in form.components if item.id in selected_ids and item.locked),
                None,
            )
            if locked is not None:
                raise ValueError(f"组件已锁定，不能删除：{locked.name}")
            removed_handlers = sorted({
                str(target)
                for item in form.components
                if item.id in selected_ids
                for target in item.events.values()
                if target
            })
            form.components[:] = [item for item in form.components if item.id not in selected_ids]
            # 删除组件后，其事件绑定指向的自动子程序若已无任何引用，一并清理。
            for handler_id in removed_handlers:
                self._prune_handler(program, handler_id)

        description = "删除窗体组件" if len(requested_ids) == 1 else "批量删除窗体组件"
        return self.document.commit_validated(description, operation)

    def duplicate_component(self, component_id: str) -> str:
        duplicated_ids = self.duplicate_components((component_id,))
        return duplicated_ids[0] if duplicated_ids else ""

    def duplicate_components(
        self,
        component_ids: Iterable[str],
        offset: tuple[int, int] = (16, 16),
    ) -> list[str]:
        """复制一组组件，并把整个选区作为一个整体限制在客户区内。"""
        requested_ids = tuple(dict.fromkeys(component_ids))
        if not requested_ids:
            return []
        duplicated_ids: list[str] = []

        def operation(program: Program) -> None:
            form = self._form(program)
            requested = set(requested_ids)
            sources = [item for item in form.components if item.id in requested]
            if len(sources) != len(requested_ids):
                existing = {item.id for item in sources}
                missing = next(item for item in requested_ids if item not in existing)
                raise KeyError(f"找不到窗体组件：{missing}")
            delta_x, delta_y = self._bounded_group_offset(form, sources, offset)
            next_z_order = max((item.z_order for item in form.components), default=-1) + 1
            id_mapping: dict[str, str] = {}
            duplicates: list[WindowComponent] = []
            for index, source in enumerate(sources):
                duplicate = WindowComponent.from_dict(source.to_dict())
                duplicate.id = WindowComponent(kind=source.kind).id
                duplicate.name = form.next_component_name(source.kind)
                duplicate.x = source.x + delta_x
                duplicate.y = source.y + delta_y
                duplicate.z_order = next_z_order + index
                duplicate.locked = False
                id_mapping[source.id] = duplicate.id
                form.components.append(duplicate)
                duplicates.append(duplicate)
                duplicated_ids.append(duplicate.id)
            for source, duplicate in zip(sources, duplicates, strict=True):
                duplicate.parent_id = id_mapping.get(source.parent_id, "")

        description = "复制窗体组件" if len(requested_ids) == 1 else "批量复制窗体组件"
        self.document.commit_validated(description, operation)
        return duplicated_ids

    def paste_components(
        self,
        payloads: Iterable[Mapping[str, Any]],
        offset: tuple[int, int] = (16, 16),
    ) -> list[str]:
        """从剪贴板数据批量创建组件，所有新组件共用一次撤销记录。"""
        sources = [WindowComponent.from_dict(dict(payload)) for payload in payloads]
        if not sources:
            return []
        invalid_kind = next(
            (item.kind for item in sources if item.kind not in COMPONENT_DEFINITION_BY_KEY),
            "",
        )
        if invalid_kind:
            raise ValueError(f"不支持的窗体组件类型：{invalid_kind}")
        pasted_ids: list[str] = []

        def operation(program: Program) -> None:
            form = self._form(program)
            for source in sources:
                source.width = max(16, min(int(source.width), form.width))
                source.height = max(16, min(int(source.height), form.height))
                source.x = max(0, min(int(source.x), form.width - source.width))
                source.y = max(0, min(int(source.y), form.height - source.height))
            delta_x, delta_y = self._bounded_group_offset(form, sources, offset)
            next_z_order = max((item.z_order for item in form.components), default=-1) + 1
            id_mapping: dict[str, str] = {}
            pasted: list[WindowComponent] = []
            for index, source in enumerate(sources):
                component = WindowComponent.from_dict(source.to_dict())
                component.id = WindowComponent(kind=source.kind).id
                component.name = form.next_component_name(source.kind)
                component.x = source.x + delta_x
                component.y = source.y + delta_y
                component.z_order = next_z_order + index
                component.locked = False
                id_mapping[source.id] = component.id
                form.components.append(component)
                pasted.append(component)
                pasted_ids.append(component.id)
            for source, component in zip(sources, pasted, strict=True):
                component.parent_id = id_mapping.get(source.parent_id, "")

        self.document.commit_validated("粘贴窗体组件", operation)
        return pasted_ids

    def update_component_geometries(
        self,
        changes: Mapping[str, Mapping[str, int]],
    ) -> bool:
        """批量更新位置和尺寸，保证对齐或多选拖动可以一次撤销。"""
        allowed_fields = {"x", "y", "width", "height"}
        normalized = {
            component_id: {name: int(value) for name, value in values.items()}
            for component_id, values in changes.items()
        }
        unknown = {
            name
            for values in normalized.values()
            for name in values
            if name not in allowed_fields
        }
        if unknown:
            raise ValueError(f"不支持的组件几何字段：{', '.join(sorted(unknown))}")
        if not normalized:
            return False

        def operation(program: Program) -> None:
            form = self._form(program)
            components = {
                component_id: self._component(form, component_id)
                for component_id in normalized
            }
            for component_id, values in normalized.items():
                component = components[component_id]
                if component.locked:
                    raise ValueError(f"组件已锁定，不能调整位置或尺寸：{component.name}")
                for name, value in values.items():
                    setattr(component, name, value)
                component.width = max(16, min(component.width, form.width))
                component.height = max(16, min(component.height, form.height))
                component.x = max(0, min(component.x, form.width - component.width))
                component.y = max(0, min(component.y, form.height - component.height))

        return self.document.commit_validated("批量调整窗体组件", operation)

    def set_components_locked(
        self,
        component_ids: Iterable[str],
        locked: bool,
    ) -> bool:
        """在单个文档事务中锁定或解除锁定多个组件。"""
        requested_ids = tuple(dict.fromkeys(component_ids))
        if not requested_ids:
            return False

        def operation(program: Program) -> None:
            form = self._form(program)
            components = [self._component(form, component_id) for component_id in requested_ids]
            for component in components:
                component.locked = bool(locked)

        description = "锁定窗体组件" if locked else "解除锁定窗体组件"
        return self.document.commit_validated(description, operation)

    def reorder_components(self, component_ids: Iterable[str], *, to_front: bool) -> bool:
        """把选中组件整体移到顶层或底层，并重新生成连续层级。"""
        requested_ids = tuple(dict.fromkeys(component_ids))
        if not requested_ids:
            return False

        def operation(program: Program) -> None:
            form = self._form(program)
            requested = set(requested_ids)
            ordered = sorted(
                enumerate(form.components),
                key=lambda pair: (pair[1].z_order, pair[0]),
            )
            selected = [item for _, item in ordered if item.id in requested]
            if len(selected) != len(requested_ids):
                existing = {item.id for item in selected}
                missing = next(item for item in requested_ids if item not in existing)
                raise KeyError(f"找不到窗体组件：{missing}")
            locked = next((item for item in selected if item.locked), None)
            if locked is not None:
                raise ValueError(f"组件已锁定，不能调整层级：{locked.name}")
            unselected = [item for _, item in ordered if item.id not in requested]
            form.components[:] = unselected + selected if to_front else selected + unselected
            for z_order, component in enumerate(form.components):
                component.z_order = z_order

        description = "组件置于顶层" if to_front else "组件置于底层"
        return self.document.commit_validated(description, operation)

    @staticmethod
    def _bounded_group_offset(
        form: WindowForm,
        components: Iterable[WindowComponent],
        offset: tuple[int, int],
    ) -> tuple[int, int]:
        items = list(components)
        if not items:
            return 0, 0
        requested_x, requested_y = map(int, offset)
        left = min(item.x for item in items)
        top = min(item.y for item in items)
        right = max(item.x + item.width for item in items)
        bottom = max(item.y + item.height for item in items)
        delta_x = max(-left, min(requested_x, form.width - right))
        delta_y = max(-top, min(requested_y, form.height - bottom))
        return delta_x, delta_y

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
