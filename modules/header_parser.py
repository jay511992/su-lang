from __future__ import annotations

import json
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

from modules.symbols import (
    LibraryClass,
    LibraryComponent,
    LibraryComponentInterface,
    LibraryComponentParameter,
    LibraryConstant,
    LibraryFunction,
    LibraryParameter,
    LibrarySymbolSet,
    LibraryType,
)

# 匹配函数声明：返回类型 函数名(参数列表) ;
_FUNCTION_RE = re.compile(
    r"^\s*(?:(?:extern\s+)(?:\"C\"\s*)?)?([\w:\s\*&<>]+?)\s+(~?\w+)\s*\((.*)\)\s*;?\s*$"
)

# 匹配 typedef 类型别名
_TYPEDEF_RE = re.compile(r"^\s*typedef\s+(.+?)\s+(\w+)\s*;")
_USING_RE = re.compile(r"^\s*using\s+([A-Za-z_]\w*)\s*=\s*(.+?)\s*;")
_TYPE_DECLARATION_START_RE = re.compile(
    r"^\s*(?:typedef\s+)?(?:struct|class|enum)(?:\s+class)?\b"
)
_TYPEDEF_BODY_RE = re.compile(
    r"^\s*typedef\s+(struct|class|enum)(?:\s+class)?"
    r"(?:\s+(?:[A-Z_][A-Z0-9_]*\s+)*[A-Za-z_]\w*)?"
    r"\s*\{(.*)\}\s*([A-Za-z_]\w*)\s*;?\s*$"
)

# 匹配 struct/class/enum 定义起始；允许常见导出宏、final 和继承列表。
_TYPE_START_RE = re.compile(
    r"^\s*(?:typedef\s+)?(struct|class|enum)(?:\s+class)?\s+"
    r"(?:(?:[A-Z_][A-Z0-9_]*\s+)*)([A-Za-z_]\w*)"
    r"(?:\s+final)?(?:\s*:[^{]+)?\s*\{?"
)
_DEFINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)(?:\s+(.*?))?\s*$")
_CONST_RE = re.compile(r"^\s*(?:extern\s+)?const\s+([\w:\s\*&<>]+?)\s+([A-Za-z_]\w*)\s*(?:=\s*(.*?))?\s*;\s*$")
_COMPONENT_INTERFACE_RE = re.compile(
    r"^\s*(?:SULANG_DUI|SU_WIN32)_(PROPERTY|METHOD|EVENT)\s*\((.*?)\)\s*;?\s*$"
)
_COMPONENT_CLASS_RE = re.compile(
    r"\bclass\s+(?:(?:[A-Z_][A-Z0-9_]*\s+)*)([A-Za-z_]\w*)"
    r"\s*(?:final\s*)?(?::|\{|$)"
)


def _strip_comment(line: str) -> str:
    """移除行内 C 注释（// ...）。"""
    index = line.find("//")
    if index >= 0:
        return line[:index].rstrip()
    return line.rstrip()


def _split_cpp_parameters(param_text: str) -> list[str]:
    """按顶层逗号拆分 C++ 参数，保留模板和默认表达式内部的逗号。"""
    result: list[str] = []
    start = 0
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "]": "[", "}": "{", ">": "<"}
    for index, character in enumerate(param_text):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'"}:
            quote = character
        elif character in "([{<":
            stack.append(character)
        elif character in ")]}>" and stack and stack[-1] == pairs[character]:
            stack.pop()
        elif character == "," and not stack:
            result.append(param_text[start:index].strip())
            start = index + 1
    result.append(param_text[start:].strip())
    return result


def _split_cpp_default(parameter: str) -> tuple[str, str]:
    """拆出参数声明的顶层默认值。"""
    stack: list[str] = []
    quote = ""
    escaped = False
    pairs = {")": "(", "]": "[", "}": "{", ">": "<"}
    for index, character in enumerate(parameter):
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'"}:
            quote = character
        elif character in "([{<":
            stack.append(character)
        elif character in ")]}>" and stack and stack[-1] == pairs[character]:
            stack.pop()
        elif character == "=" and not stack:
            return parameter[:index].strip(), parameter[index + 1:].strip()
    return parameter.strip(), ""


