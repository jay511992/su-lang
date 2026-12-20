# IDE 构建与调试环境

默认 Windows 托管工具链为 LLVM-MinGW UCRT（Clang、libc++、LLD）。
当前托管平台为 Win32/x64；不提供 ARM64 托管工具链。手动配置和生成源码不受此平台列表限制。

## 安装布局

工具包来源、版本和 SHA-256 见 [来源清单](../tools/llvm-toolchain.json)。

```text
tools/llvm/
  bin/x86_64-w64-mingw32-clang++.exe
  bin/i686-w64-mingw32-clang++.exe
  bin/ld.lld.exe
  bin/llvm-ar.exe
  bin/x86_64-w64-mingw32-windres.exe
  bin/i686-w64-mingw32-windres.exe
  bin/lldb-mi.exe
  debuggers/x86/lldb-mi.exe
```

保留完整工具包的依赖 DLL、资源、头文件、库与许可证。Win32 LLDB 使用 i686 宿主包，
不能只复制 x86 的 lldb-mi.exe，也不能用 x64 LLDB 代替进行源码断点调试。

## 项目配置与产物

“项目环境”保留自动工具链，选择 Win32 或 x64。工具路径运行时从 IDE 目录解析，
不将开发机绝对路径写入项目。工具 PATH 仅作用于子进程，不修改系统环境。
构建前通过环境页检查工具完整性；直接构建仅需 LLVM 工具包，CMake 或 Ninja 用于可选导出构建。

普通产物位于 `build/32/<配置>`、`build/64/<配置>`，Debug 与普通构建隔离。
Debug/RelWithDebInfo 使用 DWARF，调试段随二进制发布，无需 PDB。
最终发布前核对 PE 架构；三套内置二进制支持库统一使用 llvm-mingw ABI，
不能混用其他 ABI 的二进制归档，需用 `tools/build_llvm_libraries.py` 重编。

## 调试与导出

使用对应位数的 LLDB-MI，不是普通 lldb.exe。支持源码断点、暂停、单步、栈、变量与表达式；
MI 协议使用 UTF-8 和 LF。标准输出进入 IDE 输出管道，调试文本沿用相同输出流。
控制台交互输入仍需单独验证。

CMake 导出使用 Ninja/Clang 方言，DUI 导出使用 Clang 参数。
导出链路的完整构建验证与缓存性能仍是后续事项，不能视为已完成迁移验收。
更多证据与限制见 [LLVM 迁移验证](LLVM迁移验证.md)。



