"""从工程 DLL 声明生成 Windows 动态调用桥。"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import PureWindowsPath

from model.dll_commands import WININET_HANDLE_COMMANDS, WININET_HANDLE_PARAMETERS, DllCommand, DllParameter

# 易语言的浮点宽度与项目内部 C++ 表示不同，转换只发生在 DLL 边界。
_NATIVE_TYPES = {
    "字节型": "std::uint8_t", "短整数型": "std::int16_t", "整数型": "int", "长整数型": "long long",
    "小数型": "float", "双精度小数型": "double", "逻辑型": "BOOL", "文本型": "const char*",
    "无返回值": "void",
}
_SOURCE_TYPES = {**_NATIVE_TYPES, "小数型": "double", "双精度小数型": "long double", "逻辑型": "bool",
                 "文本型": "std::string", "字节集": "std::vector<std::uint8_t>"}
_WININET_PARAMETERS = {
    "internetgetconnectedstate": ("LPDWORD", "DWORD"),
    "internetopena": ("LPCSTR", "DWORD", "LPCSTR", "LPCSTR", "DWORD"),
    "internetopenw": ("LPCWSTR", "DWORD", "LPCWSTR", "LPCWSTR", "DWORD"),
    "internetopenurla": ("HINTERNET", "LPCSTR", "LPCSTR", "DWORD", "DWORD", "DWORD_PTR"),
    "internetopenurlw": ("HINTERNET", "LPCWSTR", "LPCWSTR", "DWORD", "DWORD", "DWORD_PTR"),
    "internetclosehandle": ("HINTERNET",),
}
_NATIVE_SIGNATURES = {
    "kernel32.dll": {
        "lstrlena": ("int", ("LPCSTR",)), "lstrlenw": ("int", ("LPCWSTR",)),
        "lstrcmpa": ("int", ("LPCSTR", "LPCSTR")), "lstrcmpw": ("int", ("LPCWSTR", "LPCWSTR")),
        "lstrcmpiw": ("int", ("LPCWSTR", "LPCWSTR")),
        "heapcreate": ("HANDLE", ("DWORD", "SIZE_T", "SIZE_T")), "heapdestroy": ("BOOL", ("HANDLE",)),
        "heapalloc": ("LPVOID", ("HANDLE", "DWORD", "SIZE_T")),
        "heapfree": ("BOOL", ("HANDLE", "DWORD", "LPVOID")), "getprocessheap": ("HANDLE", ()),
        "rtlmovememory": ("void", ("LPVOID", "LPCVOID", "SIZE_T")),
        "rtlzeromemory": ("void", ("LPVOID", "SIZE_T")),
        "multibytetowidechar": ("int", ("UINT", "DWORD", "LPCSTR", "int", "LPWSTR", "int")),
        "widechartomultibyte": ("int", ("UINT", "DWORD", "LPCWSTR", "int", "LPSTR", "int", "LPCSTR", "LPBOOL")),
    },
    "shlwapi.dll": {
        "strtointw": ("int", ("LPCWSTR",)), "strtointexw": ("BOOL", ("LPCWSTR", "DWORD", "int*")),
    },
}
_C_RUNTIME_PARAMETERS = {"_wtoi64": ("LPCWSTR",), "iswspace": ("wint_t",), "wcsncmp": ("LPCWSTR", "LPCWSTR", "std::size_t")}
_FORMAT_PARAMETERS = {"wsprintfa": ("LPSTR", "LPCSTR"), "wsprintfw": ("LPWSTR", "LPCWSTR")}
_ADDRESS_TYPES = {"HINTERNET", "HANDLE", "LPVOID", "LPCVOID", "LPSTR", "LPWSTR"}
_TEXT_POINTER_TYPES = {"LPCSTR", "LPCWSTR"}


def dll_bridge_name(command: DllCommand) -> str:
    digest = hashlib.sha256(command.name.casefold().encode("utf-8")).hexdigest()[:16]
    return f"::sulang::dll_bridge::command_{digest}"


def _native_parameter(parameter: DllParameter) -> str:
    if parameter.type_name == "文本型":
        return "char**" if parameter.by_ref else "const char**" if parameter.is_array else "const char*"
    if parameter.type_name == "字节集":
        return "std::uint8_t*"
    base = _NATIVE_TYPES[parameter.type_name]
    return f"{base}*" if parameter.by_ref or parameter.is_array else base


def _source_parameter(parameter: DllParameter) -> str:
    base = _SOURCE_TYPES[parameter.type_name]
    if parameter.is_array:
        base = f"std::vector<{base}>"
    if parameter.by_ref:
        return f"{base}&"
    if parameter.type_name == "字节集":
        return f"{base}"
    return f"const {base}&" if parameter.is_array or parameter.type_name in {"文本型", "字节集"} else base


def _parameter_argument(parameter: DllParameter, index: int, native: str) -> tuple[list[str], str, str]:
    arg = f"su_p{index}"
    tmp = f"su_native{index}"
    kind = parameter.type_name
    if native in _ADDRESS_TYPES:
        if kind in {"文本型", "字节集"} or parameter.is_array:
            return [], f"reinterpret_cast<{native}>(const_cast<void*>(static_cast<const void*>({arg}.data())))", ""
        return [], f"reinterpret_cast<{native}>(static_cast<std::uintptr_t>({arg}))", ""
    if native in _TEXT_POINTER_TYPES:
        if kind == "文本型" and native == "LPCSTR":
            return [], f"{arg}.c_str()", ""
        if kind == "文本型":
            return [], f"reinterpret_cast<LPCWSTR>({arg}.data())", ""
        if kind == "字节集":
            return [], f"reinterpret_cast<{native}>({arg}.data())", ""
        if kind == "通用型":
            return [], f"native_text<{native}>({arg})", ""
        return [], f"reinterpret_cast<{native}>(static_cast<std::uintptr_t>({arg}))", ""
    if native == "LPDWORD":
        return [f"DWORD {tmp} = static_cast<DWORD>({arg});"], f"&{tmp}", f"{arg} = static_cast<{_SOURCE_TYPES[kind]}>({tmp});"
    if native == "LPBOOL":
        if parameter.by_ref:
            return [f"BOOL {tmp} = static_cast<BOOL>({arg});"], f"&{tmp}", f"{arg} = static_cast<{_SOURCE_TYPES[kind]}>({tmp});"
        return [], f"reinterpret_cast<LPBOOL>(static_cast<std::uintptr_t>({arg}))", ""
    if kind == "文本型":
        if parameter.is_array:
            return [f"std::vector<const char*> {tmp};", f"{tmp}.reserve({arg}.size());",
                    f"for (const auto& value : {arg}) {tmp}.push_back(value.c_str());"], f"{tmp}.data()", ""
        if parameter.by_ref:
            return [f"char* {tmp} = {arg}.data();"], f"&{tmp}", f"{arg} = {tmp} ? std::string({tmp}) : std::string{{}};"
        return [], f"{arg}.c_str()", ""
    if kind == "字节集":
        return [], f"{arg}.data()", ""
    if parameter.is_array:
        if kind in {"逻辑型", "小数型", "双精度小数型"} or not parameter.by_ref:
            element_type = native.removesuffix("*")
            before = [f"std::vector<{element_type}> {tmp}({arg}.begin(), {arg}.end());"]
            after = f"{arg}.assign({tmp}.begin(), {tmp}.end());" if parameter.by_ref else ""
            return before, f"{tmp}.data()", after
        return [], f"{arg}.data()", ""
    if parameter.by_ref:
        source = _SOURCE_TYPES[kind]
        if native == f"{source}*":
            return [], f"&{arg}", ""
        base = native.removesuffix("*")
        return [f"{base} {tmp} = static_cast<{base}>({arg});"], f"&{tmp}", f"{arg} = static_cast<{source}>({tmp});"
    if native.endswith("*"):
        return [], f"reinterpret_cast<{native}>(static_cast<std::uintptr_t>({arg}))", ""
    return [], f"static_cast<{native}>({arg})", ""


def render_dll_bridges(
    commands: tuple[DllCommand, ...], quote: Callable[[str], str], diagnostics: list[str],
) -> list[str]:
    if not commands:
        return []
    lines = [
        "#if defined(_WIN32)", "#include <windows.h>", "#include <wininet.h>", "#include <cstdio>",
        "#include <cstdlib>", "#include <cwchar>", "#include <cwctype>", "#include <type_traits>",
        "namespace sulang::dll_bridge {", "",
        "inline FARPROC resolve(const wchar_t* library, const char* entry, const char* label, bool explicit_path) {",
        "    const DWORD search = LOAD_LIBRARY_SEARCH_APPLICATION_DIR | LOAD_LIBRARY_SEARCH_SYSTEM32;",
        "    const HMODULE module = ::LoadLibraryExW(library, nullptr, explicit_path ? 0 : search);",
        "    const auto address = module ? ::GetProcAddress(module, entry) : nullptr;",
        "    if (address) return address;",
        "    const DWORD error = ::GetLastError();",
        '    std::fwprintf(stderr, L"DLL load failed: %ls!%hs (Windows error %lu)\\n", library, label, error);',
        "    std::exit(EXIT_FAILURE);", "}", "",
    ]
    if any(item.wininet_export.endswith("w") for item in commands):
        lines.extend([
            "inline std::wstring utf8_to_wide(const std::string& value) {",
            "    const int size = ::MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), nullptr, 0);",
            "    std::wstring result(size, L'\\0');",
            "    if (size) ::MultiByteToWideChar(CP_UTF8, 0, value.data(), static_cast<int>(value.size()), result.data(), size);",
            "    return result;", "}", "",
        ])
    if any(parameter.type_name == "通用型" for command in commands for parameter in command.parameters):
        lines.extend([
            "template<class Pointer, class Value> inline Pointer native_text(const Value& value) {",
            "    if constexpr (std::is_integral_v<Value>)",
            "        return reinterpret_cast<Pointer>(static_cast<std::uintptr_t>(value));",
            "    else if constexpr (std::is_convertible_v<const Value&, const char*>)",
            "        return reinterpret_cast<Pointer>(static_cast<const char*>(value));",
            "    else return reinterpret_cast<Pointer>(value.data());",
            "}", "",
        ])
    emitted = set()
    for command in commands:
        if not command.function and not command.library:
            continue
        if not command.function or not command.library:
            diagnostics.append(f"DLL 命令 {command.name} 需要填写 DLL 库文件名及导出入口")
            continue
        key = command.name.casefold()
        if key in emitted:
            diagnostics.append(f"DLL 命令重名：{command.name}")
            continue
        emitted.add(key)
        _render_command(command, quote, diagnostics, lines)
    lines.extend(["}", "#endif", ""])
    return lines


def _render_command(command: DllCommand, quote: Callable[[str], str], diagnostics: list[str], lines: list[str]) -> None:
    export = command.wininet_export
    parameters = command.parameters
    library_path = PureWindowsPath(command.library)
    identity = library_path.name.casefold()
    if not library_path.suffix:
        identity += ".dll"
    native_parameters = _WININET_PARAMETERS.get(export)
    native_signature = _NATIVE_SIGNATURES.get(identity, {}).get(command.function.casefold())
    c_runtime_name = command.function.casefold() if identity in {"msvcrt.dll", "ucrtbase.dll"} else ""
    if c_runtime_name in _C_RUNTIME_PARAMETERS:
        native_parameters = _C_RUNTIME_PARAMETERS[c_runtime_name]
    format_parameters = _FORMAT_PARAMETERS.get(command.function.casefold()) if identity == "user32.dll" else None
    if format_parameters is not None and len(parameters) < len(format_parameters):
        diagnostics.append(f"DLL 命令 {command.name} 的格式化调用至少需要 {len(format_parameters)} 个参数")
        return
    trailing_arguments: list[str] = []
    if native_signature is not None:
        native_parameters = native_signature[1]
        # 部分易语言项目省略 WideCharToMultiByte 的两个空输出指针。
        if command.function.casefold() == "widechartomultibyte" and len(parameters) == 6:
            trailing_arguments = ["nullptr", "nullptr"]
    if native_parameters is not None and len(parameters) + len(trailing_arguments) != len(native_parameters):
        diagnostics.append(f"DLL 命令 {command.name} 的 {command.function} 声明需要 {len(native_parameters)} 个参数")
        return
    numeric = {"整数型", "长整数型"}
    if export in WININET_HANDLE_COMMANDS and command.return_type not in numeric:
        diagnostics.append(f"DLL 命令 {command.name} 的句柄返回类型需为整数型或长整数型")
        return
    if export in WININET_HANDLE_PARAMETERS and (parameters[0].type_name not in numeric or parameters[0].by_ref
                                                or parameters[0].is_array):
        diagnostics.append(f"DLL 命令 {command.name} 的句柄参数需为整数型或长整数型值")
        return
    if export == "internetgetconnectedstate" and (
        parameters[0].type_name != "整数型" or not parameters[0].by_ref or parameters[0].is_array
    ):
        diagnostics.append(f"DLL 命令 {command.name} 的第一个参数应为传址整数型")
        return
    unsupported = [item.type_name for index, item in enumerate(parameters)
                   if (item.type_name not in _SOURCE_TYPES and not (
                       item.type_name == "通用型" and native_parameters is not None
                       and native_parameters[index] in _TEXT_POINTER_TYPES and not item.is_array and not item.by_ref
                   ))
                   or item.type_name == "无返回值" or (item.is_array and item.type_name == "字节集")
                   or (item.is_array and item.by_ref and item.type_name == "文本型")]
    if command.return_type not in _NATIVE_TYPES or unsupported:
        diagnostics.append(f"DLL 命令 {command.name} 有不支持的 DLL 边界类型：{', '.join(unsupported) or command.return_type}")
        return
    if native_parameters is None:
        prefix = format_parameters or ()
        native_parameters = (*prefix, *(_native_parameter(item) for item in parameters[len(prefix):]))
    elif export and any(
        item.is_array or (item.by_ref and not (export == "internetgetconnectedstate" and index == 0))
        or (item.type_name not in numeric | {"字节型", "短整数型", "逻辑型"}
            and not (native in _TEXT_POINTER_TYPES and item.type_name == "文本型"))
        for index, (item, native) in enumerate(zip(parameters, native_parameters))
    ):
        diagnostics.append(f"DLL 命令 {command.name} 的参数类型与 {command.function} 不匹配")
        return
    elif any(item.is_array and native in _TEXT_POINTER_TYPES
             for item, native in zip(parameters, native_parameters)):
        diagnostics.append(f"DLL 命令 {command.name} 的文本指针参数不接受数组")
        return
    result_type = _SOURCE_TYPES[command.return_type]
    native_return = _NATIVE_TYPES[command.return_type]
    if export in WININET_HANDLE_COMMANDS:
        native_return = "HINTERNET"
    elif export in {"internetclosehandle", "internetgetconnectedstate"}:
        native_return = "BOOL"
    elif native_signature is not None:
        native_return = native_signature[0]
    elif format_parameters is not None:
        native_return = "int"
    symbol = dll_bridge_name(command).rsplit("::", 1)[-1]
    generic_indexes = [index for index, item in enumerate(parameters) if item.type_name == "通用型"]
    signature = ", ".join(
        f"const T{index}& su_p{index}" if index in generic_indexes else f"{_source_parameter(item)} su_p{index}"
        for index, item in enumerate(parameters)
    )
    explicit_path = library_path.is_absolute() or len(library_path.parts) > 1
    if explicit_path and not library_path.is_absolute():
        diagnostics.append(f"DLL 命令 {command.name} 的 DLL 路径请使用绝对路径或单独的文件名：{command.library}")
        return
    entry = command.function
    entry_argument = quote(entry)
    if entry[:1] in {"#", "@"} and entry[1:].isdigit():
        ordinal = int(entry[1:])
        if not 1 <= ordinal <= 65535:
            diagnostics.append(f"DLL 命令 {command.name} 的导出序号超出范围：{entry}")
            return
        entry_argument = f"MAKEINTRESOURCEA({ordinal})"
    if generic_indexes:
        lines.append(f"template<{', '.join(f'class T{index}' for index in generic_indexes)}>")
    lines.append(f"inline {result_type} {symbol}({signature}) {{")
    calling_convention = "__cdecl" if c_runtime_name or format_parameters else "WINAPI"
    native_signature_text = ", ".join((*format_parameters, "...")) if format_parameters else ", ".join(native_parameters)
    lines.extend([
        f"    using Entry = {native_return}({calling_convention}*)({native_signature_text});",
        (f"    static const auto entry = reinterpret_cast<Entry>(resolve(L{quote(command.library)}, "
         f"{entry_argument}, {quote(entry)}, {'true' if explicit_path else 'false'}));"),
    ])
    if export in WININET_HANDLE_COMMANDS and command.return_type == "整数型":
        lines.append('    static_assert(sizeof(void*) == sizeof(int), "WinINet return handle requires a 64-bit integer on x64");')
    if export in WININET_HANDLE_PARAMETERS and parameters[0].type_name == "整数型":
        lines.append('    static_assert(sizeof(void*) == sizeof(int), "WinINet handle parameter requires a 64-bit integer on x64");')
    arguments = []
    updates = []
    for index, (parameter, native) in enumerate(zip(parameters, native_parameters)):
        if export.endswith("w") and native == "LPCWSTR" and parameter.type_name == "文本型":
            converted = f"su_native{index}"
            before, argument, after = [f"const auto {converted} = utf8_to_wide(su_p{index});"], f"{converted}.c_str()", ""
        else:
            before, argument, after = _parameter_argument(parameter, index, native)
        lines.extend(f"    {line}" for line in before)
        arguments.append(argument)
        if after:
            updates.append(after)
    call = f"entry({', '.join([*arguments, *trailing_arguments])});"
    lines.append(f"    {call}" if result_type == "void" else f"    const auto result = {call}")
    lines.extend(f"    {line}" for line in updates)
    if native_return in _ADDRESS_TYPES and result_type != "void":
        lines.append(f"    return static_cast<{result_type}>(reinterpret_cast<std::uintptr_t>(result));")
    elif result_type == "std::string":
        lines.append("    return result ? std::string(result) : std::string{};")
    elif result_type != "void":
        lines.append(f"    return static_cast<{result_type}>(result);")
    lines.extend(["}", ""])
