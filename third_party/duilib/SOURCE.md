# duilib 源码引入说明

- 上游：https://github.com/duilib/duilib （组织 `duilib`，官方仓库）
- 许可：MIT（见同目录 `LICENSE`）；源码头部的 BSD 风格声明与中文版权说明一并保留（`版权说明.txt`）。
- 引入方式：master 分支源码快照，2026-11-17 下载；上游最近一次推送为 2026-03-04。
- 目录：`DuiLib/` 为库源码（Core / Control / Layout / Utils），已删除上游 VS 工程文件与 CMake 文件，构建由 SuLang 统一接管。

## 相对上游的裁剪（必须保留）

| 项 | 处理 | 原因 |
| --- | --- | --- |
| `Control/UIFlash.*` | 删除文件 | Flash 已淘汰，且依赖 `atlcomcli.h` |
| `Control/UIActiveX.*` | 删除文件 | 依赖 ATL；SuLang 组件模型不使用 ActiveX 容器 |
| `Control/UIWebBrowser.*` | 删除文件 | 依赖 `atlconv.h` / `atlcomcli.h`；内嵌浏览器后续走独立组件支持库 |
| `UIlib.h` | 删除上述三个头文件的 include | 使公共头不再传递 ATL 依赖 |
| `Core/UIDlgBuilder.cpp` | 删除 `DUI_CTR_ACTIVEX`、`DUI_CTR_WEBBROWSER` 两个控件工厂分支 | 裁剪后无对应类型可实例化 |

裁剪后全库 **不再包含任何 ATL/MFC 头文件引用**，构建窗口项目不需要安装 Visual Studio 的 ATL/MFC 组件。

## 编译要求（已验证）

| 项 | 取值 | 说明 |
| --- | --- | --- |
| 编译单元 | 35 个（`.cpp` + `stb_image.c`） | 由构建系统枚举，不依赖上游工程文件 |
| 源文件编码 | **GBK** | duilib 库源文件禁止加 `/utf-8`，否则中文注释与字面量产生 C4828 警告及乱码 |
| 生成代码编码 | UTF-8 + `/utf-8` | SuLang 生成的 `.cpp/.xml` 单独编译，与库源码分开处理 |
| 必定义宏 | `UILIB_STATIC`、`UNICODE`、`_UNICODE`、`_HAS_STD_BYTE=0` | `_HAS_STD_BYTE=0` 解决 C++17 `std::byte` 与 GDI+ `byte` 的 C2872 冲突 |
| CRT | `/MT` | 与 SuLang 窗口项目一致的静态运行库 |
| 链接库 | `user32 gdi32 gdiplus comctl32 ole32 oleaut32 uuid advapi32 shell32 shlwapi winmm msimg32 comdlg32 imm32 version` | 双平台实测链接通过 |

## 验证记录（2026-11-17）

| 平台 | 结果 | EXE 体积 |
| --- | --- | --- |
| x64 Release | 35 单元编译 + 链接通过，窗口创建/中文自绘/正常关闭 | 942 KB |
| Win32 Release | 35 单元编译 + 链接通过 | 734 KB |
