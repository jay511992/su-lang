# 第三方组件与许可边界

这是一份发布准备清单，不替代各组件完整许可证，也不意味着已完成二进制分发合规审查。
项目自有代码采用 [MIT 许可证](LICENSE)，该许可不能覆盖或替代第三方组件的独立条款。

## 运行与构建组件

| 组件 | 使用方式 | 已核对信息与发布要求 |
| --- | --- | --- |
| Python | 运行解释器，源码仓库不附解释器 | 使用 [PSF 许可](https://docs.python.org/3/license.html)及附带许可；若随包分发解释器，保留其完整声明 |
| PySide6、Essentials、Addons、shiboken6 | `PySide6>=6.6`，含 Qt WebEngine/WebChannel | 本机 6.11.2 元数据标注 `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only`；这是包级信息，不代替各 Qt 模块的逐项许可 |
| Qt、Qt WebEngine/Chromium 及其第三方依赖 | 由 PySide6 wheel 提供 | 需按实际 wheel、模块和链接方式核对 LGPL/GPL/商业许可及第三方声明；分发 wheel、Qt DLL 或封装 EXE 时一并保留必要材料 |
| pypinyin（可选） | `modules/pinyin.py` 可选导入，未安装时使用回退实现 | 当前环境未安装，不是强制依赖；如增加或随包分发，按所选版本的上游 MIT 许可及附带声明再次核对 |
| MSVC/MFC、Windows SDK、CDB、CRT | 本机安装/收集或用户单独下载，不进公开源码仓库 | 微软组件采用各自许可；完整开发工具并不等于可再分发运行库。网盘分发同样需要核对授权，保留文件不等于获得授权 |
| MinGW/GCC/GDB（外部可选） | 用户手动配置的兼容后端，不再内置 | 源码仓库不分发这些工具；自行附带时需另核对 GPL、运行库例外及对应源代码义务 |
| 互联网模型 API | 用户选择服务商并配置 Key | 计费、服务条款和数据政策由服务商决定，与本项目源码许可证无关 |

## 仓库内随附的第三方源码

以下源码快照随公开源码仓库分发，均为 MIT，许可全文与来源说明已保留在各自目录内；
本项目 MIT 不替代其版权人声明，也不改变上游条款。

| 组件 | 上游与版本 | 许可与声明位置 | 用途与裁剪 |
| --- | --- | --- | --- |
| duilib | <https://github.com/duilib/duilib>，master 分支快照（2026-11-17 下载，上游最近推送 2026-03-04） | `third_party/duilib/LICENSE`（MIT，Copyright (c) 2013 duilib）、`SOURCE.md`、`版权说明.txt` | DUI 窗体组件库；按 `SOURCE.md` 裁剪 ATL 依赖控件，构建由 SuLang 接管 |
| e-packager | <https://github.com/aiqinxuancai/e-packager>，提交 `11ed4da7e039114a4748e64ea307c308fe12f2ae`（2026-12-13） | `third_party/e-packager/LICENSE`（MIT，Copyright (c) 2026 aiqinxuancai）、`UPSTREAM.md` | 易语言 `.e` / `.ec` 工程解包；裁剪为解包链路，由 `tools/build_e_packager.py` 构建 `tools/vendor/e-packager/` 下的可执行文件 |

分发含这些目录或其编译产物的包时，须一并保留对应 `LICENSE` 与来源说明；
`tools/vendor/e-packager/*.exe` 由上述 MIT 源码构建，仍适用上游许可与版权声明。
`UPSTREAM.md` / `SOURCE.md` 记录了保留文件、剔除内容与更新步骤，更新上游时同步维护。

本机 PySide6 的 dist-info `licenses/` 当前仅发现商业许可提示，不能据此认定所有开源许可证和
Chromium 第三方声明已经随包齐备。源码仓库通过依赖声明安装；二进制发布前必须从对应上游发行材料
补齐实际组件的许可证、版权声明以及适用的源码获取/替换说明，不可只复制本文件。

参考：[Qt for Python 许可](https://doc.qt.io/qtforpython-6/licenses.html)、
[Qt 许可概览](https://doc.qt.io/qt-6/licensing.html)、
[Qt WebEngine 许可](https://doc.qt.io/qt-6/qtwebengine-licensing.html)、
[微软再分发文件说明](https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution)。
这些链接帮助定位条款，不是针对当前收集包的许可批准。

## 开发依赖

本轮读取本机安装元数据：pytest 9.1.1（MIT）、pytest-qt 4.5.0（MIT）、coverage 7.16.1（Apache-2.0）、
Ruff 0.16.6（MIT）、mypy 2.3.1（MIT）。setuptools 是构建后端（`>=77.0.3`，上游 MIT），
当前环境未安装到运行虚拟环境，实际构建会在隔离环境获取。最终版本以发布时环境和各包完整许可为准。
开发工具默认不随 IDE 运行包分发。

## 仍需维护者核对的仓库资源

- `核心支持库/*.txt`、根目录“内置语法实时转换说明”及其他参考文档：确认原始来源、文字版权及可公开再分发范围。
- `ui/icons.py`、`ui/assets/`、`plugins/ai_agent/web/` 中的图形、样式和渲染实现：确认原创/引用来源，必要时补第三方署名。
- `lib/`、`templates/` 的 C++ 示例与支持库：确认贡献者授权和外部代码来源。
- 宣传截图、示例项目、字体、Logo：只使用有权公开的素材，隐藏密钥、用户名和私人项目路径。

新增第三方材料时记录组件名、精确版本/提交、来源 URL、版权人、许可证和本地声明位置。
在来源未澄清前不要写“全部原创”或“均可自由商用”。
