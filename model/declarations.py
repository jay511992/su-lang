from collections.abc import Iterable
from typing import Protocol, TypeVar


class NamedDeclaration(Protocol):
    name: str


T = TypeVar("T", bound=NamedDeclaration)


def is_blank_name(name: object) -> bool:
    """空名称声明只是编辑占位行；非文本名称仍应交给校验器报错。"""
    return isinstance(name, str) and not name.strip()


def named_declarations(items: Iterable[T]) -> list[T]:
    """提供参与语义处理的声明，不改动表格和源码中的原始占位行。"""
    return [item for item in items if not is_blank_name(item.name)]
