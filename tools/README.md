# IDE 便携构建与调试工具

此目录用于随 SuLang IDE 保存 Windows x64 的 CMake、Ninja、GCC 和 GDB。安装完成后，IDE 自动选择成套的 GCC/GDB 工具链，用户无需配置系统 PATH。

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
```

每个工具目录内还保存 `.sulang-package.json` 校验清单。请保留完整发行目录、DLL、头文件、库文件、数据文件和许可证，不能仅复制 `.exe`。源码运行使用仓库根目录的 `tools`；打包运行使用 IDE 可执行程序旁的 `tools`。发布 IDE 时，可将安装完成的整个 `tools` 一同打包，使用户离线直接使用；第三方组件的许可证和发行要求也应随包保留并遵守。

当前固定版本来自以下官方发布资产，下载总量约 313.5 MiB：

| 组件 | 固定版本 | 官方来源 |
| --- | --- | --- |
| CMake | 4.4.3，Windows x86_64 | [Kitware/CMake v4.4.3](https://github.com/Kitware/CMake/releases/tag/v4.4.3) |
| Ninja | 1.13.2，Windows | [ninja-build/ninja v1.13.2](https://github.com/ninja-build/ninja/releases/tag/v1.13.2) |
| WinLibs GCC/GDB | GCC 16.2.0、MinGW-w64 UCRT 14.0.0、x86_64 POSIX SEH，r1，不含 LLVM | [brechtsanders/winlibs_mingw](https://github.com/brechtsanders/winlibs_mingw/releases/tag/16.2.0posix-14.0.0-ucrt-r1) |

安装器使用 HTTPS、固定 SHA256 和临时目录校验后安装，不修改系统 PATH、注册表或管理员目录。安装失败时可以重新点击安装按钮；现有完整包保留，损坏或缺失的包重新安装。IDE 所在目录需要可写，完整安装和解压期间需要预留足够磁盘空间。

项目自己的配置和生成源码存放于项目内 `.sulang`，编译产物存放于项目根目录 `build/32` 或 `build/64`，不存放在这里。详细配置、兼容行为和排错见 [IDE 构建与调试环境](../docs/ide_environment.md)。

