# IDE 便携构建与调试工具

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

此目录用于随 SuLang IDE 保存普通 Windows 项目和窗口项目共用的 MSVC、MFC、Windows SDK 与 CDB。CMake、Ninja、GCC、GDB 不再随 IDE 内置发布；需要 MinGW/GCC 时在项目环境中手动指定外部工具路径。安装完成后，IDE 从自身目录解析 MSVC/CDB，不要求用户配置系统 PATH。

## 单独下载与只读检查

公开源码和默认便携目录不包含 `msvc`。用户按 [MSVC 工具链下载与配置](../docs/MSVC工具链下载与配置.md)
从维护者提供的夸克、百度或迅雷网盘单独下载，链接和提取码统一见上述说明；维护者提供的压缩包大小为 1.32 GB，SHA-256 已公布在上述说明和 README 下载区，实际包名仍待补充。
下载后按公布的 SHA-256 校验，再把完整目录放到 IDE 的 `tools/msvc`。
网盘安装后重启 IDE 并保持自动工具链，不需要再点击收集按钮。

```powershell
.venv\Scripts\python.exe tools\check_msvc_environment.py
```

只读检查不执行编译器，也不验证来源、授权或真实编译能力。发布网盘包前仍需核对微软各组件再分发许可。

本地 `tools/msvc` 已按实际支持范围精简为 **x64 + Win32(x86)**：删除 arm/arm64 工具与库、
Spectre 变体库、onecore/UWP/Store CRT、内核模式（km）SDK、XAML 编译器、调试器分发包，
以及重复的 `tools/msvc.zip`（需要时可重新下载网盘包）。目录从约 5.8 GB 降到约 2.26 GB，
`inspect_msvc_bundle` 仍判定完整，x64/Win32 均可正常编译。重新用“收集本机 MSVC/CDB 环境”
生成时会复制完整架构，如需保持精简需按上述清单再次清理。

已有微软官方安装环境的用户，可在 IDE 中打开“项目环境…”（Alt+Enter），进入“环境变量”页，点击“收集本机 MSVC/CDB 环境”。保持“使用 IDE 管理的工具链（推荐）”勾选即可。

源码运行时，也可以在项目根目录执行：

```powershell
.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

安装后的布局：

```text
tools/
  msvc/
    compiler/
      bin/HostX64/x64/cl.exe
      bin/HostX64/x86/cl.exe
      include/...
      lib/...
      atlmfc/include/...
      atlmfc/lib/...
    windows_sdk/
      bin/x64/rc.exe
      include/...
      lib/...
      redist/...
    debuggers/x64/cdb.exe
    redist/...
    licenses/...
    manifest.json
```

`tools/msvc` 由本机已安装且获许可的 Visual Studio、MFC、Windows SDK 和 Debugging Tools
收集，命令如下：

```powershell
.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

收集过程使用临时目录和完整性检查，失败时保留原环境。IDE 优先使用该便携环境构建 MFC 项目；
MFC 与 CRT 采用静态链接，Debug 的 PDB 与 EXE 一起发布。CDB 及依赖已保存在目录中，IDE 当前
Win32/x64 控制台、普通 C++ 和 MFC 项目使用对应位数的 CDB/PDB；手动配置的 MinGW 项目仍可使用 GDB/MI。

MSVC 目录需要保留完整 DLL、头文件、库文件、数据文件和许可证，不能仅复制 `.exe`。源码运行使用仓库根目录的 `tools`；打包运行使用 IDE 可执行程序旁的 `tools`。工具链独立分发时也必须核对许可并保留要求的材料，不能因为复制完整目录就认定有权公开分发。

便携目录由 `tools/package_windows.ps1` 生成，默认不要求或复制 MSVC，只复制维护脚本；用户另装工具链。
此目录仍需 Python 和 PySide6，不是单文件 IDE EXE。源码 ZIP 的 Git 归档命令见[开源发布准备](../docs/开源发布准备.md)。

```powershell
.\tools\package_windows.ps1 -Output dist\sulang-ide
```

仅在确认有权分发并明确需要包含工具链时传 `-IncludeToolchain`。该模式预检所需 MSVC/MFC、SDK 和 CDB，并复制 `tools` 下的解压工具，排除重复安装档 `tools/msvc.zip`。
输出目录不能放在 `tools` 内部，防止递归复制；不会覆盖无标记的用户目录。

当前 `tools/msvc` 约 4.87 GiB，包含 x64 与 Win32 编译库、SDK、调试器和再分发文件。发布前需
核对微软许可；收集脚本不会在 `manifest.json` 中保存开发机的绝对安装路径。

MSVC/CDB 版本来自本机已安装且获许可的 Visual Studio、Windows SDK 和 Debugging Tools；
收集脚本不保存本机绝对路径。CMake、Ninja、MinGW/GDB 如需使用，应由用户自行维护并在项目中配置。

当前随 IDE 不再下载第三方开源工具包：

| 组件 | 来源 | 说明 |
| --- | --- | --- |
| MSVC/MFC、Windows SDK、CDB | 本机已安装组件 | 由 `tools/collect_msvc_environment.py` 收集到 `tools/msvc` |

收集脚本使用临时目录和完整性检查，不修改系统 PATH、注册表或管理员目录。收集失败时保留现有完整环境。IDE 所在目录需要可写。

项目自己的配置和生成源码存放于项目内 `.sulang`，发布产物存放于项目根目录 `build/32/<配置>`、`build/64/<配置>` 或 `build/ARM64/<配置>`，不存放在这里。IDE 会核对 MSVC 目标和最终 PE 架构，避免目录名称与程序真实位数不一致。详细配置、兼容行为和排错见 [IDE 构建与调试环境](../docs/IDE环境说明.md)。

