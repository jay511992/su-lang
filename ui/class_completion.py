"""把当前函数作用域中的类对象转换为成员候选。"""

from model.ast import Assembly, Program, Subroutine
from model.class_symbols import LIFECYCLE_METHODS, class_for_type, scope_variables
from model.data_types import type_label
from model.declarations import named_declarations
from modules.code_punctuation import empty_call_completion
from modules.pinyin import search_keys


def class_completion_entries(program: Program, assembly: Assembly, routine: Subroutine | None) -> list[tuple]:
    entries: list[tuple] = []

    def add_members(target: Assembly, owner: str, seen: frozenset[str]) -> None:
        if target.id in seen:
            return
        for method in named_declarations(target.subroutines):
            if method.name in LIFECYCLE_METHODS:
                continue
            name = method.name
            path = f"{owner}.{name}"
            parameters = list(named_declarations(method.parameters))
            insertion, offset = empty_call_completion(name, len(parameters))
            details = [name, f"所属类：{target.name}", f"返回值：{type_label(method.return_type) or '无返回值'}"]
            details.extend(f"参数：{item.name} · {type_label(item.type) or '整数型'} · {item.remark}" for item in parameters)
            if method.remark:
                details.append("说明：" + method.remark)
            entries.append((name, name, "类方法", method.remark,
                            search_keys(path), True, owner, insertion, offset, "\n".join(details)))
        for field in named_declarations(target.assembly_variables):
            name = field.name
            path = f"{owner}.{name}"
            detail = f"{name}\n所属类：{target.name}\n类型：{type_label(field.type)}\n说明：{field.remark}"
            entries.append((name, name, "类成员", field.remark,
                            search_keys(path), True, owner, name, 0, detail))
            nested = class_for_type(program, field.type)
            if owner and nested is not None and not field.is_array:
                add_members(nested, path, seen | {target.id})

    for owner, variable in scope_variables(program, assembly, routine).items():
        if "." in owner:
            continue
        target = class_for_type(program, variable.type)
        if target is not None and not variable.is_array:
            add_members(target, owner, frozenset())
    return entries
