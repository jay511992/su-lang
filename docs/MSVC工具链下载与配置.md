# MSVC 工具链下载与配置

SuLang IDE 源码仓库和默认便携目录不附带 MSVC。只浏览源码、编辑项目或使用 AI 聊天不需要下载；
编译 Windows 程序、生成库和原生调试时才需要。工具链单独放在维护者网盘，由用户自行下载并配置。
IDE 当前不会自动下载或自动更新网盘工具链。

## 下载入口

| 网盘 | 下载链接 | 提取码 |
| --- | --- | --- |
| 夸克网盘 | [打开下载页](https://pan.quark.cn/s/c6db63445f6f) | 未提供，以分享页提示为准 |
| 百度网盘 | [打开下载页](https://pan.baidu.com/s/1dHFpTLukXQfI-QAHfFXpKQ?pwd=6mcd) | `6mcd`（链接已包含） |
| 迅雷云盘 | [打开下载页](https://pan.xunlei.com/s/VP7lzn-GgdpeRPecAGrOVPFYA1?pwd=yfqg) | `yfqg`（链接已包含） |

以上为维护者提供的分享入口，可选择可访问的网盘。当前尚未核验分享有效性、下载内容及三处文件是否一致。
此前分享的旧入口（百度提取码 `hq6n`、迅雷提取码 `23s6`）已停止使用，以本表为准。
提取码仅用于访问分享，不是文件校验值。维护者已提供压缩包大小和 SHA-256，见下表；下载后请校验，
不一致时停止使用。当前尚未独立下载核算，不能据此认定三个网盘的实际文件已经核验一致。
链接失效、要求未公布的提取码或包版本不明确时，请向维护者反馈，不要改用未知来源的转载包。

## 工具包信息

| 项目 | 内容 |
| --- | --- |
| 压缩包名称/格式 | 待维护者补充，以分享页实际文件名为准，不擅自推定格式或版本 |
| 压缩包大小 | 1.32 GB（维护者提供，非精确字节数） |
| 压缩包 SHA-256 | `9229a7b57ba1a1013c2617de708884c342b8a51b6e4ee019036b602058a11ed5`（维护者提供） |
| 解压后占用 | 当前开发机完整环境约 4.87 GiB，仅供预留空间参考 |
| 当前本地清单版本 | MSVC `14.29.30133`；Windows SDK `10.0.26100.0`；最终下载版本以包内 `manifest.json` 为准 |
| 目标平台 | Windows x64 主机，编译 Win32（x86）与 x64 目标；不含 ARM64 工具链承诺 |
| 许可与来源 | 发布前逐项核对 MSVC/MFC、SDK、CDB 的来源及再分发许可；保留许可文件 |

完整开发环境不等同于微软允许再分发的 CRT 运行库。放到网盘或由用户自行点击下载，
不会自动解决再分发授权问题；许可未确认前不要公开该压缩包。若不能合法分发，使用下文的微软官方安装方案。
本项目的开源许可证不授予微软组件使用权。

大小和校验值应对应同一个最终压缩文件；内容或压缩方式变化后必须重新生成 SHA-256，并同步更新
[README 下载区](../README.md#下载与安装-msvc-工具链)。不能把本页公布值用于未经核对的其他包。

## 用户安装步骤

1. 从维护者公布的链接下载完整压缩包，预留压缩包、解压目录及升级备份所需空间，不要使用未知转载包。
2. 在 PowerShell 校验下载文件，输出应与维护者公布值完全一致；不一致则停止解压使用：

   ```powershell
   Get-FileHash -LiteralPath 'D:\Downloads\实际下载文件名' -Algorithm SHA256
   ```

3. 关闭 IDE，将压缩包解压到一个新目录，再把其中完整的 `msvc` 文件夹放进 **IDE 所在目录的 `tools`**。
   源码运行指本仓库根目录；打包应用指 IDE 可执行程序旁。不要放入正在编写的用户项目目录，
   不要只复制 `cl.exe`/`cdb.exe`。已有工具链时先备份旧 `msvc`，不要将不同版本文件混合覆盖。
4. 对照下面目录，避免解压成 `tools/msvc/msvc` 或 `tools/msvc/工具链包名/msvc`：

   ```text
   IDE目录/
     app.py 或 IDE可执行程序
     tools/
       msvc/
         compiler/
           bin/HostX64/x86/cl.exe
           bin/HostX64/x64/cl.exe
           include/...
           lib/...
           atlmfc/include/afxwin.h
           atlmfc/lib/...
         windows_sdk/
           bin/x86/rc.exe
           bin/x64/rc.exe
           include/...
           lib/...
         debuggers/
           x86/cdb.exe、dbgeng.dll、breakin.exe 及其他完整依赖
           x64/cdb.exe、dbgeng.dll、breakin.exe 及其他完整依赖
         redist/...
         licenses/...
         manifest.json
   ```

5. 重启 IDE，打开“项目环境…”（Alt+Enter），保持“使用 IDE 管理的工具链（推荐）”。
   选择 Win32 或 x64；IDE 自动解析对应的编译器、SDK/MFC 库和 CDB，不需要修改系统 PATH。
   **网盘安装后不必点击“收集本机 MSVC/CDB 环境”**，该按钮用于下面的官方安装替代方案。
6. 新建最小控制台项目，选择 Debug、设置可执行语句断点，先构建再启动调试，核对输出中的目标平台、
   断点命中、调用表和变量。再切换 Release 重新构建，检查对应 `build/32/Release` 或 `build/64/Release` 产物。

源码环境还可在仓库根目录执行只读检查，不会启动编译器或修改系统设置：

```powershell
.\.venv\Scripts\python.exe tools\check_msvc_environment.py
```

检查通过仅表示目录结构和环境解析通过，不能替代真实编译/调试或文件来源安全检查。
`manifest.json` 中的版本也不是文件签名；压缩包 SHA-256 必须在下载后独立校验。

## 平台与配置

| 选项 | 含义 |
| --- | --- |
| Win32 | 生成 32 位程序，使用 `HostX64/x86` 编译器与 x86 CDB/库 |
| x64 | 生成 64 位程序，使用 `HostX64/x64` 编译器与 x64 CDB/库 |
| Debug | 开发调试；EXE 和独立 PDB 均需保留，PDB 不是嵌入 EXE |
| Release / MinSizeRel | 对外发布；启用优化/链接回收，不附调试符号 |
| RelWithDebInfo | 优化并保留独立 PDB，不保证所有局部变量和源语句都能逐一观察 |

IDE 的 Python 位数、Windows 位数和项目目标平台不是同一个概念。当前下载方案针对 x64 主机，
可生成两种目标位数，但不保证 IDE 在 32 位 Windows 上运行。
普通生成程序不需要向最终用户分发整套编译器；支持库声明的业务 DLL 等仍需按实际依赖随程序发布。

## 不使用网盘：微软官方安装与本机收集

通过 [Visual Studio 官方下载](https://visualstudio.microsoft.com/downloads/)安装并遵守所用版本许可，
选择 C++ 桌面开发、MSVC x86/x64、匹配的 ATL/MFC（含项目所需 Spectre 库）、Windows SDK；
通过 [Windows SDK](https://developer.microsoft.com/en-us/windows/downloads/windows-sdk/) 安装项补齐
Debugging Tools for Windows 的 x86/x64 CDB。

在 IDE“项目环境 → 环境变量”点击“收集本机 MSVC/CDB 环境”，或在源码环境执行：

```powershell
.\.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

收集到 `tools/msvc` 供本机使用；收集成功不代表获得公开再分发整个目录的许可。
手动选择外部工具路径也是高级替代方案，详见[IDE 环境说明](IDE环境说明.md)。

## 常见问题

| 现象 | 检查项 |
| --- | --- |
| 缺少 MSVC/工具链不完整 | 检查实际 IDE 的 `tools/msvc`，确认没有多套一层目录、未解压完整或只复制 EXE |
| 找不到 `afxwin.h` / MFC 库 | 完整复制 `compiler/atlmfc`；官方安装方案补齐匹配版本/架构的 MFC/Spectre 库 |
| 找不到 Windows 头文件/库/`rc.exe` | 检查 `windows_sdk` 的 include、lib、x86/x64 bin，不要混用版本 |
| 编译成功但调试无响应 | 使用 Debug；保留匹配 PDB 和生成源码，检查对应位数 CDB 及完整依赖 |
| Win32 实际变成 x64 | 选对目标平台，检查输出日志/PE 诊断，清理旧产物后按当前配置重建 |
| 更新工具后仍旧报错 | 关闭并重启 IDE，避免使用旧环境缓存；不要删除项目源码 |
| 安全软件报警 | 先停止使用，核验来源、SHA-256 和数字签名；不要关闭安全软件强行运行 |

## 维护者打包与发布

- 压缩包内部只放一个顶层 `msvc/`，不包含开发机路径、项目、账号配置、聊天、缓存或临时 EXE。
- 先验证 `tools/check_msvc_environment.py` 和 Win32/x64 最小构建/断点，再压缩完整目录。
- 压缩后生成 SHA-256，把包名、版本、大小、校验值和许可说明同步到上方工具包信息表，下载链接与提取码同步到下载入口表；
  校验值应另在仓库发布页公布，不只放在同一个网盘文件夹里。
- 源码 ZIP 使用[开源发布清单](开源发布准备.md)中的 `git archive`；默认 `package_windows.ps1` 不带工具链。
  不应把本机约 4.87 GiB 的 `tools/msvc` 推进 Git 或当作本项目开源代码。
