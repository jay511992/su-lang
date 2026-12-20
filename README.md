# SuLang（速语言）IDE

面向中文结构化编程的 Windows 桌面 IDE，以易语言风格的表格编辑为核心，集成窗体设计、C++ 编译调试和互联网 AI 编程助手。当前处于原型开发阶段。

## 核心功能

围绕“创建项目 → 中文编程 / 窗体设计 → C++ 构建 → 运行调试”提供完整工作入口，AI 助手协助规划和修改源码。

| 功能 | 简介 |
| --- | --- |
| 项目与源码管理 | 提供空白、控制台、窗口、静态库、动态库和模块库模板；支持从易语言 `.e` 工程解包导入（内置解包器，开箱即用）；`.suproj` 管理工程，`.su` 保存纯文本源码，便于版本管理。 |
| 结构化表格编程 | 连续编辑程序集、函数、参数、变量和代码正文；支持中文语法、智能补全、流程线与折叠、撤销重做，以及易源码 / C++ 预览。 |
| 可视化窗体设计 | 设计 DUI 主窗体，拖放组件、调整布局、配置属性和绑定事件，生成对应 C++ 代码。 |
| 支持库与语法提示 | 检索系统语法和支持库函数，查看参数说明，检查函数调用，通过模块引用扩展项目。 |
| 编译与发布 | 转换为 C++，使用 MSVC 构建 Win32 / x64 程序；按平台和 Debug / Release 等配置隔离产物。 |
| 原生调试 | 设置表格 / 源码断点，单步执行，查看调用堆栈和变量，并还原易声明名称。 |
| 互联网 AI 助手 | 接入用户配置的模型 API，支持 Markdown 聊天、任务规划、源码差异审阅、块级审批和会话管理。 |
| 编辑器设置 | 自定义字体、字号、行距、语法颜色、表格样式和流程线，适应不同编辑习惯。 |
| 支持库开发 | 详情了解[库开发](docs/支持库规范.md)。 |
| 插件开发 | 详情了解[插件开发](docs/插件开发.md)。 |

## 开发状态

当前已实现 DUI 窗体设计、结构化编辑、控制台构建调试和 AI 工作流。详细变更、验证结果与已知边界见[任务清单](docs/任务清单.md)；带日期的入口核对报告仅记录当时环境，不作为当前功能状态。

## 项目信息与引用

| 项目 | 内容 |
| --- | --- |
| 名称 / 版本 | `sulang-ide` `0.1.0`（准备中，尚未正式发布） |
| 源码仓库 | <https://github.com/jay511992/su-lang> |
| 问题反馈 | <https://github.com/jay511992/su-lang/issues> |
| 许可证 | `MIT`（SPDX），完整文本见 [LICENSE](LICENSE) |
| 运行环境 | Python >= 3.10、`PySide6>=6.6`；团队开发与本指南使用 Python 3.14 |
| 依赖与打包元数据 | [pyproject.toml](pyproject.toml)（修改依赖后同步 `requirements*.txt`） |

引用、镜像或二次分发本项目时，请保留 [LICENSE](LICENSE) 与[第三方声明](THIRD_PARTY_NOTICES.md)，并注明仓库来源；二次开发不要求公开衍生源码。

## 界面预览

**1. 新建项目：选择项目类型、保存位置，或从易项目导入**

![新建项目与六类项目模板](image/1.png)

**2. 欢迎页：创建、打开和管理最近项目**

![欢迎页与最近项目](image/2.png)

**3. 编辑器设置：字体、颜色与语法样式**

![环境和编辑器设置](image/3.png)

**4. 窗体设计与运行：组件布局、属性与事件效果**

![DUI 窗体设计器与程序运行效果](image/4.png)

**5. 结构化编程：表格声明、流程线、补全与参数提示**

![结构化表格编程与智能补全](image/5.png)

## 下载与安装 MSVC 工具链

源码仓库和默认便携目录**不包含 MSVC**。编译/原生调试时单独下载；只编辑项目或使用 AI 聊天不需要。

