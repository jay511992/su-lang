from __future__ import annotations

import re
from pathlib import Path

from modules.symbols import LibraryConstant, LibraryFunction, LibraryParameter, LibrarySymbolSet, LibraryType


# 匹配函数声明：返回类型 函数名(参数列表) ;
_FUNCTION_RE = re.compile(
    r"^\s*(?:(?:extern\s+)(?:\"C\"\s*)?)?([\w:\s\*&<>]+?)\s+(~?\w+)\s*\(([^)]*)\)\s*;?\s*$"
)

# 匹配 typedef 类型别名
_TYPEDEF_RE = re.compile(r"^\s*typedef\s+(.+?)\s+(\w+)\s*;")

# 匹配 struct/enum 定义起始
_STRUCT_START_RE = re.compile(r"^\s*(?:typedef\s+)?(struct|enum)\s+(\w+)?\s*\{?")
_DEFINE_RE = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)(?:\s+(.*?))?\s*$")
_CONST_RE = re.compile(r"^\s*(?:extern\s+)?const\s+([\w:\s\*&<>]+?)\s+([A-Za-z_]\w*)\s*(?:=\s*(.*?))?\s*;\s*$")


def _strip_comment(line: str) -> str:
    """移除行内 C 注释（// ...）。"""
    index = line.find("//")
    if index >= 0:
        return line[:index].rstrip()
    return line.rstrip()


def _parse_parameters(param_text: str) -> tuple[LibraryParameter, ...]:
    """将参数列表文本解析为 LibraryParameter 元组。"""
    params: list[LibraryParameter] = []
    if not param_text.strip() or param_text.strip() == "void":
        return ()
    for raw in param_text.split(","):
        raw = raw.strip()
        if not raw:
            continue
        # 分离类型和参数名
        match = re.match(r"(.+?)\s+(\w+)\s*$", raw)
        if match:
            type_part = match.group(1).strip()
            name = match.group(2).strip()
        else:
            type_part = ""
            name = raw
        is_by_ref = "&" in type_part
        is_array = "[" in raw
        params.append(LibraryParameter(name=name, type=type_part, is_by_ref=is_by_ref, is_array=is_array))
    return tuple(params)


