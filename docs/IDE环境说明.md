# IDE 构建与调试环境

SuLang 将公共工具保存在 IDE 旁的 `tools`，将每个项目的生成文件保存在项目内 `.sulang`。新项目默认启用 IDE 管理的工具链；环境安装完成后，无需逐项填写 CMake、编译器、调试器和启动程序路径。

## 首次使用

1. 打开“项目环境…”（Alt+Enter），在“环境变量”页点击“安装 IDE 构建与调试环境”。
2. 等待下载、SHA256 校验、解压和安装完成，保留“使用 IDE 管理的工具链（推荐）”。完整工具包可用时，IDE 自动选用 Ninja、GCC、GDB 和 `native` 平台。
3. 保存项目并执行编译。IDE 界面按当前配置直接调用 C++ 编译器，不生成 CMake 工程；服务接口另提供无文件或进程副作用的预演能力。输出面板显示配置、编译结果和最终产物路径。
4. 点击工具栏“启动调试”或 F5，确认运行与调试配置后启动。启动程序留空会自动查找当前项目、当前平台、当前 Debug/Release 配置对应的构建产物。Ctrl+F5 可执行已有程序。

当前运行和调试不会自动构建。更改源码后，应先构建再运行；如果还没有当前配置的产物，IDE 会提示先构建。静态库、动态库和模块项目没有自动启动程序，需要指定用于加载或测试它们的可执行程序。

## 工具目录与安装命令

源码运行时，工具目录是仓库根目录的 `tools`；打包为应用后，工具目录是 IDE 可执行程序旁的 `tools`，不会随打开的项目或进程工作目录改变。可以在环境对话框中查看绝对路径。

```text
IDE目录/
  tools/
    cmake/bin/cmake.exe
    cmake/share/...
    ninja/ninja.exe
    mingw64/bin/g++.exe
    mingw64/bin/gdb.exe
    mingw64/include/...
    mingw64/lib/...
    mingw64/share/...
    msvc/compiler/bin/HostX64/x64/cl.exe
    msvc/compiler/atlmfc/include/...
    msvc/compiler/atlmfc/lib/...
    msvc/windows_sdk/include/...
    msvc/windows_sdk/lib/...
    msvc/windows_sdk/bin/x64/rc.exe
    msvc/debuggers/x64/cdb.exe
    msvc/manifest.json
```

在源码项目根目录使用命令行安装：

```powershell
.venv\Scripts\python.exe -c "from compiler.environment import ide_tools_root; from compiler.toolchain_installer import install_toolchain; install_toolchain(ide_tools_root(), progress=print)"
```

安装服务也可以由发布脚本调用：

```python
from pathlib import Path
from compiler.toolchain_installer import install_toolchain

paths = install_toolchain(Path(r"E:\SuLangRelease\tools"), progress=print)
```

自定义 `destination` 只决定安装位置。要让 IDE 自动识别，发布后该目录应位于 IDE 程序旁的 `tools`；其他位置可在项目中使用手动工具配置。

MFC 环境不能由开源工具安装器下载。开发机已安装并获许可的 Visual Studio、MFC、Windows SDK
和 Debugging Tools for Windows 完整可用时，可执行以下命令收集到 IDE 私有目录：

```powershell
.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

收集器先写入临时目录并检查 `cl.exe`、MFC、SDK、资源编译器和 CDB，完整后才替换
`tools/msvc`。清单只记录 MSVC 与 Windows SDK 版本，不记录开发机安装路径。IDE 构建 MFC
项目时优先使用 `tools/msvc`，目录不完整时才回退到本机 Visual Studio。请仅从已获许可的本机
安装收集，并在发布前核对所用 Visual Studio、MFC、Windows SDK 和调试工具的再分发条款。

安装包固定为 CMake 4.4.3、Ninja 1.13.2、WinLibs `16.2.0posix-14.0.0-ucrt-r1`。WinLibs 选用 x86_64 POSIX SEH UCRT 的 GCC/GDB 完整包，不含 LLVM。官方资产：

| 组件 | 下载量（字节） | 官方资产 |
| --- | ---: | --- |
| CMake | 54,408,599 | [cmake-4.4.3-windows-x86_64.zip](https://github.com/Kitware/CMake/releases/download/v4.4.3/cmake-4.4.3-windows-x86_64.zip) |
| Ninja | 291,570 | [ninja-win.zip](https://github.com/ninja-build/ninja/releases/download/v1.13.2/ninja-win.zip) |
| WinLibs GCC/GDB | 274,029,684 | [winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r1.zip](https://github.com/brechtsanders/winlibs_mingw/releases/download/16.2.0posix-14.0.0-ucrt-r1/winlibs-x86_64-posix-seh-gcc-16.2.0-mingw-w64ucrt-14.0.0-r1.zip) |

固定 SHA256 存放于 `compiler/toolchain_installer.py`。安装器使用 HTTPS，校验大小和摘要，拒绝压缩包路径越界、链接及特殊文件，在临时目录完成解压和校验后安装。已有包必须通过完整文件清单校验才会跳过。失败会保留先前工具；极端回滚失败时，错误消息会指出原工具的备份路径。

## 项目目录

新项目采用以下默认布局：

```text
项目目录/
  项目.suproj
  代码文件.su                # 每个代码文件独立保存，源码唯一来源
  .sulang/
    generated/cpp/                # 生成 C++ 源码
    .sulang/build/64/Debug/       # Debug 编译缓存
      su_<6位标识>.exe
      ...                        # 编译中间文件
    build/64/...
    debug/                       # 默认运行、调试工作目录