| 下载页 | 提取码 |
| --- | --- |
| [夸克网盘](https://pan.quark.cn/s/c6db63445f6f) | 未提供，以分享页提示为准 |
| [百度网盘](https://pan.baidu.com/s/1dHFpTLukXQfI-QAHfFXpKQ?pwd=6mcd) | `6mcd` |
| [迅雷云盘](https://pan.xunlei.com/s/VP7lzn-GgdpeRPecAGrOVPFYA1?pwd=yfqg) | `yfqg` |

压缩包大小：**1.32 GB**；解压后约 4.87 GiB。大小及以下 SHA-256 由维护者提供，下载后请自行校验：

```text
9229a7b57ba1a1013c2617de708884c342b8a51b6e4ee019036b602058a11ed5
```

下载 → 校验 → 解压：将完整的 `msvc` 文件夹放到 IDE 根目录的 `tools/msvc`（不要多套一层目录），重启 IDE，在“项目环境”保留自动工具链并选择 Win32 或 x64。

```powershell
Get-FileHash -LiteralPath 'D:\Downloads\实际下载文件名' -Algorithm SHA256
```

此处下载的是工具链，不是 IDE 安装包。详细目录、常见问题和微软官方安装替代方案见 [MSVC 下载与配置](docs/MSVC工具链下载与配置.md)。微软组件适用独立许可，网盘分发仍需核对授权。

## 快速开始

安装 Python 3.14，在源码根目录执行；已有 `.venv` 时直接复用。发行兼容下限为 Python 3.10
（`pyproject.toml` 与 mypy/ruff 的静态检查目标），团队日常开发与本指南使用 3.14。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

启动后新建或打开 `.suproj` / `.su` 项目。首次编译前按上文安装工具链；选择配置后先构建（Ctrl+Shift+B），再调试（F5）。

AI 助手通过“视图 → AI Agent”（Ctrl+Alt+A）打开，在设置中填写服务地址、模型和 API Key。相关源码上下文会发送到指定服务，费用和数据政策由服务商决定，详见[隐私说明](docs/隐私与数据说明.md)。

配置好 MSVC 后，运行 `.\.venv\Scripts\python.exe -B -m compiler.build_designer` 生成原生 DUI 设计宿主。详见[窗体设计与预览](docs/用户指南.md#窗体设计与预览)。

## 命令行编译

在源码根目录中安装命令入口后，用 `suc.exe` 编译已保存的项目。编译结束自动退出，全程无需打开 IDE。

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\suc.exe "D:\项目\测试.suproj" --release --x64 -o "D:\输出\测试.exe"
```

也可以直接使用 `.\.venv\Scripts\python.exe -m compiler.cli "D:\项目\测试.suproj"`。参数和退出码见[用户指南](docs/用户指南.md#命令行编译)。

## 社区与反馈

在 Windows、Linux、macOS 安装 Node.js 22.13+ 后，首次执行 `npm --prefix backend ci`，再运行 `npm --prefix backend start` 启动[Web 管理后台与 IDE 服务](docs/后端服务.md)。IDE 的“工具 → 支持库中心”和“帮助 → 检查更新 / 意见反馈”由部署方统一配置，默认连接本机。

欢迎加入 QQ 群 1124418524，讨论项目开发、使用问题与建议反馈。

## 文档与贡献

[用户指南](docs/用户指南.md) · [开发指南](docs/开发指南.md) · [项目地图](docs/项目地图.md) · [完整文档](docs/README.md)

[贡献指南](CONTRIBUTING.md) · [更新记录](CHANGELOG.md) · [安全反馈](SECURITY.md) · [第三方声明](THIRD_PARTY_NOTICES.md) · [开源发布清单](docs/开源发布准备.md)

当前不承诺完整易语言兼容或跨平台原生构建支持，使用前请备份项目。

## 许可证与第三方组件

本项目自有代码采用 [MIT 许可证](LICENSE)，版权声明为 `Copyright (c) 2026 SuLang IDE contributors`，
允许免费商用、复制、修改、二次开发、分发及闭源发布；分发本项目代码或其重要部分时须保留版权与许可声明。
软件按原样提供，不附带担保。`pyproject.toml` 使用 SPDX 标识 `MIT`，并把 `LICENSE` 与
`THIRD_PARTY_NOTICES.md` 列入发行包的许可文件清单；合入的贡献同样以 MIT 提供，详见[贡献指南](CONTRIBUTING.md)。

MIT 只覆盖项目自有代码，不能替代第三方组件的独立条款。仓库内随附的第三方源码与致谢：

| 组件 | 上游 | 许可 | 仓库内位置与说明 |
| --- | --- | --- | --- |
| duilib | <https://github.com/duilib/duilib> | MIT | `third_party/duilib/`，含 `LICENSE`、`SOURCE.md`（快照与裁剪说明）、`版权说明.txt` |
| e-packager | <https://github.com/aiqinxuancai/e-packager> | MIT | `third_party/e-packager/`，含 `LICENSE`、`UPSTREAM.md`（上游提交 `11ed4da7` 与裁剪说明） |

运行与构建依赖按各自许可独立适用：Python（PSF 许可）、PySide6/Qt（LGPL/GPL/商业，按实际 wheel 与链接方式核对）、
可选的 pypinyin（MIT）、MSVC/Windows SDK/CDB（微软条款，不随公开源码仓库分发）、互联网模型 API（服务商条款）。
完整边界、开发依赖许可及仍需核对的资源见[第三方声明](THIRD_PARTY_NOTICES.md)；分发 wheel、Qt DLL、
工具链或封装 EXE 前须逐项补齐相应许可证、版权声明与必要的源码获取/替换说明。
网盘工具链的再分发授权未由本项目确认，详见 [MSVC 下载与配置](docs/MSVC工具链下载与配置.md)。
