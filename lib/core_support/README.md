# 核心支持库

本支持库由 IDE 内置加载器读取 `.sulib` 清单和分类头文件。实现已编译为 **MSVC 预编译静态库**：项目只包含 `include/` 头文件并链接 `lib/core_support_x64.lib` 或 `lib/core_support_x86.lib`，不再把 `src/*.cpp` 加入项目编译，也不需要 DLL 或额外运行时。

`include/types.h` 会根据 `_M_X64` / `_M_IX86` 自动写入对应的 `#pragma comment(lib, ...)`，清单只负责把 `lib` 目录加入链接搜索路径。

## 静态库构建

```powershell
# x64
New-Item -ItemType Directory -Force obj64 | Out-Null
cl /nologo /c /utf-8 /W4 /permissive- /EHsc /std:c++17 /MT /O2 /DNDEBUG /Iinclude /DSULANG_CORE_SUPPORT=1 /DNOMINMAX /Foobj64\ src\*.cpp
lib.exe /nologo /OUT:lib\core_support_x64.lib obj64\*.obj

# x86：在 x86 MSVC 环境执行
New-Item -ItemType Directory -Force obj32 | Out-Null
cl /nologo /c /utf-8 /W4 /permissive- /EHsc /std:c++17 /MT /O2 /DNDEBUG /Iinclude /DSULANG_CORE_SUPPORT=1 /DNOMINMAX /Foobj32\ src\*.cpp
lib.exe /nologo /OUT:lib\core_support_x86.lib obj32\*.obj
```

- 静态库按 `/MT`（静态 CRT）编译，与 SuLang 直接 MSVC 构建保持一致；用 `/MD` 或 CMake 默认运行库链接时需改为 `MultiThreaded`，否则会报 `LNK2038`。
- `src/` 随库提交到版本库，避免实现丢失；`obj64/`、`obj32/` 及 `*.obj`、`*.pdb` 由 `.gitignore` 排除。
- 发布和校验只分发 `include/`、`lib/*.lib`、`core_support.sulib` 和本说明。

## C++ 直接调用

```cpp
#include "text.h"
#include <cstdio>

int main()
{
    std::printf("%d\n", CoreTextLength("中文AB"));
    return 0;
}
```

```powershell
cl /nologo /utf-8 /std:c++17 /EHsc /MT /Iinclude app.cpp /link /LIBPATH:lib ws2_32.lib iphlpapi.lib winmm.lib user32.lib shell32.lib gdi32.lib advapi32.lib ole32.lib oleaut32.lib uuid.lib
```

`types.h` 会自动链接 `core_support_x64.lib` / `core_support_x86.lib`，无需手动写出库文件名；系统库仍需按上面的链接参数提供。

## 分类规则

`capabilities` 声明了 `symbol_categories`。头文件使用英文文件名，清单中的 `header_categories` 将每个头文件映射到 IDE 显示的中文分类；当前分类与项目根目录“核心支持库”中的 17 个 TXT 文件一一对应。这样源码目录和 C++ include 始终符合跨平台命名习惯，同时不改变用户看到的分类名称。

## 接口原则

- 中文名称、参数说明和返回值说明写在函数或常量声明前的 `// @...` 元数据中。
- 英文 C++ 符号使用常规 `Core...` 命名，不再使用产品缩写 `Su` 前缀；内部辅助类型采用用途名称，避免与公开函数冲突。
- 文本统一使用 UTF-8 `std::string`；字节集使用 `std::vector<std::uint8_t>`；日期时间使用 `std::chrono::system_clock::time_point`。
- 失败语义优先使用明确的 `false`、`-1` 或标准异常，头文件说明中逐项注明。
- 裸内存指针读取命令已提供，但调用方须保证内存地址、长度和零终止文本有效；64 位进程须传完整指针值，不能沿用旧版 32 位整数截断地址。
- 原资料中依赖任意类型左值、多维数组、窗口对象、编译插件或未提供资源词典的命令不导出伪实现。各分类覆盖与缺项见项目文档 `docs/核心支持库文档核对.md`。

## 构建依赖

支持 Windows x86/x64，工具链为 MSVC，语言标准为 C++17 及以上。使用 `.sulib` 接入时，清单会声明 Windows 系统库及 COM 依赖。

## 验证

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py lib\core_support --compiler cl
.\.venv\Scripts\python.exe -m pytest -q tests/test_core_support_library.py -k distributed_library
```

已使用 x64 与 x86 两个架构的最小 SuLang 项目完成引用、构建和运行验证；项目只编译生成的源文件并链接静态库。
