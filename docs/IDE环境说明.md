# IDE 构建与调试环境

SuLang 将公共工具保存在 IDE 旁的 `tools`，将每个项目的生成文件保存在项目内 `.sulang`。新项目默认启用 IDE 管理的工具链；环境安装完成后，无需逐项填写 CMake、编译器、调试器和启动程序路径。

## 首次使用

源码和默认便携目录不附带 MSVC。维护者通过网盘单独提供工具链，用户自行下载；
链接、提取码、SHA-256、解压示例和排错见 [MSVC 工具链下载与配置](MSVC工具链下载与配置.md)。
网盘链接失效或不使用网盘时，可从微软官方安装后本机收集；不需要安装本地 AI。

1. 下载并校验工具链，将完整 `msvc` 文件夹放到 IDE 的 `tools/msvc`，避免多套一层目录。
   已安装微软开发环境的用户，也可在“项目环境…”（Alt+Enter）的“环境变量”页点击“收集本机 MSVC/CDB 环境”。
2. 重启 IDE，保留“使用 IDE 管理的工具链（推荐）”。Win32/x64 项目会自动选择对应位数的 MSVC/CDB；网盘安装后无需再点击收集按钮。
3. 保存项目并执行编译。IDE 界面按当前配置直接调用 C++ 编译器，不生成 CMake 工程；服务接口另提供无文件或进程副作用的预演能力。输出面板显示配置、编译结果和最终产物路径。
4. 点击工具栏“启动调试”或 F5，确认运行与调试配置后启动。启动程序留空会自动查找当前项目、当前平台、当前 Debug/Release 配置对应的构建产物。Ctrl+F5 可执行已有程序。

F5 会先检查并构建当前配置，成功后启动调试；Ctrl+F5 运行当前配置已有产物，不自动构建。如果还没有对应产物，需先构建。静态库、动态库和模块项目没有自动启动程序，需要指定用于加载或测试它们的可执行程序。

MSVC/CDB 调试控制台项目时会打开独立控制台窗口，`标准输出` 和 `标准输入` 在该窗口中交互；`调试输出`、`输出调试文本` 仍显示在 IDE 底部“输出”页，中文通过独立调试通道传回。更新 IDE 后请重新启动 IDE 再按 F5，生成的调试输出头文件变化会触发对应程序重建。DUI 窗口项目仍显示自身主窗体。

## 工具目录与安装命令

源码运行时，工具目录是仓库根目录的 `tools`；打包为应用后，工具目录是 IDE 可执行程序旁的 `tools`，不会随打开的项目或进程工作目录改变。可以在环境对话框中查看绝对路径。

```text
IDE目录/
  tools/
    msvc/compiler/bin/HostX64/x64/cl.exe
    msvc/compiler/bin/HostX64/x86/cl.exe
    msvc/compiler/atlmfc/include/...
    msvc/compiler/atlmfc/lib/...
    msvc/windows_sdk/include/...
    msvc/windows_sdk/lib/...
    msvc/windows_sdk/bin/x64/rc.exe
    msvc/debuggers/x64/cdb.exe
    msvc/manifest.json
```

在源码项目根目录使用命令行收集：

```powershell
.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

收集目标固定为 IDE 程序旁的 `tools/msvc`；其他位置可通过 `--destination` 指定后再手动配置。

MFC 环境不会由 IDE 自动下载安装。用户可按下载说明单独安装；开发机已安装并获许可的 Visual Studio、MFC、Windows SDK
和 Debugging Tools for Windows 完整可用时，可执行以下命令收集到 IDE 私有目录：

```powershell
.venv\Scripts\python.exe tools\collect_msvc_environment.py
```

收集器先写入临时目录并检查 `cl.exe`、MFC、SDK、资源编译器和 CDB，完整后才替换
`tools/msvc`。清单只记录 MSVC 与 Windows SDK 版本，不记录开发机安装路径。IDE 构建 DUI
窗口项目时优先使用 `tools/msvc`，目录不完整时才回退到本机 Visual Studio。请仅从已获许可的本机
安装收集，并在发布前核对所用 Visual Studio、MFC、Windows SDK 和调试工具的再分发条款。

MSVC/CDB 由 `tools/collect_msvc_environment.py` 从本机已安装并获许可的 Visual Studio、MFC、Windows SDK 和 Debugging Tools 收集。CMake、Ninja、MinGW/GDB 不再作为 IDE 内置工具安装；需要时在项目配置中提供外部路径。

| 组件 | 来源 | 说明 |
| --- | --- | --- |
| MSVC/MFC、Windows SDK、CDB | 本机已安装组件 | 收集到 `tools/msvc`，清单不保存本机绝对路径 |

网盘包应保持同一完整布局，公开下载之前必须核对各组件再分发许可；第三方条款不随本项目开源而改变。
目录完整性可用 `tools/check_msvc_environment.py` 只读检查，最终仍需实际构建和断点验证。

收集脚本使用临时目录和完整性检查，不修改系统 PATH、注册表或管理员目录。收集失败时保留原有 `tools/msvc` 环境。

## 项目目录

新项目采用以下默认布局：

```text
项目目录/
  项目.suproj
  代码文件.su                # 每个代码文件独立保存，源码唯一来源
  .sulang/
    generated/cpp/                # 生成 C++ 源码
    build/64/Debug/               # Debug 编译缓存
      su_<6位标识>.exe
      ...                        # 编译中间文件
    debug/                       # 默认运行、调试工作目录
  build/64/Release/               # 发布产物，按平台和配置隔离
