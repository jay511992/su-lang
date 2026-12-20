# LLVM 工具链验证

## 工具与布局

默认 Windows 工具链为 LLVM-MinGW UCRT：Clang 23.1.8、libc++、LLD、compiler-rt、LLVM AR 与 LLDB-MI。
来源为 [llvm-mingw 20261215](https://github.com/mstorsjo/llvm-mingw/releases/tag/20261215)，
版本和下载摘要见 [工具链清单](../tools/llvm-toolchain.json)。

编译入口为 `tools/llvm/bin/{x86_64,i686}-w64-mingw32-clang++.exe`。
x64 调试使用 `tools/llvm/bin/lldb-mi.exe`，Win32 使用 `tools/llvm/debuggers/x86/lldb-mi.exe`；
各宿主必须保留依赖 DLL 和许可证。Windows 自带 UCRT 与系统 DLL 是目标平台依赖。

## 实现入口

- `compiler/environment.py`：托管工具路径、完整性检查和子进程环境。
- `compiler/llvm_mingw.py`：逐文件编译、归档和链接；窗口入口使用 Unicode 链接参数。
- `compiler/llvm_inputs.py`：工具和源码树签名。
- `debug/session.py`：MI 调试会话，使用 UTF-8/LF，兼容有符号十六进制字节转义。
- `tools/build_llvm_libraries.py`：三套支持库双架构重编，产物位于各库的 `lib/llvm-mingw/{x64,Win32}`。
- `tools/probe_llvm_mingw.py`：独立源码探针，结果见 `llvm_mingw_probe_results.json`。

支持库 ABI 为 `llvm-mingw`。二进制库须与目标架构及 ABI 匹配，不能直接混用其他工具链归档。

## 已有验证

四类模板（控制台、窗口、静态库、动态库）双架构构建通过。
三库联合调用、非法指针读取、双架构源码断点与局部变量通过。
设计宿主完成独立重编，标准输入 EOF 退出正常。170 项源码编译/归档探针通过。

清理阶段定向回归分组为 49 passed/5 skipped、51 passed、41 passed，
最终调试专项 52 passed；支持库五套清单、Ruff、定向 mypy 和差异检查通过。
曾执行 2028 项测试收集检查，无导入错误；未运行全量测试。
上述结果属于此前验证记录，下面单独记录后续构建出口验收。

## 待验与阻碍

- 解包器 x64 构建成功；Win32 的 `ComWrapperLibrary.cpp` 在 SEH 编译时产生未定义汇编标签，
  关闭优化或内联仍失败。保留异常保护和现有 Win32 产物，不将其标记为已迁移。
  构建脚本先暂存双架构输出，均成功后才发布。
- CMake/Ninja 的控制台、静态库、动态库及窗口模板均完成 x64/Win32 Release 配置和编译链接，共 8 项通过。
  后续补齐三套预编译支持库组合的双架构 CMake 构建与实际函数调用，模块模板 CMake 构建也通过。
  修复导出库目录未进入目标架构子目录的问题，架构由 CMAKE_SIZEOF_VOID_P 决定。
- 模块直接构建、清单打包及独立 C++ 宿主链接、加载、调用均在两种架构通过。
  生成清单使用 llvm-mingw ABI 和工具链约束，不再把含 C++ 类型的接口当作任意工具链可混用的归档。
- Release、RelWithDebInfo、MinSizeRel 三种配置双架构构建运行通过，启动子程序返回 37，进程退出码均为 37。
  本轮最终定向测试 13 项通过，Ruff、三个生产/工具模块 mypy 和差异检查通过，未运行全量测试。
  扩展验证命令：`.venv/Scripts/python.exe -B tools/verify_llvm_exports.py --extended`。
- LLVM 直接构建已接入逐对象依赖缓存。窗口项目冷编 36 个单元；无变化时复用 36 个，
  改标题后编译 1 个、复用 35 个。x64 单次冷编/无变化/修改为 42.833/1.532/4.580 秒，
  Win32 为 32.167/1.400/4.106 秒，仅是本机单样本，不作为跨机器性能保证。
  这些样本采集早于依赖完整标志修正，无变化仍执行链接；修正后无变化可直接复用整项目产物。
- 缓存专项 2 项、CLI 与注册隔离 6 项通过；定向 Ruff/mypy 通过。
  可重跑入口为 `tools/verify_llvm_exports.py`，需要 CMake 与虚拟环境中的 Ninja。
- 控制台交互输入、复杂外部模块接口和完整界面交互仍待专项回归；以上样例不代表所有项目都已验收。
- 只读确认退役工具目录和 lib 下旧 .lib 已不存在；迁移下载及 build/e-packager 中间产物仍保留。
  本轮中断构建留下 `tools/vendor/e-packager/.sulang-packager-gblomoew` 暂存目录，
  校验精确路径后的删除仍被策略拒绝，未绕过，需维护者手动清理。
