# 核心支持库

本支持库由 IDE 加载 `.sulib` 清单和分类头文件，链接 LLVM-MinGW 预编译静态库。
x64 产物为 `lib/llvm-mingw/x64/libcore_support.a`，Win32 产物位于对应的 `Win32` 目录。
项目只解析 `include/` 声明，不重复编译 `src/` 实现；系统链接库由清单声明。

## 静态库构建

在仓库根目录使用 Python 3.14 虚拟环境：

```powershell
.venv/Scripts/python.exe -B tools/build_llvm_libraries.py --toolchain tools/llvm
```

脚本同时重编两种架构及三套二进制支持库，全部成功后发布归档。
发布需包含头文件、架构对应的 `.a`、清单及许可材料；实现源码继续在仓库维护。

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
../../tools/llvm/bin/x86_64-w64-mingw32-clang++.exe -std=c++20 -static -Iinclude app.cpp lib/llvm-mingw/x64/libcore_support.a -lws2_32 -liphlpapi -lwinmm -luser32 -lshell32 -lgdi32 -ladvapi32 -lole32 -loleaut32 -luuid -o app.exe
```

直接调用时须显式链接对应架构的静态库和系统库。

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

支持 Windows x86/x64，工具链为 LLVM-MinGW，语言标准为 C++20。使用 `.sulib` 接入时，清单会声明 Windows 系统库及 COM 依赖。

## 验证

在项目根目录运行：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py lib\core_support --compiler tools/llvm/bin/x86_64-w64-mingw32-clang++.exe
.\.venv\Scripts\python.exe -m pytest -q tests/test_core_support_library.py -k distributed_library
```

已使用 x64 与 x86 两个架构的最小 SuLang 项目完成引用、构建和运行验证；项目只编译生成的源文件并链接静态库。