```

普通保存不会生成项目同名汇总 `.su`。需要单文件汇总内容时，请使用 IDE 的“导出源码”功能；导出的文件是生成结果，
不参与项目重新载入。

构建目录按平台与配置隔离，可执行程序直接放到 `build/32/<配置>`、`build/64/<配置>` 或 `build/ARM64/<配置>`，不再增加 `bin` 层级。GNU 工具链在编译前读取目标三元组，发布前再读取 PE `Machine`；所选平台与实际架构不一致时停止发布，不能把 x64 文件放进 32 位目录。生成、构建、调试目录必须位于项目内且不能互相包含；“恢复 IDE 默认目录”可恢复默认值。

“工作目录”留空时，IDE 自动创建并使用 `.sulang/debug`，程序按相对路径写出的文件也位于此处。如果程序需要从项目根目录读取相对路径资源，可将工作目录设置为 `.`，也可以选择其他已存在的目录。

“启动程序”留空时只匹配当前项目、平台和配置的确切目标名，不扫描任意 `.exe`，不会误运行 CMake 的编译器探测程序、其他配置或旧扁平目录中的产物。明确填写的启动程序优先使用；其失效时会报告错误，不会改用别的程序。

## 自动与手动配置兼容

`auto_toolchain=true` 对应“使用 IDE 管理的工具链（推荐）”。Windows 下完整的 IDE 工具包可用时，Win32 和 x64 普通控制台/C++ 项目都使用随附 MSVC/CDB：Win32 解析 `tools/msvc/compiler/bin/HostX64/x86/cl.exe` 与 `tools/msvc/debuggers/x86/cdb.exe`，x64 解析 `tools/msvc/compiler/bin/HostX64/x64/cl.exe` 与 `tools/msvc/debuggers/x64/cdb.exe`，并加载对应标准库、Windows SDK、链接器和调试环境。Debug/RelWithDebInfo 的 PDB 保存在 EXE 旁边，不把 DWARF 调试段写入 EXE。项目只保存平台和托管模式，工具绝对路径在本机运行时解析，随 IDE 移动后仍然有效。当前未提供 ARM64 托管工具链，选择 ARM64 时会给出明确错误。DUI 窗口项目继续自动使用 `tools/msvc`。

关闭自动模式后，使用项目选定的生成器、编译器和调试器。保存过工具路径或生成器但尚无 `auto_toolchain` 字段的旧项目按手动模式读取，以保留原来的配置；可以在环境对话框中主动切换到自动模式。旧项目显式的 `build`、`generated/cpp` 等目录也继续使用，不会移动已有文件。

Visual Studio 生成器使用 MSVC 工具链，自定义 GCC/Clang 编译器使用 Ninja。MinGW 调试使用 GDB 或 `lldb-mi`；普通 MSVC 与 DUI 项目按目标平台使用 x86/x64 CDB 读取 PDB。普通 `lldb.exe` 不等同于 MI 调试器。使用手动配置时，应确保编译器产物和调试器兼容。

IDE 为构建、运行和调试子进程加入完整工具目录，以便查找可执行文件与依赖 DLL，也接受项目环境变量覆盖。系统 PATH、注册表和全局环境不变，不需要管理员安装。

## 打包和分发

预先收集 MSVC 环境后，将整个 `tools/msvc` 随 IDE 一同打包。MSVC/MFC/SDK 的头文件、库、运行时 DLL、CDB 资源和许可证都是运行所需内容，不能只打包几个 `.exe`。手动 MinGW 项目由用户自行提供对应工具目录。

Windows 便携脚本 `tools/package_windows.ps1` 会先检查 x86/x64 MSVC、MFC、Windows SDK 资源编译器、
CDB 和 MSVC 清单，再复制整个 `tools` 目录。输出目录不能位于 `tools`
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
| F5 仍提示缺少调试器 | 确认 `tools/msvc/debuggers/x86/cdb.exe` 或 `tools/msvc/debuggers/x64/cdb.exe` 与完整依赖存在，重新收集本机 MSVC/CDB 环境。 |
| MFC 构建提示内置环境不完整 | 重新从已安装 MFC 和 Debugging Tools 的开发机执行 `tools/collect_msvc_environment.py`，确认 `tools/msvc/manifest.json` 及清单要求的文件存在。 |

安装期间不要手动修改工具目录。对话框会等待安装结束再允许关闭，并保留失败信息用于重试。