```

普通保存不会生成项目同名汇总 `.su`。需要单文件汇总内容时，请使用 IDE 的“导出源码”功能；导出的文件是生成结果，
不参与项目重新载入。

构建目录按平台与配置隔离，可执行程序直接放到对应的 `build/<位数>` 目录，不再增加 `bin` 层级。显式使用 Visual Studio 时，平台目录为 `x64`、`Win32` 或 `ARM64`。生成、构建、调试目录必须位于项目内且不能互相包含；“恢复 IDE 默认目录”可恢复默认值。

“工作目录”留空时，IDE 自动创建并使用 `.sulang/debug`，程序按相对路径写出的文件也位于此处。如果程序需要从项目根目录读取相对路径资源，可将工作目录设置为 `.`，也可以选择其他已存在的目录。

“启动程序”留空时只匹配当前项目的确切目标名，不扫描任意 `.exe`，不会误运行 CMake 的编译器探测程序或其他项目产物。已有旧构建布局中的 `<构建目录>/<配置>/<目标名>` 和 `<构建目录>/<目标名>` 仍可识别。明确填写的启动程序优先使用；其失效时会报告错误，不会改用别的程序。

## 自动与手动配置兼容

`auto_toolchain=true` 对应“使用 IDE 管理的工具链（推荐）”。Windows 下完整的 IDE 工具包可用时，控制台和普通 C++ 项目使用同一组 GCC/GDB 与 Ninja；MFC 窗口项目优先使用 `tools/msvc` 内的 MSVC、MFC 和 Windows SDK。工具路径在本机运行时解析，避免把 IDE 安装位置写入项目配置。项目仍保存活动配置、运行参数、目录等设置。

关闭自动模式后，使用项目选定的生成器、编译器和调试器。保存过工具路径或生成器但尚无 `auto_toolchain` 字段的旧项目按手动模式读取，以保留原来的配置；可以在环境对话框中主动切换到自动模式。旧项目显式的 `build`、`generated/cpp` 等目录也继续使用，不会移动已有文件。

Visual Studio 生成器使用 MSVC 工具链，自定义 GCC/Clang 编译器使用 Ninja。MinGW 调试使用 GDB 或 `lldb-mi`；MFC 项目使用 `tools/msvc/debuggers/x64/cdb.exe` 读取 PDB。普通 `lldb.exe` 不等同于 MI 调试器。使用手动配置时，应确保编译器产物和调试器兼容。

IDE 为构建、运行和调试子进程加入完整工具目录，以便查找可执行文件与依赖 DLL，也接受项目环境变量覆盖。系统 PATH、注册表和全局环境不变，不需要管理员安装。

## 打包和分发

预先安装环境后，将整个 `tools/cmake`、`tools/ninja`、`tools/mingw64` 和 `tools/msvc` 随 IDE 一同打包。CMake 的 `share`、GCC/MSVC/MFC/SDK 的头文件与库、运行时 DLL、GDB 和 CDB 资源都是运行所需内容，不能只打包几个 `.exe`。保留各组件自带的许可证、版权文件、源码获取信息和工具清单，并遵守对应版本的分发要求。

Windows 便携脚本 `tools/package_windows.ps1` 会先检查 CMake、Ninja、GCC、GDB、MSVC、MFC、
Windows SDK 资源编译器、CDB 和 MSVC 清单，再复制整个 `tools` 目录。输出目录不能位于 `tools`
内部，以免复制过程递归；缺少任一工具时脚本会直接失败并保留已有便携包。静态库构建同样从该
工具环境解析 `ar.exe`，保证归档器与随附 GCC 配套。

MFC 产物使用静态 MFC 和静态 CRT，目标机器无需另装 MFC/VC 运行库。Debug 构建会把 PDB 和
EXE 一起发布。`tools/msvc/debuggers` 已包含 CDB、`breakin.exe` 和 DbgEng 依赖；MFC 调试会话
通过 CDB 支持断点、暂停、单步、调用栈、局部变量和表达式求值。

完整工具包随程序分发时，最终用户无需联网安装。工具目录应可读；若要使用一键安装或修复，还需要该目录可写及足够磁盘空间。项目 `.sulang` 保存可重新生成的构建文件和运行文件；分发源码时可按项目需要排除构建缓存，但应保留需要的运行数据。

## 安装或启动失败

| 现象 | 处理方式 |
| --- | --- |
| 下载超时或网络中断 | 检查能否访问官方 GitHub 发布地址，再次点击安装按钮。下载按包进行，已完成且完整的包会跳过。 |
| 摘要不匹配、包损坏或文件缺失 | 重新安装；安装器重新下载受影响的包并校验，不要从未知来源补单个 DLL 或 EXE。 |
| IDE 目录不可写、磁盘空间不足 | 将完整 IDE 放入当前用户可写目录并预留工具解压空间，然后重试。 |
| 安装完成仍显示未找到工具 | 查看“IDE 工具目录”是否与安装位置一致，确认完整目录结构，然后点击检测或重新打开项目环境。 |
| 旧项目仍使用原编译器 | 勾选“使用 IDE 管理的工具链（推荐）”后保存；旧配置默认保留手动模式。 |
| 找不到可执行程序 | 保存并成功编译当前配置，再启动；检查是否为不能直接运行的库项目。 |
| 自定义启动程序或工作目录不存在 | 修正明确指定的路径；需要自动目标与默认运行目录时，将相应字段留空。 |
| F5 仍提示缺少调试器 | 确认 `tools/mingw64/bin/gdb.exe` 与完整依赖存在、启用自动模式并重新检测；可再次安装修复。 |
| MFC 构建提示内置环境不完整 | 重新从已安装 MFC 和 Debugging Tools 的开发机执行 `tools/collect_msvc_environment.py`，确认 `tools/msvc/manifest.json` 及清单要求的文件存在。 |

安装期间不要手动修改工具目录。对话框会等待安装结束再允许关闭，并保留失败信息用于重试。



