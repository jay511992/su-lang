"""核心支持库文档契约、编译和运行回归。"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from compiler.build_manager import BuildManager
from compiler.cpp_generator import CppGenerator
from compiler.msvc_bundle import inspect_msvc_bundle
from model.ast import DataType, Statement, Variable
from model.build_configuration import BuildConfiguration
from model.project_templates import create_project
from modules.loader import ModuleRegistry
from modules.manifest import ModuleManifest
from modules.syntax_registry import build_syntax_registry

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = ROOT / "lib" / "core_support"
COMPILER = ROOT / "tools" / "mingw64" / "bin" / "g++.exe"


def _document_root() -> Path:
    """核心支持库文档已从仓库根目录归入 支持库/；兼容两种布局。"""
    nested = ROOT / "支持库" / "核心支持库"
    return nested if nested.is_dir() else ROOT / "核心支持库"


def _reference_functions():
    """以 GBK 文档的调用格式和方括号为准读取参数契约。"""
    root = _document_root()
    # 文档目录现按 功能函数/常量/数据类型/类模块 分子目录，函数契约在 功能函数/ 下。
    nested = root / "功能函数"
    documents = sorted((nested if nested.is_dir() else root).glob("*.txt"))
    for document in documents:
        text = document.read_text(encoding="gbk")
        for match in re.finditer(r"调用格式：[^\n]+", text):
            signature = match.group(0)
            name_match = re.search(r"\s([\u4e00-\u9fff][^\s（]*)\s+（", signature)
            if name_match is None:
                continue
            argument_text = signature.split("（", 1)[1].rsplit("）", 1)[0]
            argument_text = re.sub(r"[，,]\s*(?:\.\.\.|…)(?=\s*$)", "", argument_text)
            arguments = [] if argument_text.strip() in {"", "无"} else re.split(r"[，,]", argument_text)
            yield document.stem, name_match.group(1), len(arguments), tuple(
                index for index, argument in enumerate(arguments, 1) if "［" in argument
            )


def _minimum_arguments(function) -> int:
    return sum(not parameter.default_value for parameter in function.parameters)


def test_reference_parameter_contract():
    """有对应公开接口的命令须支持文档中可编译的参数数量。"""
    symbols = ModuleManifest.load(LIBRARY / "core_support.sulib").parse_symbols()
    assert not symbols.diagnostics
    by_name = {}
    for function in symbols.functions:
        by_name.setdefault(function.display_name, []).append(function)
    # 这些原命令依赖输出变量、窗口对象或可变参数列表，支持库只实现其中的可用签名。
    reduced_interfaces = {"运行控制台程序", "同步播放MP3", "取命令行", "信息框", "输入框"}
    matched = 0
    for category, name, count, optional in _reference_functions():
        overloads = by_name.get(name)
        if not overloads or name in reduced_interfaces:
            continue
        matched += 1
        assert any(
            len(function.parameters) == count
            or (name == "数值到格式文本" and len(function.parameters) == count - 1)
            for function in overloads
        ), (category, name, count)
        required = count - len(optional)
        if optional and optional[-1] == count:
            assert min(_minimum_arguments(function) for function in overloads) <= required, (category, name, optional)
        elif optional:
            assert any(len(function.parameters) == required for function in overloads), (category, name, optional)
    assert matched >= 150


def test_all_documented_binary_commands_are_exported():
    """字节集分类的 19 个命令必须全部进入支持库解析结果。"""
    symbols = ModuleManifest.load(LIBRARY / "core_support.sulib").parse_symbols()
    names = {item.display_name for item in symbols.functions if item.category == "字节集操作"}
    reference = {name for category, name, _count, _optional in _reference_functions() if category == "字节集操作"}
    assert reference <= names


def test_documented_pointer_text_and_window_color_are_exported():
    symbols = ModuleManifest.load(LIBRARY / "core_support.sulib").parse_symbols()
    names = {item.display_name for item in symbols.functions}
    assert {
        "指针到文本", "取默认底色", "置现行时间", "插入字节集", "插入文本",
        "插入文本行", "删除数据", "寻找文件",
        "取文本注册项", "取数值注册项", "取字节集注册项", "写注册项", "删除注册项", "注册项是否存在",
        "取运行时数据类型",
        "锁住文件", "解锁文件",
    } <= names


@pytest.mark.skipif(not inspect_msvc_bundle(ROOT / "tools" / "msvc")["ready"], reason="需要托管 MSVC")
@pytest.mark.parametrize("platform", ["Win32", "x64"])
def test_core_classes_link_using_only_distributed_library(platform, tmp_path):
    """通过正常 IDE 构建入口验证核心类声明和新命令只链接预编译库。"""
    manifest = ModuleManifest.load(LIBRARY / "core_support.sulib")
    assert not manifest.sources
    program = create_project("console", name="CoreSupport")
    program.module_references = [manifest.to_reference()]
    routine = next(program.all_subroutines())
    routine.variables = [
        Variable(name="值", type=DataType("变体型", "变体型", True)),
        Variable(name="组件", type=DataType("对象", "对象", True)),
        Variable(name="输出值", type=DataType("通用型")),
    ]
    routine.statements = [Statement(text=text) for text in (
        "打印输出 (值.取数值 ())", "打印输出 (组件.是否为空 ())", "返回 ()",
        # 编译该调用，自动回归期间无需等待用户关闭输入框。
        '输入框 ("", "", "", 输出值)',
    )]
    result = BuildManager().build(program, tmp_path, BuildConfiguration(name="Debug", platform=platform))
    assert result.success, result.output
    assert result.output_path is not None
    assert subprocess.check_output([str(result.output_path)], cwd=tmp_path, timeout=10).splitlines() == [b"0", b"1"]


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装随附 MinGW 编译器")
def test_new_binary_functions_translate_from_e_code(tmp_path):
    """易代码名称应映射到真实 C++ 符号，返回值可被后续命令消费。"""
    program = create_project("console", name="字节集易代码调用")
    program.module_references = [ModuleManifest.load(LIBRARY / "core_support.sulib").to_reference()]
    startup = program.assemblies[0].subroutines[0]
    startup.statements = [
        Statement(text='打印输出（取字节集长度（到字节集（“AB”）））'),
        Statement(text='打印输出（取运行时数据类型（3））'),
        Statement(text='打印输出（取字节集长度（字节集替换（到字节集（“AB”）， 2， 1， 到字节集（“C”））））'),
    ]
    generated = CppGenerator().generate(program, project_root=tmp_path)
    assert not generated.diagnostics
    source = next(item.content for item in generated.files if item.relative_path.endswith(".cpp"))
    assert 'CoreBinaryLength(CoreToBinary("AB"))' in source
    assert 'CoreRuntimeDataType(3)' in source
    source_path = tmp_path / "binary_e_code.cpp"
    source_path.write_text(source, encoding="utf-8")
    output = tmp_path / "binary_e_code.exe"
    sources = sorted((LIBRARY / "src").glob("*.cpp"))
    command = [
        str(COMPILER), "-std=c++20", "-O0", "-static", "-static-libgcc", "-static-libstdc++",
        "-DNOMINMAX", "-I", str(LIBRARY / "include"), str(source_path),
        *(str(path) for path in sources), "-o", str(output), "-lws2_32", "-liphlpapi", "-lwinmm",
        "-luser32", "-lshell32", "-lgdi32", "-lole32", "-loleaut32", "-luuid",
    ]
    built = subprocess.run(command, cwd=tmp_path, capture_output=True, check=False)
    assert built.returncode == 0, built.stderr.decode("utf-8", errors="replace")[:4000]
    executed = subprocess.run([str(output)], cwd=tmp_path, capture_output=True, check=False)
    assert executed.returncode == 0, executed.stderr.decode("utf-8", errors="replace")
    assert executed.stdout.decode("utf-8", errors="replace").splitlines() == ["2", "3", "2"]


def test_support_completion_uses_shortest_valid_call():
    """带默认参数或简写重载的补全只插入必填参数槽。"""
    manifest = ModuleManifest.load(LIBRARY / "core_support.sulib")
    modules = ModuleRegistry()
    modules.register(manifest)
    registry = build_syntax_registry(modules)
    entries = {entry.name: entry for entry in registry.entries["library_function"]}
    assert entries["寻找文本"].completion_text == "寻找文本 (, )"
    assert entries["数值到格式文本"].completion_text == "数值到格式文本 ()"
    assert entries["子文本替换"].completion_text == "子文本替换 (, )"


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装随附 MinGW 编译器")
def test_core_support_compiles_and_runs(tmp_path):
    """编译全部实现，并验证默认参数、重载和文件接口的实际行为。"""
    source = tmp_path / "core_support_smoke.cpp"
    source.write_text(
        r'''#include "bytes.h"
#include "datetime.h"
#include "disk.h"
#include "file.h"
#include "numeric.h"
#include "system.h"
#include "text.h"
#include <cassert>
#include <any>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <string>
#include <vector>

int main() {
    assert(CoreFindText("abcabc", "bc") == 2);
    assert(CoreFindTextReverse("abcabc", "bc") == 5);
    assert(CoreReplaceSubstring("aXa", "a") == "X");
    assert(CoreReplaceSubstring("aa", "a", "b") == "bb");
    assert(CoreFormatNumber(12.5L) == "12.5");
    assert(CoreTimeToText(CoreMakeTime(2024)).substr(0, 4) == "2024");
    assert(CoreFindBinaryReverse({1, 2, 1}, {1}) == 3);
    assert(CoreFindBinaryReverse({1, 2}, {}) == 3);
    assert(CoreSplitBinary({}).empty());
    assert((CoreToBinary(std::string("AB")) == sulang::core::ByteArray{65, 66}));
    assert((CoreToBinary(std::vector<std::int16_t>{12, 34}).size() == 4));
    const auto encoded = CoreToBinary(std::int32_t{123456});
    assert(std::any_cast<std::uint8_t>(CoreGetBinaryElement({255}, 1)) == 255);
    assert(std::any_cast<std::int16_t>(CoreGetBinaryElement(CoreToBinary(std::int16_t{-12}), 2)) == -12);
    assert(std::any_cast<std::int32_t>(CoreGetBinaryElement(encoded, 3)) == 123456);
    assert(std::any_cast<std::int64_t>(CoreGetBinaryElement(CoreToBinary(std::int64_t{123456789}), 4)) == 123456789);
    assert(std::any_cast<float>(CoreGetBinaryElement(CoreToBinary(1.25f), 5)) == 1.25f);
    assert(std::any_cast<double>(CoreGetBinaryElement(CoreToBinary(2.5), 6)) == 2.5);
    const auto now_seconds = sulang::core::DateTime(std::chrono::seconds{123456});
    assert(std::any_cast<sulang::core::DateTime>(CoreGetBinaryElement(CoreToBinary(now_seconds), 8)) == now_seconds);
    assert(std::any_cast<std::int32_t>(CoreGetBinaryElement({0, 1, 2, 3, 4}, 3, 2)) != 0);
    assert(std::any_cast<std::string>(CoreGetBinaryElement({65, 66, 0, 67}, 10)) == "AB");
    assert(std::any_cast<bool>(CoreGetBinaryElement({1}, 7)));
    bool invalid_type = false;
    try { CoreGetBinaryElement(encoded, 99); } catch (const std::invalid_argument&) { invalid_type = true; }
    assert(invalid_type);
    std::int32_t number = 123456;
    float small = 1.25f;
    double precise = 3.5;
    const auto address = reinterpret_cast<std::uintptr_t>(&number);
    assert(CorePointerToInt32(address) == number);
    assert(CorePointerToFloat(reinterpret_cast<std::uintptr_t>(&small)) == small);
    assert(CorePointerToDouble(reinterpret_cast<std::uintptr_t>(&precise)) == precise);
    assert(CorePointerToBinary(address, 4) == encoded);
    assert(std::any_cast<std::uintptr_t>(CoreGetBinaryElement(CoreToBinary(address), 9)) == address);
    assert(CorePointerToBinary(0, 0).empty());
    bool out_of_range = false;
    try { CoreGetBinaryElement({1}, 3); } catch (const std::out_of_range&) { out_of_range = true; }
    assert(out_of_range);
    const char* text_address = "abc";
    assert(CorePointerToText(reinterpret_cast<std::uintptr_t>(text_address)) == "abc");
    assert(CoreDefaultBackgroundColor() >= 0);
    assert(CoreRuntimeDataType(std::int32_t{42}) == 3);
    assert(CoreRuntimeDataType(std::string("ok")) == 10);
    const std::string registry_path = "Software\\SuLangCoreSupportTest\\Item";
    const std::string registry_key = "Software\\SuLangCoreSupportTest";
    assert(CoreWriteRegistry(3, registry_path, std::string("ok")));
    assert(CoreRegistryExists(3, registry_path));
    assert(CoreReadRegistryText(3, registry_path) == "ok");
    assert(CoreWriteRegistry(3, registry_path, std::int32_t{42}));
    assert(CoreReadRegistryNumber(3, registry_path) == 42);
    assert(CoreWriteRegistry(3, registry_path, sulang::core::ByteArray{1, 2, 3}));
    assert((CoreReadRegistryBinary(3, registry_path) == sulang::core::ByteArray{1, 2, 3}));
    assert(CoreDeleteRegistry(3, registry_path));
    assert(!CoreRegistryExists(3, registry_path));
    assert(CoreRegistryExists(3, registry_key));
    assert(CoreDeleteRegistry(3, registry_key));
    const std::string path = "core_support_smoke.txt";
    const auto handle = CoreOpenFile(path, 4);
    assert(handle > 0);
    assert(CoreWriteText(handle, "abc"));
    assert(CoreSeekFile(handle, 0));
    CoreCloseFile(handle);
    const auto readable = CoreOpenFile(path);
    assert(readable > 0);
    assert(CoreReadText(readable) == "abc");
    CoreCloseFile(readable);
    assert(CoreWriteIni((std::filesystem::current_path() / "core_support_smoke.ini").string(), "section", "key", "value"));
    assert(CoreWriteIni((std::filesystem::current_path() / "core_support_smoke.ini").string(), "section", "key"));
    const auto edit = CoreOpenFile("core_support_edit.txt", 4);
    assert(edit > 0);
    assert(CoreWriteText(edit, "ABCDE"));
    CoreCloseFile(edit);
    const auto edit_rw = CoreOpenFile("core_support_edit.txt", 3);
    assert(edit_rw > 0);
    assert(CoreLockFile(edit_rw, 0, 2));
    assert(CoreUnlockFile(edit_rw, 0, 2));
    assert(CoreSeekFile(edit_rw, 2));
    assert(CoreInsertText(edit_rw, "xy"));
    assert(CoreSeekFile(edit_rw, 0));
    assert(CoreReadText(edit_rw) == "ABxyCDE");
    assert(CoreSeekFile(edit_rw, 2));
    assert(CoreDeleteFileData(edit_rw, 2));
    assert(CoreSeekFile(edit_rw, 0));
    assert(CoreReadText(edit_rw) == "ABCDE");
    CoreCloseFile(edit_rw);
    const auto found_file = CoreFindFile("core_support_smoke.t?t");
    assert(found_file == "core_support_smoke.txt");
    return 0;
}
''',
        encoding="utf-8",
    )
    output = tmp_path / "core_support_smoke.exe"
    sources = sorted((LIBRARY / "src").glob("*.cpp"))
    command = [
        str(COMPILER), "-std=c++20", "-O0", "-static", "-static-libgcc", "-static-libstdc++", "-DNOMINMAX",
        "-I", str(LIBRARY / "include"), str(source),
        *(str(path) for path in sources),
        "-o", str(output), "-lws2_32", "-liphlpapi", "-lwinmm",
        "-luser32", "-lshell32", "-lgdi32", "-lole32", "-loleaut32", "-luuid",
    ]
    built = subprocess.run(command, cwd=tmp_path, capture_output=True, check=False)
    assert built.returncode == 0, built.stderr.decode("utf-8", errors="replace")[:4000]
    executed = subprocess.run([str(output)], cwd=tmp_path, capture_output=True, check=False)
    assert executed.returncode == 0, executed.stderr.decode("utf-8", errors="replace")


@pytest.mark.skipif(not COMPILER.is_file(), reason="未安装随附 MinGW 编译器")
def test_e_code_calls_core_support_and_returns_values(tmp_path):
    """通过易代码调用链路验证支持库名称、默认参数和实际返回值。"""
    program = create_project("console", name="核心支持库易代码调用测试")
    program.module_references = [ModuleManifest.load(LIBRARY / "core_support.sulib").to_reference()]
    startup = program.assemblies[0].subroutines[0]
    startup.statements = [
        Statement(text='打印输出（寻找文本（“abcabc”， “bc”））'),
        Statement(text='打印输出（倒找文本（“abcabc”， “bc”））'),
        Statement(text='打印输出（子文本替换（“aXa”， “a”））'),
        Statement(text='打印输出（数值到格式文本（12.5））'),
        Statement(text='打印输出（时间到文本（指定时间（2024）））'),
    ]
    generated = CppGenerator().generate(program, project_root=tmp_path)
    assert not generated.diagnostics
    source = next(item.content for item in generated.files if item.relative_path.endswith(".cpp"))
    source_path = tmp_path / "e_code_calls.cpp"
    source_path.write_text(source, encoding="utf-8")
    output = tmp_path / "e_code_calls.exe"
    sources = sorted((LIBRARY / "src").glob("*.cpp"))
    command = [
        str(COMPILER), "-std=c++20", "-O0", "-static", "-static-libgcc", "-static-libstdc++",
        "-DNOMINMAX", "-I", str(LIBRARY / "include"), str(source_path),
        *(str(path) for path in sources), "-o", str(output), "-lws2_32", "-liphlpapi", "-lwinmm",
        "-luser32", "-lshell32", "-lgdi32", "-lole32", "-loleaut32", "-luuid",
    ]
    built = subprocess.run(command, cwd=tmp_path, capture_output=True, check=False)
    assert built.returncode == 0, built.stderr.decode("utf-8", errors="replace")[:4000]
    executed = subprocess.run([str(output)], cwd=tmp_path, capture_output=True, check=False)
    assert executed.returncode == 0, executed.stderr.decode("utf-8", errors="replace")
    assert executed.stdout.decode("utf-8", errors="replace").splitlines() == ["2", "5", "X", "12.5", "2024-01-01 00:00:00"]
