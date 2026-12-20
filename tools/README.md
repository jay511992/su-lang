# IDE 便携构建与调试工具

当前默认工具链为 `tools/llvm` 的 LLVM-MinGW UCRT（Clang/libc++/LLD）。
Win32 使用 `debuggers/x86/lldb-mi.exe`，x64 使用 `bin/lldb-mi.exe`；需要保留依赖 DLL 与许可证。
支持库重编：`.venv/Scripts/python.exe -B tools/build_llvm_libraries.py --toolchain tools/llvm`。
迁移范围与待清理的历史分支见 [LLVM 迁移验证](../docs/LLVM迁移验证.md)。工具链维护入口统一使用 LLVM。

## 基础组件支持库预览

使用 Python 3.14 虚拟环境执行 `.venv/Scripts/python.exe -B tools/build_win32_designer.py`。脚本读取内置 SDK 和控件清单，使用随项目提供的 LLVM-MinGW 编译 `tools/SuWin32Designer-v3.exe`。宿主只链接内置源码。宿主与场景协议变更后需要重新生成，二进制文件按工具目录规则不进入 Git。缺少宿主时画布回退到 Qt 示意预览。

## Agent 互联网 API 兼容探测

探测器仅发送合成消息，结果不保存 URL、模型名、提示词、响应正文、项目源码或密钥：

```powershell
$env:EIDE_AGENT_COMPAT_REMOTE_URL = "https://服务地址/v1"
$env:EIDE_AGENT_COMPAT_REMOTE_MODEL = "模型名"
$env:EIDE_AGENT_COMPAT_REMOTE_KEY = "独立测试密钥"
.venv\Scripts\python.exe -X utf8 tools\probe_agent_compatibility.py
```

也可显式传入 `--use-agent-settings` 读取当前 Agent 设置与 Windows 凭据。默认输出为
`docs/agent_compatibility_results.json`；确定性协议夹具位于 `tests/fixtures/agent_protocol_compatibility.json`。
该工具不安装、发现或启动本地推理服务，也不属于默认 pytest。

## 性能基准

在项目根目录使用已有 Python 3.14 虚拟环境执行：

```powershell
.venv\Scripts\python.exe -X utf8 tools\benchmark_performance.py --samples 3 --editor-lines 5000 --output docs/performance.json
.venv\Scripts\python.exe -X utf8 tools\benchmark_editing.py --output docs/performance_editing.json
```

第一组在独立进程分别测量工作区、欢迎页和 5,000 行编辑器；启用 `tracemalloc`，仅适合同配置趋势比较。
第二组覆盖提交、脏状态检查的不同位置、历史备份、保存、100 个类型、3,000 个候选、宽表达式和嵌套调用，
报告 P50/P95；计时与内存采样分开，P95 是小样本经验分位数。保存基准创建的临时项目会自动清理。

## 支持库校验

`audit_dui_reference.py` 从本地易语言参考文档比对 DUI 属性、方法和事件，默认参考目录为
`支持库/界面组件支持库`，共用属性取自同级的 `界面组件支持库-通用属性.txt`。可在项目根目录执行以下命令更新逐项对照。

```powershell
.venv\Scripts\python.exe -X utf8 tools\audit_dui_reference.py docs\界面组件参考接口逐项对照.md
```

`validate_support_library.py` 可在第三方 `.sulib` 导入 IDE 前检查清单、依赖版本范围、文件、符号索引、
目标平台、ABI、工具链和构建配置：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py lib\testlib\testlib.sulib --json
```

校验器会自动从组件邻近的 `modules` 目录、用户模块目录和 IDE 内置 `lib` 解析依赖。私有 SDK 或
尚未安装的依赖可重复传入 `--dependency-dir path\to\modules`；待校验清单始终优先于同 ID 已安装版本。

## 构建与发布

`build_e_packager.py --force` 用 LLVM 分别构建 x64 解包器与 Win32 属性工作进程。
`generate_release_manifest.py --require-tools` 记录 LLVM 来源、版本和工具摘要。
`probe_llvm_mingw.py` 为独立构建探针，结果见 `docs/llvm_mingw_probe_results.json`。
`verify_llvm_exports.py` 验证双架构四模板 CMake 编译链接与控制台/窗口缓存，
使用系统 CMake 和虚拟环境中的 Ninja；临时工程位于系统临时目录并自动回收。
`verify_llvm_exports.py --extended` 只跑双架构三库实际调用、模块打包与宿主链接运行，
以及 Release/RelWithDebInfo/MinSizeRel 退出码验证，避免重复执行窗口冷编。

便携打包：`tools/package_windows.ps1 -Output dist/sulang-ide`；
默认不复制工具链，`-IncludeToolchain` 会检查 LLVM 并复制工具依赖，排除退役工具包。
不得仅分发几个 EXE，须保留 LLVM 的 DLL、头文件、库和许可证。

