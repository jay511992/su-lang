from __future__ import annotations

import re
from pathlib import Path

from modules.symbols import LibraryFunction, LibraryParameter, LibrarySymbolSet, LibraryType


# 匹配函数声明：返回类型 函数名(参数列表) ;
_FUNCTION_RE = re.compile(
    r"^\s*(?:extern\s+)?([\w:\*&]+[\s\*&]+?)?(\w+)\s*\(([^)]*)\)\s*;?\s*$"
)

# 匹配 typedef 类型别名
_TYPEDEF_RE = re.compile(r"^\s*typedef\s+(.+?)\s+(\w+)\s*;")

# 匹配 struct/enum 定义起始
_STRUCT_START_RE = re.compile(r"^\s*(?:typedef\s+)?(struct|enum)\s+(\w+)?\s*\{?")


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
        buffer = ""

        lines = text.splitlines()
        for line in lines:
            stripped = line.strip()

            # 收集元数据注释
            if stripped.startswith("// @"):
                self._parse_metadata_line(stripped, pending_meta, pending_params)
                continue

            # 空行重置待处理元数据（元数据必须紧贴声明）
            if not stripped:
                pending_meta = {}
                pending_params = {}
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
            func = self._try_parse_function(buffer, pending_meta, pending_params)
            if func is not None:
                symbols.functions.append(func)
                pending_meta = {}
                pending_params = {}
                buffer = ""
                continue

            # 尝试解析类型定义
            typ = self._try_parse_type(buffer)
            if typ is not None:
                symbols.types.append(typ)
                pending_meta = {}
                pending_params = {}
                buffer = ""
                continue

            buffer = ""

        return symbols

    def _parse_metadata_line(self, line: str, meta: dict[str, str], params: dict[str, str]) -> None:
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
        else:
            meta[key] = value

    def _try_parse_function(self, text: str, meta: dict[str, str], params: dict[str, str]) -> LibraryFunction | None:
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
        for param in parameters:
            desc = params.get(param.name, "")
            enriched.append(LibraryParameter(
                name=param.name, type=param.type, description=desc,
                is_by_ref=param.is_by_ref, is_array=param.is_array,
            ))
        return LibraryFunction(
            name=meta.get("name", name),
            return_type=return_type or "无返回值",
            description=meta.get("description", ""),
            remark=meta.get("remark", ""),
            parameters=tuple(enriched),
        )

    def _try_parse_type(self, text: str) -> LibraryType | None:
        """尝试将文本解析为类型定义（typedef 别名）。"""
        text = _strip_comment(text)
        match = _TYPEDEF_RE.match(text)
        if match:
            return LibraryType(name=match.group(2), kind="typedef", description="")
        match = _STRUCT_START_RE.match(text)
        if match and match.group(2):
            return LibraryType(name=match.group(2), kind=match.group(1), description="")
        return None