class HeaderParser:
    """解析 C/C++ 头文件，提取函数与类型声明及其元数据。"""

    def parse_file(self, path: str | Path) -> LibrarySymbolSet:
        """解析单个头文件并返回符号集合。"""
        text = Path(path).read_text(encoding="utf-8", errors="replace")
        return self.parse_text(text)

    def parse_text(self, text: str) -> LibrarySymbolSet:
        """解析头文件文本并返回符号集合。"""
        symbols = LibrarySymbolSet()
        pending_meta: dict[str, str] = {}
        pending_params: dict[str, str] = {}
        pending_param_names: dict[str, str] = {}
        buffer = ""
        type_buffer = ""

        lines = text.splitlines()
        for line in lines:
            stripped = line.strip()

            if type_buffer:
                type_buffer += " " + stripped
                if stripped.endswith("};") or stripped.endswith("}"):
                    typ = self._try_parse_type(type_buffer, pending_meta)
                    if typ is not None:
                        symbols.types.append(typ)
                    type_buffer = ""
                    pending_meta = {}
                    pending_params = {}
                    pending_param_names = {}
                continue

            if re.match(r"^(?:typedef\s+)?(?:struct|enum)\s+\w+\s*\{", stripped):
                type_buffer = stripped
                if stripped.endswith("};"):
                    typ = self._try_parse_type(type_buffer, pending_meta)
                    if typ is not None:
                        symbols.types.append(typ)
                    type_buffer = ""
                    pending_meta = {}
                    pending_params = {}
                    pending_param_names = {}
                continue

            # 预处理宏常量和 const 全局常量不进入普通声明缓冲区。
            define = _DEFINE_RE.match(line)
            if define and not (define.group(2) or "").lstrip().startswith("("):
                symbols.constants.append(LibraryConstant(
                    name=define.group(1), value=(define.group(2) or "").strip(),
                    description=pending_meta.get("description", ""), display_name=pending_meta.get("name", "")))
                pending_meta = {}
                pending_params = {}
                continue
            constant = _CONST_RE.match(line)
            if constant:
                symbols.constants.append(LibraryConstant(
                    name=constant.group(2), type=constant.group(1).strip(),
                    value=(constant.group(3) or "").strip(),
                    description=pending_meta.get("description", ""), display_name=pending_meta.get("name", "")))
                pending_meta = {}
                pending_params = {}
                continue

            # 收集元数据注释
            if stripped.startswith("// @"):
                self._parse_metadata_line(stripped, pending_meta, pending_params, pending_param_names)
                continue

            # 空行重置待处理元数据（元数据必须紧贴声明）
            if not stripped:
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                buffer = ""
                continue

            # 跳过非声明行
            if stripped.startswith(("#", "//", "/*", "*")):
                continue

            # 累积多行声明
            buffer = (buffer + " " + stripped).strip() if buffer else stripped
            if not buffer.endswith(";") and "{" not in buffer:
                continue

            # 尝试解析函数声明
            func = self._try_parse_function(buffer, pending_meta, pending_params, pending_param_names)
            if func is not None:
                symbols.functions.append(func)
                pending_meta = {}
                pending_params = {}
                pending_param_names = {}
                buffer = ""
                continue

            # 尝试解析类型定义
            typ = self._try_parse_type(buffer, pending_meta)
            if typ is not None:
                symbols.types.append(typ)
                pending_meta = {}
                pending_params = {}
                buffer = ""
                continue

            buffer = ""

        return symbols

    def _parse_metadata_line(self, line: str, meta: dict[str, str], params: dict[str, str], param_names: dict[str, str]) -> None:
        """解析一行元数据注释，如 // @name xxx 或 // @param name desc。"""
        body = line[3:].strip()  # 去掉 "// "
        match = re.match(r"@(\w+)\s*(.*)", body)
        if not match:
            return
        key = match.group(1).lower()
        value = match.group(2).strip()
        if key == "param":
            parts = value.split(None, 1)
            if parts:
                params[parts[0]] = parts[1] if len(parts) > 1 else ""
        elif key in {"param_name", "parameter_name"}:
            parts = value.split(None, 1)
            if len(parts) == 2:
                param_names[parts[0]] = parts[1]
        elif key in {"param_type", "parameter_type"}:
            parts = value.split(None, 1)
            if len(parts) == 2:
                meta[f"param_type_{parts[0]}"] = parts[1]
        else:
            meta[key] = value

    def _try_parse_function(self, text: str, meta: dict[str, str], params: dict[str, str], param_names: dict[str, str] | None = None) -> LibraryFunction | None:
        """尝试将文本解析为函数声明。"""
        text = _strip_comment(text)
        if not text.endswith(";"):
            return None
        match = _FUNCTION_RE.match(text)
        if not match:
            return None
        return_type = (match.group(1) or "").strip()
        name = match.group(2)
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
            enriched.append(LibraryParameter(
                name=param.name, type=param.type, description=desc,
                display_name=param_names.get(param.name, ""),
                display_type=meta.get(f"param_type_{param.name}", ""),
                is_by_ref=param.is_by_ref, is_array=param.is_array,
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

    def _try_parse_type(self, text: str, meta: dict[str, str] | None = None) -> LibraryType | None:
        """尝试将文本解析为类型定义（typedef 别名）。"""
        text = _strip_comment(text)
        match = _TYPEDEF_RE.match(text)
        if match:
            meta = meta or {}
            return LibraryType(name=match.group(2), kind="typedef", description=meta.get("description", ""),
                               display_name=meta.get("name", ""))
        match = _STRUCT_START_RE.match(text)
        if match and match.group(2):
            members: list[LibraryParameter] = []
            body = text[text.find("{") + 1:text.rfind("}")] if "{" in text and "}" in text else ""
            for declaration in body.split(";"):
                declaration = declaration.strip().strip("{}")
                member = re.match(r"(.+?)\s+([A-Za-z_]\w*)(?:\s*\[[^]]*\])?$", declaration)
                if member:
                    members.append(LibraryParameter(name=member.group(2), type=member.group(1).strip()))
            meta = meta or {}
            return LibraryType(name=match.group(2), kind=match.group(1), description=meta.get("description", ""),
                               members=tuple(members), display_name=meta.get("name", ""))
        return None
