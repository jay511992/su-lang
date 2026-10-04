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

`validate_support_library.py` 可在第三方 `.sulib` 导入 IDE 前检查清单、依赖版本范围、文件、符号索引、
目标平台、ABI、工具链和构建配置：

```powershell
.\.venv\Scripts\python.exe tools\validate_support_library.py lib\testlib\testlib.sulib --json
```

校验器会自动从组件邻近的 `modules` 目录、用户模块目录和 IDE 内置 `lib` 解析依赖。私有 SDK 或
尚未安装的依赖可重复传入 `--dependency-dir path\to\modules`；待校验清单始终优先于同 ID 已安装版本。

此目录用于随 SuLang IDE 保存 CMake、Ninja、GCC、GDB，以及窗口项目需要的 MSVC、MFC、Windows SDK 和 CDB。安装完成后，IDE 从自身目录解析工具，不要求用户配置系统 PATH。

在 IDE 中打开“项目环境…”（Alt+Enter），进入“环境变量”页，点击“安装 IDE 构建与调试环境”。保持“使用 IDE 管理的工具链（推荐）”勾选即可。下载、校验和解压进度会显示在对话框中；已安装且完整的包会跳过下载。

源码运行时，也可以在项目根目录执行：

```powershell
.venv\Scripts\python.exe -c "from compiler.environment import ide_tools_root; from compiler.toolchain_installer import install_toolchain; install_toolchain(ide_tools_root(), progress=print)"
```

安装后的布局：

```text
tools/
  cmake/
    bin/cmake.exe
    share/...
  ninja/
    ninja.exe
  mingw64/
    bin/g++.exe
    bin/gdb.exe
    include/...
    lib/...
    share/...
  msvc/
    compiler/
      bin/HostX64/x64/cl.exe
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
MFC 项目使用 CDB/PDB 调试，控制台和普通 C++ 项目继续使用 GDB/MI；两种后端由统一调试服务选择。

每个工具目录内还保存 `.sulang-package.json` 校验清单。请保留完整发行目录、DLL、头文件、库文件、数据文件和许可证，不能仅复制 `.exe`。源码运行使用仓库根目录的 `tools`；打包运行使用 IDE 可执行程序旁的 `tools`。发布 IDE 时，可将安装完成的整个 `tools` 一同打包，使用户离线直接使用；第三方组件的许可证和发行要求也应随包保留并遵守。

便携包由 `tools/package_windows.ps1` 生成。脚本会在复制前检查 CMake、Ninja、GCC、GDB、
MSVC、MFC、Windows SDK 资源编译器、CDB 和 MSVC 清单，并把整个 `tools` 目录复制到包内；
任何一个入口缺失都会中止打包。输出目录不能放在 `tools` 内部，防止复制时递归包含正在生成的包。

当前 `tools/msvc` 约 4.87 GiB，包含 x64 与 Win32 编译库、SDK、调试器和再分发文件。发布前需
核对微软许可；收集脚本不会在 `manifest.json` 中保存开发机的绝对安装路径。

当前固定版本来自以下官方发布资产，下载总量约 313.5 MiB：

| 组件 | 固定版本 | 官方来源 |
| --- | --- | --- |
| CMake | 4.4.3，Windows x86_64 | [Kitware/CMake v4.4.3](https://github.com/Kitware/CMake/releases/tag/v4.4.3) |
| Ninja | 1.13.2，Windows | [ninja-build/ninja v1.13.2](https://github.com/ninja-build/ninja/releases/tag/v1.13.2) |
| WinLibs GCC/GDB | GCC 16.2.0、MinGW-w64 UCRT 14.0.0、x86_64 POSIX SEH，r1，不含 LLVM | [brechtsanders/winlibs_mingw](https://github.com/brechtsanders/winlibs_mingw/releases/tag/16.2.0posix-14.0.0-ucrt-r1) |

安装器使用 HTTPS、固定 SHA256 和临时目录校验后安装，不修改系统 PATH、注册表或管理员目录。安装失败时可以重新点击安装按钮；现有完整包保留，损坏或缺失的包重新安装。IDE 所在目录需要可写，完整安装和解压期间需要预留足够磁盘空间。

项目自己的配置和生成源码存放于项目内 `.sulang`，编译产物存放于项目根目录 `build/32` 或 `build/64`，不存放在这里。详细配置、兼容行为和排错见 [IDE 构建与调试环境](../docs/IDE环境说明.md)。