def _has_top_level_brace(value: str) -> bool:
    """判断花括号是否位于函数参数括号之外，避免累积函数定义正文。"""
    depth = 0
    quote = ""
    escaped = False
    for character in value:
        if quote:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == quote:
                quote = ""
            continue
        if character in {'"', "'"}:
            quote = character
        elif character == "(":
            depth += 1
        elif character == ")":
            depth = max(0, depth - 1)
        elif character == "{" and depth == 0:
            return True
    return False


def _parse_parameters(param_text: str) -> tuple[LibraryParameter, ...]:
    """将参数列表文本解析为 LibraryParameter 元组。"""
    params: list[LibraryParameter] = []
    if not param_text.strip() or param_text.strip() == "void":
        return ()
    for raw in _split_cpp_parameters(param_text):
        cleaned, default_value = _split_cpp_default(raw)
        if not cleaned:
            continue
        # 分离类型、指针/引用限定符、参数名和可选数组后缀。
        # clang-format 可能将限定符贴近参数名，不能只依赖中间空格。
        match = re.match(
            r"(.+?)([*&]+)?\s*([A-Za-z_]\w*)\s*(\[[^]]*\])?\s*$",
            cleaned,
        )
        if match:
            type_part = match.group(1).strip()
            declarator = match.group(2) or ""
            if declarator:
                type_part = f"{type_part} {declarator}"
            name = match.group(3)
        else:
            type_part = ""
            name = cleaned
        is_by_ref = _requires_writable_reference(type_part)
        is_array = match is not None and match.group(4) is not None
        params.append(LibraryParameter(
            name=name,
            type=type_part,
            is_by_ref=is_by_ref,
            is_array=is_array,
            default_value=default_value,
        ))
    return tuple(params)


def _requires_writable_reference(type_part: str) -> bool:
    """判断 C++ 参数是否是必须传入可写左值的引用。

    ``const T&`` 和右值引用能够接收临时值，不能按可写引用校验；
    ``T&`` 以及 ``const T*&`` 仍要求调用方传入变量。
    """
    value = str(type_part).strip()
    if "&" not in value or "&&" in value:
        return False
    referenced_type = value.split("&", 1)[0].strip()
    if "*" in referenced_type:
        top_level_qualifiers = referenced_type.rsplit("*", 1)[1]
        is_const = re.search(r"\bconst\b", top_level_qualifiers) is not None
    else:
        is_const = re.search(r"\bconst\b", referenced_type) is not None
    return not is_const


class HeaderParser:
    """解析 C/C++ 头文件，提取函数与类型声明及其元数据。"""

    def parse_file(self, path: str | Path) -> LibrarySymbolSet:
        """解析单个头文件并返回符号集合。"""
        target = Path(path).resolve()
        stat = target.stat()
        return _copy_symbol_set(_parse_header_file_cached(str(target), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))

    def parse_text(self, text: str) -> LibrarySymbolSet:
        """解析头文件文本并返回符号集合。"""
        symbols = LibrarySymbolSet()
        pending_meta: dict[str, str] = {}
        pending_params: dict[str, str] = {}
        pending_param_names: dict[str, str] = {}
        pending_continuation: tuple[str, str] | None = None
        buffer = ""
        type_buffer = ""
        type_brace_depth = 0
        declaration_line = 1
        namespace_stack: list[str] = []
        pending_namespace = ""
        # 类模块元数据：文件头的 @class / @class_handle / @class_source 与每个方法的 @method。
        class_name = next(
            (match.group(1).strip() for match in re.finditer(r"^// @class\s+(.+)$", text, re.MULTILINE)),
            "",
        )
        class_handle = next(
            (match.group(1).strip() for match in re.finditer(r"^// @class_handle\s+(.+)$", text, re.MULTILINE)),
            "",
        )
        class_source = next(
            (match.group(1).strip() for match in re.finditer(r"^// @class_source\s+(.+)$", text, re.MULTILINE)),
            "",
        )
        class_methods: list[LibraryFunction] = []

        lines = text.splitlines()
        for line_number, line in enumerate(lines, 1):
            stripped = line.strip()

            # 支持库导出函数可能声明在 namespace 内。生成的代码必须使用
            # “命名空间::符号”才能找到声明；这里记录作用域并拼进符号名。
            namespace_match = re.match(
                r"namespace\s+([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)\s*(\{)?$",
                stripped,
            )
            if namespace_match:
                if namespace_match.group(2):
                    namespace_stack.extend(namespace_match.group(1).split("::"))
                    pending_namespace = ""
                else:
                    pending_namespace = namespace_match.group(1)
                continue
            if pending_namespace and stripped == "{":
                namespace_stack.extend(pending_namespace.split("::"))
                pending_namespace = ""
                continue
            if namespace_stack and stripped.startswith("}") and "namespace" in stripped:
                namespace_stack.clear()
                continue
            if namespace_stack and stripped == "}":
                namespace_stack.pop()
                continue

            if type_buffer:
                type_buffer += " " + stripped
                type_brace_depth += stripped.count("{") - stripped.count("}")
                if type_brace_depth <= 0 and ("}" in stripped or stripped.endswith(";")):
                    typ = self._try_parse_type(type_buffer, pending_meta, pending_params, pending_param_names)
                    if typ is not None:
                        symbols.types.append(typ)
                    elif pending_meta:
                        symbols.diagnostics.append(f"第 {declaration_line} 行：不支持的类型声明，请提供 symbol_index。")
                    type_buffer = ""
                    pending_meta = {}
                    pending_params = {}
                    pending_param_names = {}
                    pending_continuation = None
                continue

            if _TYPE_DECLARATION_START_RE.match(stripped):
                declaration_line = line_number
                type_buffer = stripped
                type_brace_depth = stripped.count("{") - stripped.count("}")
                complete = (
                    "{" not in stripped and stripped.endswith(";")
                    or type_brace_depth <= 0 and "}" in stripped
                )
                if complete:
                    typ = self._try_parse_type(type_buffer, pending_meta, pending_params, pending_param_names)
                    if typ is not None:
                        symbols.types.append(typ)
                    elif pending_meta:
                        symbols.diagnostics.append(f"第 {declaration_line} 行：不支持的类型声明，请提供 symbol_index。")
                    type_buffer = ""
                    pending_meta = {}
                    pending_params = {}
                    pending_param_names = {}
                    pending_continuation = None
                continue

            # 预处理宏常量和 const 全局常量不进入普通声明缓冲区。
            define = _DEFINE_RE.match(line)
            if define and not (define.group(2) or "").lstrip().startswith("("):
                symbols.constants.append(LibraryConstant(
                    name=define.group(1), value=(define.group(2) or "").strip(),
                    description=pending_meta.get("description", ""), display_name=pending_meta.get("name", "")))
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                continue
            constant = _CONST_RE.match(line)
            if constant:
                symbols.constants.append(LibraryConstant(
                    name=constant.group(2), type=constant.group(1).strip(),
                    value=(constant.group(3) or "").strip(),
                    description=pending_meta.get("description", ""), display_name=pending_meta.get("name", "")))
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                continue

            # 收集元数据注释
            if stripped.startswith("// @"):
                pending_continuation = self._parse_metadata_line(
                    stripped,
                    pending_meta,
                    pending_params,
                    pending_param_names,
                )
                continue

            # clang-format 会将较长的元数据说明折为普通 // 注释；
            # 紧随元数据的普通注释仍属于上一条说明。
            if stripped.startswith("//") and pending_continuation is not None:
                continuation = stripped[2:].strip()
                if continuation:
                    target, key = pending_continuation
                    values = pending_params if target == "param" else pending_meta
                    values[key] = " ".join(part for part in (values.get(key, ""), continuation) if part)
                continue

            # 空行重置待处理元数据（元数据必须紧贴声明）
            if not stripped:
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                buffer = ""
                continue

            # 跳过非声明行
            if stripped.startswith(("#", "//", "/*", "*")):
                continue

            pending_continuation = None

            # 组件属性、方法和事件由组件接口解析器负责，不能重复识别为普通函数。
            if _COMPONENT_INTERFACE_RE.match(stripped):
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                buffer = ""
                continue

            # 累积多行声明
            if not buffer:
                declaration_line = line_number
            buffer = (buffer + " " + stripped).strip() if buffer else stripped
            if not buffer.endswith(";") and not _has_top_level_brace(buffer):
                continue

            # 尝试解析函数声明
            func = self._try_parse_function(
                buffer, pending_meta, pending_params, pending_param_names,
                namespace="::".join(namespace_stack),
            )
            if func is not None:
                symbols.functions.append(func)
                method_name = pending_meta.get("method", "").strip()
                if class_name and method_name:
                    # 类方法的第一个参数是隐式 this 显式化后的句柄，IDE 侧对象调用不再需要它。
                    class_methods.append(replace(
                        func,
                        display_name=method_name,
                        parameters=func.parameters[1:],
                    ))
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                buffer = ""
                continue

            # 尝试解析类型定义
            typ = self._try_parse_type(buffer, pending_meta, pending_params, pending_param_names)
            if typ is not None and namespace_stack:
                typ = replace(typ, name=f"{'::'.join(namespace_stack)}::{typ.name}")
            if typ is not None:
                symbols.types.append(typ)
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                pending_continuation = None
                buffer = ""
                continue

            if pending_meta or pending_params:
                symbols.diagnostics.append(f"第 {declaration_line} 行：无法解析带注解的声明，请提供 symbol_index。")
            pending_meta = {}
            pending_params = {}
            pending_param_names = {}
            buffer = ""

        if (buffer or type_buffer) and (pending_meta or pending_params):
            symbols.diagnostics.append(f"第 {declaration_line} 行：声明未结束或语法不受支持，请提供 symbol_index。")
        if class_name:
            symbols.classes.append(LibraryClass(
                name=class_name,
                handle=class_handle,
                methods=tuple(class_methods),
                source=class_source,
                description=f"类模块 {class_name}，共 {len(class_methods)} 个成员方法；声明来源 {class_source}",
            ))
        return symbols

    def parse_component_file(self, path: str | Path) -> tuple[LibraryComponent, ...]:
        """从组件头文件读取类、属性、方法和事件的中文接口名称。"""
        target = Path(path).resolve()
        stat = target.stat()
        return tuple(_parse_component_file_cached(str(target), stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size))

    def parse_component_text(self, text: str) -> tuple[LibraryComponent, ...]:
        """解析组件类及紧贴声明宏的属性、方法和事件元数据。"""
        result: list[LibraryComponent] = []
        component_key = ""
        is_base = False
        component_meta: dict[str, str] = {}
        component_dui_events: list[tuple[str, str, str]] = []
        class_buffer = ""
        class_name = ""
        base_classes: tuple[str, ...] = ()
        class_depth = 0
        interfaces: dict[str, list[LibraryComponentInterface]] = {
            "property": [],
            "method": [],
            "event": [],
        }
        interface_meta: dict[str, str] = {}
        interface_params: dict[str, str] = {}
        interface_param_names: dict[str, str] = {}

        def reset_component() -> None:
            nonlocal component_key, is_base, component_meta, component_dui_events
            nonlocal class_buffer, class_name, base_classes, class_depth, interfaces
            component_key = ""
            is_base = False
            component_meta = {}
            component_dui_events = []
            class_buffer = ""
            class_name = ""
            base_classes = ()
            class_depth = 0
            interfaces = {"property": [], "method": [], "event": []}

        def reset_interface_meta() -> None:
            nonlocal interface_meta, interface_params, interface_param_names
            interface_meta = {}
            interface_params = {}
            interface_param_names = {}

        def json_value(value: str, label: str) -> object:
            try:
                return json.loads(value)
            except json.JSONDecodeError as error:
                raise ValueError(f"组件 {component_key} 的 {label} 不是有效 JSON：{value}") from error

        def brace_delta(line: str) -> int:
            """统计代码花括号，忽略字符串和行注释中的字符。"""
            code = _strip_comment(line)
            code = re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "", code)
            return code.count("{") - code.count("}")

        def interface_parameters(keys: list[str]) -> tuple[LibraryComponentParameter, ...]:
            parameters: list[LibraryComponentParameter] = []
            for key in keys:
                key = key.strip()
                if not re.fullmatch(r"[A-Za-z_]\w*", key):
                    raise ValueError(f"组件 {component_key} 的接口参数 key 无效：{key}")
                parameters.append(LibraryComponentParameter(
                    name=interface_param_names.get(key, key),
                    type_name=interface_meta.get(f"param_type_{key}", "") or "文本型",
                    is_by_ref=interface_meta.get(f"param_by_ref_{key}", "").casefold()
                    in {"1", "true", "yes"},
                    is_array=interface_meta.get(f"param_array_{key}", "").casefold()
                    in {"1", "true", "yes"},
                    remark=interface_params.get(key, ""),
                    key=key,
                    is_optional=interface_meta.get(f"param_optional_{key}", "").casefold()
                    in {"1", "true", "yes"},
                ))
            return tuple(parameters)

        def append_interface(kind: str, arguments: str) -> None:
            parts = [part.strip() for part in arguments.split(",") if part.strip()]
            if not parts or not re.fullmatch(r"[A-Za-z_]\w*", parts[0]):
                raise ValueError(f"组件 {component_key} 的接口声明缺少有效 key：{arguments}")
            default_value: object = None
            has_default = False
            if kind == "property" and "default" in interface_meta:
                default_value = json_value(interface_meta["default"], "@default")
                has_default = True
            runtime_only = interface_meta.get("runtime_only", "").casefold() == "true"
            repeat_last = interface_meta.get("repeat_last_parameter", "").casefold() == "true"
            if runtime_only and (kind != "property" or has_default):
                raise ValueError(f"组件 {component_key} 的 @runtime_only 仅用于无设计初值的属性")
            if repeat_last and (kind != "method" or len(parts) < 2):
                raise ValueError(f"组件 {component_key} 的 @repeat_last_parameter 要求方法声明最少一个参数")
            parameters = interface_parameters(parts[1:]) if kind != "property" else ()
            if repeat_last and parameters[-1].is_optional:
                raise ValueError(f"组件 {component_key} 的可重复末参数必须为必填项")
            interfaces[kind].append(LibraryComponentInterface(
                key=parts[0],
                display_name=interface_meta.get("name", ""),
                description=interface_meta.get("description", ""),
                type_name=interface_meta.get("type", "") if kind == "property" else "",
                default_value=default_value,
                has_default=has_default,
                parameters=parameters,
                return_display_name=(
                    interface_meta.get("return_name", "") if kind == "method" else ""
                ),
                return_display_type=(
                    interface_meta.get("return_type", "") if kind != "property" else ""
                ),
                group_name=interface_meta.get("group", ""),
                runtime_only=runtime_only,
                repeat_last_parameter=repeat_last,
            ))
            reset_interface_meta()

        def append_component() -> None:
            width_text, _, height_text = component_meta.get("default_size", "120 32").partition(" ")
            try:
                width = int(width_text)
                height = int(height_text.strip())
            except ValueError as error:
                raise ValueError(f"组件 {component_key} 的 @default_size 必须包含两个整数") from error
            preview_class, _, preview_text = component_meta.get("preview", "").partition(" ")
            preview_placeholder = ""
            if preview_text.strip():
                parsed_placeholder = json_value(preview_text.strip(), "@preview 占位文本")
                if not isinstance(parsed_placeholder, str):
                    raise ValueError(f"组件 {component_key} 的 @preview 占位文本必须是字符串")
                preview_placeholder = parsed_placeholder
            default_text = json_value(component_meta.get("default_text", '""'), "@default_text")
            if not isinstance(default_text, str):
                raise TypeError(f"组件 {component_key} 的 @default_text 必须是字符串")
            result.append(LibraryComponent(
                key=component_key,
                display_name=component_meta.get("name", ""),
                description=component_meta.get("description", ""),
                class_name=class_name,
                name_prefix=component_meta.get("name_prefix", ""),
                default_text=default_text,
                default_width=width,
                default_height=height,
                preview_qt_class=preview_class,
                preview_placeholder=preview_placeholder,
                dui_create_mode=component_meta.get("dui_create", "xml"),
                dui_control=component_meta.get("dui_control", ""),
                dui_style=component_meta.get("dui_style", ""),
                dui_events=tuple(component_dui_events),
                win32_factory=component_meta.get("win32_factory", ""),
                properties=tuple(interfaces["property"]),
                methods=tuple(interfaces["method"]),
                events=tuple(interfaces["event"]),
                is_base=is_base,
                base_classes=base_classes,
                default_event=component_meta.get("default_event", ""),
            ))

        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("// @"):
                if class_name:
                    self._parse_metadata_line(
                        stripped,
                        interface_meta,
                        interface_params,
                        interface_param_names,
                    )
                else:
                    body = stripped[3:].strip()
                    match = re.match(r"@(\w+)\s*(.*)", body)
                    if not match:
                        continue
                    tag = match.group(1).casefold()
                    value = match.group(2).strip()
                    if tag in {"component", "component_base"}:
                        if component_key:
                            reset_component()
                        component_key = value
                        is_base = tag == "component_base"
                    elif component_key and tag == "dui_event":
                        parts = value.split()
                        if len(parts) == 3:
                            component_dui_events.append((parts[0], parts[1], parts[2]))
                    elif component_key:
                        component_meta[tag] = value
                continue

            if class_name:
                declaration = _COMPONENT_INTERFACE_RE.match(stripped)
                if declaration:
                    if not is_base and stripped.startswith("SU_WIN32_") != bool(component_meta.get("win32_factory")):
                        raise ValueError(f"组件 {component_key} 的接口宏与界面框架不匹配")
                    append_interface(declaration.group(1).casefold(), declaration.group(2))
                elif not stripped or (
                    not stripped.startswith("//")
                    and (interface_meta or interface_params or interface_param_names)
                ):
                    reset_interface_meta()
                class_depth += brace_delta(line)
                if class_depth <= 0:
                    append_component()
                    reset_component()
                    reset_interface_meta()
                continue

            if component_key and (class_buffer or re.search(r"\bclass\b", stripped)):
                class_buffer = f"{class_buffer} {stripped}".strip()
                match = _COMPONENT_CLASS_RE.search(class_buffer)
                if match and "{" in class_buffer:
                    class_name = match.group(1)
                    # 只读取显式 public 基类，运行时 C++ 基类仍交给编译器处理。
                    tail = class_buffer[match.end(1):].partition("{")[0]
                    base_classes = tuple(re.findall(r"\bpublic\s+(?:virtual\s+)?([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)", tail))
                    class_depth = brace_delta(class_buffer)
                    class_buffer = ""
                    if class_depth <= 0:
                        append_component()
                        reset_component()
                continue

            if not stripped and component_key:
                reset_component()
        if component_key:
            raise ValueError(f"组件 {component_key} 缺少完整的 class 声明")
        return tuple(result)

    def _parse_metadata_line(
        self,
        line: str,
        meta: dict[str, str],
        params: dict[str, str],
        param_names: dict[str, str],
    ) -> tuple[str, str] | None:
        """解析一行元数据注释，如 // @name xxx 或 // @param name desc。"""
        body = line[3:].strip()  # 去掉 "// "
        match = re.match(r"@(\w+)\s*(.*)", body)
        if not match:
            return None
        key = match.group(1).lower()
        value = match.group(2).strip()
        if key == "param":
            parts = value.split(None, 1)
            if parts:
                params[parts[0]] = parts[1] if len(parts) > 1 else ""
                return "param", parts[0]
        elif key in {"param_name", "parameter_name"}:
            parts = value.split(None, 1)
            if len(parts) == 2:
                param_names[parts[0]] = parts[1]
        elif key in {"param_type", "parameter_type"}:
            parts = value.split(None, 1)
            if len(parts) == 2:
                meta[f"param_type_{parts[0]}"] = parts[1]
        elif key in {
            "param_by_ref", "parameter_by_ref", "param_array", "parameter_array",
            "param_nullable", "parameter_nullable", "param_optional", "parameter_optional",
        }:
            parts = value.split(None, 1)
            if len(parts) == 2:
                if "by_ref" in key:
                    prefix = "param_by_ref"
                elif "nullable" in key:
                    prefix = "param_nullable"
                elif "optional" in key:
                    prefix = "param_optional"
                else:
                    prefix = "param_array"
                meta[f"{prefix}_{parts[0]}"] = parts[1]
        else:
            meta[key] = value
            if key in {"description", "remark"}:
                return "meta", key
        return None

    def _try_parse_function(self, text: str, meta: dict[str, str], params: dict[str, str], param_names: dict[str, str] | None = None,
                            namespace: str = "") -> LibraryFunction | None:
        """尝试将文本解析为函数声明。"""
        text = _strip_comment(text)
        if not text.endswith(";"):
            return None
        match = _FUNCTION_RE.match(text)
        if not match:
            return None
        return_type = (match.group(1) or "").strip()
        name = match.group(2)
        if namespace:
            name = f"{namespace}::{name}"
        param_text = match.group(3)
        # 跳过 main 等非库导出函数
        if name in {"main", "operator new", "operator delete"}:
            return None
        parameters = _parse_parameters(param_text)
        # 将元数据注释中的参数说明填入
        enriched = []
        param_names = param_names or {}
        for param in parameters:
            desc = params.get(param.name, "")
            metadata_by_ref = meta.get(f"param_by_ref_{param.name}", "").casefold()
            enriched.append(LibraryParameter(
                name=param.name, type=param.type, description=desc,
                display_name=param_names.get(param.name, ""),
                display_type=meta.get(f"param_type_{param.name}", ""),
                is_by_ref=param.is_by_ref or metadata_by_ref in {"1", "true", "yes"},
                is_array=param.is_array,
                is_nullable=meta.get(f"param_nullable_{param.name}", "").casefold()
                in {"1", "true", "yes"},
                default_value=param.default_value,
            ))
        return LibraryFunction(
            name=name,
            display_name=meta.get("name", ""),
            return_type=return_type or "无返回值",
            description=meta.get("description", ""),
            remark=meta.get("remark", ""),
            return_display_name=meta.get("return_name", ""),
            return_display_type=meta.get("return_type", ""),
            parameters=tuple(enriched),
        )

    def _try_parse_type(
        self, text: str, meta: dict[str, str], descriptions: dict[str, str], names: dict[str, str],
    ) -> LibraryType | None:
        """尝试将文本解析为类型定义（typedef 别名）。"""
        text = _strip_comment(text)
        body_match = _TYPEDEF_BODY_RE.match(text)
        if body_match:
            return LibraryType(
                name=body_match.group(3),
                kind=body_match.group(1),
                description=meta.get("description", ""),
                members=self._parse_type_members(body_match.group(2), meta, descriptions, names),
                display_name=meta.get("name", ""),
            )
        match = _TYPEDEF_RE.match(text)
        if match:
            return LibraryType(name=match.group(2), kind="typedef", description=meta.get("description", ""),
                               display_name=meta.get("name", ""))
        match = _USING_RE.match(text)
        if match:
            return LibraryType(
                name=match.group(1),
                kind="using",
                description=meta.get("description", ""),
                display_name=meta.get("name", ""),
            )
        match = _TYPE_START_RE.match(text)
        if match and match.group(2):
            body = text[text.find("{") + 1:text.rfind("}")] if "{" in text and "}" in text else ""
            return LibraryType(name=match.group(2), kind=match.group(1), description=meta.get("description", ""),
                               members=self._parse_type_members(body, meta, descriptions, names),
                               display_name=meta.get("name", ""))
        return None

    @staticmethod
    def _parse_type_members(
        body: str, meta: dict[str, str], descriptions: dict[str, str], names: dict[str, str],
    ) -> tuple[LibraryParameter, ...]:
        """解析简单公开数据成员，忽略方法、访问标签和复杂实现。"""
        members: list[LibraryParameter] = []
        for declaration in body.split(";"):
            cleaned = re.sub(
                r"^(?:(?:public|protected|private)\s*:\s*)+",
                "",
                declaration.strip().strip("{}"),
            )
            member = re.fullmatch(r"(.+?)\s+([A-Za-z_]\w*)(?:\s*\[[^]]*\])?(?:\s*=\s*(.+))?", cleaned)
            if member:
                name = member.group(2)
                members.append(LibraryParameter(
                    name=name, type=member.group(1).strip(), display_name=names.get(name, ""),
                    display_type=meta.get(f"param_type_{name}", ""), description=descriptions.get(name, ""),
                    default_value=member.group(3) or "",
                ))
        return tuple(members)


def _copy_symbol_set(symbols: LibrarySymbolSet) -> LibrarySymbolSet:
    """浅拷贝符号集合：列表新建、元素共享（均为 frozen dataclass）。"""
    return LibrarySymbolSet(
        functions=list(symbols.functions),
        classes=list(symbols.classes),
        types=list(symbols.types),
        constants=list(symbols.constants),
        diagnostics=list(symbols.diagnostics),
        categories=list(symbols.categories),
    )


@lru_cache(maxsize=128)
def _parse_header_file_cached(path: str, modified: int, changed: int, size: int) -> LibrarySymbolSet:
    """共享所有调用入口的文件状态缓存，诊断保留完整文件位置。"""
    del modified, changed, size
    result = HeaderParser().parse_text(Path(path).read_text(encoding="utf-8", errors="replace"))
    result.diagnostics = [f"{path}：{message}" for message in result.diagnostics]
    return result


@lru_cache(maxsize=128)
def _parse_component_file_cached(path: str, modified: int, changed: int, size: int) -> tuple[LibraryComponent, ...]:
    """组件与函数使用各自有限缓存，避免切换项目反复扫描。"""
    del modified, changed, size
    return HeaderParser().parse_component_text(Path(path).read_text(encoding="utf-8", errors="replace"))
